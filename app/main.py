"""برنامج الحسابات المتكامل مع منصة فاتورة - واجهة برمجة التطبيقات."""

import datetime as dt
import logging
import os
import re
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models
from .auth import (PERMISSIONS, ROLES, audit, check_lockout, clear_failures, create_session, current_user,
                   destroy_session, has_perm, hash_password, normalize_email, record_failure, require,
                   validate_email, validate_password, verify_password)
from .db import Base, SessionLocal, engine, get_db
from .migrate import migrate
from .services import accounting, einvoicing, excel, quotations, receivables
from .services.einvoicing import ValidationError
from .zatca.constants import ENVIRONMENTS, EXEMPTION_REASONS, PAYMENT_MEANS, TAX_CATEGORIES
from .zatca.qr import parse_tlv, qr_png

logging.basicConfig(level=logging.INFO)
STATIC = Path(__file__).resolve().parent.parent / "static"
SECURE_COOKIES = os.environ.get("SECURE_COOKIES", "0") == "1"


@asynccontextmanager
async def lifespan(_app):
    Base.metadata.create_all(engine)
    migrate(engine)
    with SessionLocal() as db:
        accounting.seed_chart(db)
        einvoicing.get_company(db)
        einvoicing.ensure_default_unit(db)
    worker = einvoicing.RetryWorker(SessionLocal, einvoicing.retry_interval())
    worker.start()
    yield
    worker.stop()


app = FastAPI(title="حساب - برنامج محاسبة متكامل مع الفوترة الإلكترونية", version="2.0", lifespan=lifespan)


@app.exception_handler(ValidationError)
def _validation(_, exc: ValidationError):
    return JSONResponse(status_code=422, content={"errors": exc.errors})


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    return resp


def _row(obj, exclude=()):
    out = {}
    for col in obj.__table__.columns:
        if col.name in exclude:
            continue
        v = getattr(obj, col.name)
        if isinstance(v, Decimal):
            v = float(v)
        elif isinstance(v, (dt.date, dt.datetime)):
            v = v.isoformat()
        out[col.name] = v
    return out


def _404():
    raise HTTPException(404, "غير موجود")


def _jsonable(o):
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, (dt.date, dt.datetime)):
        return o.isoformat()
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_jsonable(v) for v in o]
    return o


# ------------------------------------------------------------ الدخول والمستخدمين

class LoginIn(BaseModel):
    email: str
    password: str


class SetupIn(BaseModel):
    email: str
    full_name: str = ""
    password: str


def _user_out(u: models.User):
    return {"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role,
            "role_name": ROLES.get(u.role, u.role), "egs_unit_id": u.egs_unit_id, "active": u.active,
            "permissions": sorted(PERMISSIONS.get(u.role, set()))}


@app.get("/api/auth/status")
def auth_status(db: Session = Depends(get_db)):
    return {"needs_setup": not db.scalar(select(func.count(models.User.id)))}


@app.post("/api/auth/setup")
def auth_setup(body: SetupIn, response: Response, db: Session = Depends(get_db)):
    """إنشاء حساب المدير الأول (مرة واحدة فقط)."""
    if db.scalar(select(func.count(models.User.id))):
        raise HTTPException(409, "تم إعداد النظام مسبقًا")
    email = normalize_email(body.email)
    errs = validate_email(email) + validate_password(body.password)
    if errs:
        raise ValidationError(errs)
    u = models.User(email=email, full_name=body.full_name,
                    password_hash=hash_password(body.password), role="admin")
    db.add(u)
    db.commit()
    audit(db, u, "user.setup", u.email)
    create_session(db, u, response, SECURE_COOKIES)
    return _user_out(u)


@app.post("/api/auth/login")
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    email = normalize_email(body.email)
    check_lockout(email)
    u = db.scalar(select(models.User).where(models.User.email == email))
    if not u or not u.active or not verify_password(body.password, u.password_hash):
        record_failure(email)
        raise HTTPException(401, "البريد الإلكتروني أو كلمة المرور غير صحيحة")
    clear_failures(email)
    audit(db, u, "user.login")
    create_session(db, u, response, SECURE_COOKIES)
    return _user_out(u)


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    destroy_session(db, request, response)
    return {"ok": True}


@app.get("/api/auth/me")
def me(user: models.User = Depends(current_user)):
    return _user_out(user)


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str


@app.post("/api/auth/change-password")
def change_password(body: ChangePasswordIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise ValidationError(["كلمة المرور الحالية غير صحيحة"])
    errs = validate_password(body.new_password)
    if errs:
        raise ValidationError(errs)
    user.password_hash = hash_password(body.new_password)
    audit(db, user, "user.password")
    db.commit()
    return {"ok": True}


class UserIn(BaseModel):
    email: str
    full_name: str = ""
    role: str = "cashier"
    egs_unit_id: Optional[int] = None
    active: bool = True
    password: Optional[str] = None


@app.get("/api/users")
def list_users(_=Depends(require("users")), db: Session = Depends(get_db)):
    return [_user_out(u) for u in db.scalars(select(models.User).order_by(models.User.id))]


@app.post("/api/users")
def create_user(body: UserIn, admin=Depends(require("users")), db: Session = Depends(get_db)):
    if body.role not in ROLES:
        raise ValidationError(["دور غير صحيح"])
    email = normalize_email(body.email)
    errs = validate_email(email) + validate_password(body.password or "")
    if db.scalar(select(models.User).where(models.User.email == email)):
        errs.append("البريد الإلكتروني مسجل لمستخدم آخر")
    if errs:
        raise ValidationError(errs)
    u = models.User(email=email, full_name=body.full_name, role=body.role,
                    egs_unit_id=body.egs_unit_id, active=body.active, password_hash=hash_password(body.password))
    db.add(u)
    audit(db, admin, "user.create", f"{u.email} ({u.role})")
    db.commit()
    return _user_out(u)


@app.put("/api/users/{uid}")
def update_user(uid: int, body: UserIn, admin=Depends(require("users")), db: Session = Depends(get_db)):
    u = db.get(models.User, uid) or _404()
    if body.role not in ROLES:
        raise ValidationError(["دور غير صحيح"])
    if u.id == admin.id and (body.role != "admin" or not body.active):
        raise ValidationError(["لا يمكنك إزالة صلاحية المدير أو تعطيل حسابك بنفسك"])
    email = normalize_email(body.email)
    if email != u.email:
        errs = validate_email(email)
        if db.scalar(select(models.User).where(models.User.email == email)):
            errs.append("البريد الإلكتروني مسجل لمستخدم آخر")
        if errs:
            raise ValidationError(errs)
        u.email = email
    u.full_name, u.role, u.egs_unit_id, u.active = body.full_name, body.role, body.egs_unit_id, body.active
    if body.password:
        errs = validate_password(body.password)
        if errs:
            raise ValidationError(errs)
        u.password_hash = hash_password(body.password)
    if not u.active:
        for s in db.scalars(select(models.UserSession).where(models.UserSession.user_id == u.id)):
            db.delete(s)
    audit(db, admin, "user.update", f"{u.email} ({u.role}, active={u.active})")
    db.commit()
    return _user_out(u)


@app.get("/api/audit")
def audit_log(_=Depends(require("users")), db: Session = Depends(get_db)):
    q = select(models.AuditLog).order_by(models.AuditLog.id.desc()).limit(300)
    return [_row(a) for a in db.scalars(q)]


# ------------------------------------------------------------ مراجع

@app.get("/api/meta")
def meta():
    return {"environments": {k: v["label"] for k, v in ENVIRONMENTS.items()}, "tax_categories": TAX_CATEGORIES,
            "exemption_reasons": EXEMPTION_REASONS, "payment_means": PAYMENT_MEANS, "roles": ROLES}


# ------------------------------------------------------------ المنشأة ووحدات الفوترة

class CompanyIn(BaseModel):
    name: str = ""
    vat_number: str = ""
    crn: str = ""
    street: str = ""
    building_number: str = ""
    additional_number: str = ""
    district: str = ""
    city: str = ""
    postal_code: str = ""
    industry: str = ""


@app.get("/api/company")
def get_company(_=Depends(current_user), db: Session = Depends(get_db)):
    c = einvoicing.get_company(db)
    d = _row(c)
    d["validation_errors"] = einvoicing.validate_company(c)
    return d


@app.put("/api/company")
def put_company(body: CompanyIn, user=Depends(require("settings")), db: Session = Depends(get_db)):
    c = einvoicing.get_company(db)
    for k, v in body.model_dump().items():
        setattr(c, k, v.strip())
    audit(db, user, "company.update")
    db.commit()
    return get_company(user, db)


UNIT_SECRET = ("private_key_enc", "compliance_secret_enc", "production_secret_enc", "compliance_token",
               "production_token", "csr", "local_cert", "last_hash")


def _unit_out(u: models.EGSUnit):
    d = _row(u, UNIT_SECRET)
    d["environment_label"] = ENVIRONMENTS[u.environment]["label"]
    return d


@app.get("/api/units")
def list_units(_=Depends(current_user), db: Session = Depends(get_db)):
    return [_unit_out(u) for u in db.scalars(select(models.EGSUnit).order_by(models.EGSUnit.id))]


class UnitIn(BaseModel):
    name: str = Field(min_length=1)
    branch_name: str = Field(min_length=1)
    city: str = ""
    invoice_prefix: str = Field(min_length=1, max_length=10)
    active: bool = True


def _check_prefix(db, prefix, uid=None):
    if not re.fullmatch(r"[A-Za-z0-9\-]{1,10}", prefix):
        raise ValidationError(["بادئة الترقيم يجب أن تكون أحرفًا إنجليزية أو أرقامًا أو شرطة"])
    other = db.scalar(select(models.EGSUnit).where(models.EGSUnit.invoice_prefix == prefix))
    if other and other.id != uid:
        raise ValidationError(["بادئة الترقيم مستخدمة في وحدة أخرى، اختر بادئة مختلفة"])


@app.post("/api/units")
def create_unit(body: UnitIn, user=Depends(require("settings")), db: Session = Depends(get_db)):
    _check_prefix(db, body.invoice_prefix)
    u = einvoicing.new_unit(db, body.name, body.branch_name, body.invoice_prefix, body.city)
    u.active = body.active
    audit(db, user, "unit.create", u.name)
    db.commit()
    return _unit_out(u)


@app.put("/api/units/{uid}")
def update_unit(uid: int, body: UnitIn, user=Depends(require("settings")), db: Session = Depends(get_db)):
    u = db.get(models.EGSUnit, uid) or _404()
    _check_prefix(db, body.invoice_prefix, uid)
    if u.icv and body.invoice_prefix != u.invoice_prefix:
        raise ValidationError(["لا يمكن تغيير بادئة الترقيم بعد إصدار فواتير من هذه الوحدة"])
    if body.branch_name != u.branch_name and u.onboarding_status == "active":
        raise ValidationError(["تغيير اسم الفرع يتطلب إعادة الربط مع الهيئة لأنه جزء من الشهادة"])
    u.name, u.branch_name, u.city, u.invoice_prefix, u.active = (
        body.name, body.branch_name, body.city, body.invoice_prefix, body.active)
    audit(db, user, "unit.update", u.name)
    db.commit()
    return _unit_out(u)


class OnboardIn(BaseModel):
    environment: str = "sandbox"
    otp: Optional[str] = None


@app.post("/api/units/{uid}/onboarding")
def onboarding(uid: int, body: OnboardIn, user=Depends(require("settings")), db: Session = Depends(get_db)):
    if body.environment not in ENVIRONMENTS:
        raise HTTPException(400, "بيئة غير معروفة")
    u = db.get(models.EGSUnit, uid) or _404()
    r = einvoicing.onboard(db, u, body.otp, body.environment)
    audit(db, user, "unit.onboard", f"{u.name} → {body.environment}: {r['status']}")
    db.commit()
    return r


# ------------------------------------------------------------ العملاء والمنتجات

class CustomerIn(BaseModel):
    name: str = Field(min_length=1)
    kind: str = "business"
    vat_number: str = ""
    id_scheme: str = ""
    id_value: str = ""
    street: str = ""
    building_number: str = ""
    additional_number: str = ""
    district: str = ""
    city: str = ""
    postal_code: str = ""
    country: str = "SA"
    phone: str = ""
    email: str = ""


class ProductIn(BaseModel):
    name: str = Field(min_length=1)
    sku: str = ""
    barcode: str = ""
    unit_price: Decimal = Field(ge=0, default=Decimal("0"))
    cost: Decimal = Decimal("0")
    tax_category: str = "S"
    tax_percent: Decimal = Decimal("15")
    exemption_code: str = ""
    unit_code: str = "PCE"
    track_stock: bool = False
    stock_qty: Decimal = Decimal("0")


class SupplierIn(BaseModel):
    name: str = Field(min_length=1)
    vat_number: str = ""
    crn: str = ""
    street: str = ""
    building_number: str = ""
    district: str = ""
    city: str = ""
    postal_code: str = ""
    country: str = "SA"
    phone: str = ""
    email: str = ""
    payment_terms_days: int = Field(ge=0, default=30)


def _crud(model, schema, prefix):
    @app.get(f"/api/{prefix}", name=f"list_{prefix}")
    def list_(_=Depends(require("view")), db: Session = Depends(get_db)):
        bal = {}
        if model in (models.Customer, models.Supplier):
            bal = receivables.balances(db, "customer" if model is models.Customer else "supplier")
        out = []
        for o in db.scalars(select(model).order_by(model.id.desc())):
            d = _row(o)
            if model in (models.Customer, models.Supplier):
                d["balance"] = float(bal.get(o.id, 0))
            out.append(d)
        return out

    @app.post(f"/api/{prefix}", name=f"create_{prefix}")
    def create(body: schema, user=Depends(require("masters")), db: Session = Depends(get_db)):
        o = model(**body.model_dump())
        db.add(o)
        audit(db, user, f"{prefix}.create", o.name)
        db.commit()
        return _row(o)

    @app.put(f"/api/{prefix}/{{oid}}", name=f"update_{prefix}")
    def update(oid: int, body: schema, user=Depends(require("masters")), db: Session = Depends(get_db)):
        o = db.get(model, oid) or _404()
        for k, v in body.model_dump().items():
            setattr(o, k, v)
        audit(db, user, f"{prefix}.update", o.name)
        db.commit()
        return _row(o)

    @app.delete(f"/api/{prefix}/{{oid}}", name=f"delete_{prefix}")
    def delete(oid: int, user=Depends(require("masters")), db: Session = Depends(get_db)):
        o = db.get(model, oid) or _404()
        fk = {models.Customer: models.Invoice.customer_id, models.Supplier: models.Purchase.supplier_id,
              models.Product: models.InvoiceLine.product_id}[model]
        if db.scalar(select(func.count()).where(fk == oid)):
            raise HTTPException(409, "لا يمكن الحذف لوجود فواتير مرتبطة")
        audit(db, user, f"{prefix}.delete", o.name)
        db.delete(o)
        db.commit()
        return {"ok": True}


_crud(models.Customer, CustomerIn, "customers")
_crud(models.Product, ProductIn, "products")
_crud(models.Supplier, SupplierIn, "suppliers")


# ------------------------------------------------------------ الفواتير

class LineIn(BaseModel):
    product_id: Optional[int] = None
    name: str = ""
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    discount: Decimal = Field(ge=0, default=Decimal("0"))
    tax_category: Optional[str] = None
    tax_percent: Optional[Decimal] = None
    exemption_code: str = ""


class InvoiceIn(BaseModel):
    subtype: str = "simplified"
    doc_type: str = "invoice"
    egs_unit_id: Optional[int] = None
    customer_id: Optional[int] = None
    payment_means: str = "10"
    paid: bool = True
    billing_reference: str = ""
    reason: str = ""
    note: str = ""
    submit: bool = True
    amount_tendered: Optional[Decimal] = None
    due_date: Optional[dt.date] = None
    lines: list[LineIn]


def _invoice_out(inv: models.Invoice, full=False):
    d = _row(inv, () if full else ("xml", "cleared_xml", "pih", "zatca_response"))
    from sqlalchemy.orm import object_session
    outstanding = receivables.invoice_outstanding(object_session(inv), inv)
    d["outstanding"] = float(outstanding)
    d["payment_state"] = receivables.payment_state(inv.total, outstanding) if not inv.paid else "paid"
    d["customer_name"] = inv.customer.name if inv.customer else "عميل نقدي"
    d["unit_name"] = inv.egs_unit.name if inv.egs_unit else ""
    d["created_by"] = (inv.created_by.full_name or inv.created_by.email) if inv.created_by else ""
    if full:
        d["lines"] = [_row(l) for l in inv.lines]
        d["customer"] = _row(inv.customer) if inv.customer else None
    return d


def _resolve_unit(db, user: models.User, requested: Optional[int]) -> models.EGSUnit:
    # الكاشير مرتبط بوحدته؛ غيره يختار الوحدة أو تُستخدم الافتراضية
    if user.role == "cashier" and user.egs_unit_id:
        return db.get(models.EGSUnit, user.egs_unit_id)
    if requested:
        return db.get(models.EGSUnit, requested) or _404()
    if user.egs_unit_id:
        return db.get(models.EGSUnit, user.egs_unit_id)
    return db.scalar(select(models.EGSUnit).where(models.EGSUnit.active.is_(True)).order_by(models.EGSUnit.id)) or _404()


def _filtered_invoices(db, user, status=None, q=None, date_from=None, date_to=None, customer_id=None,
                       doc_type=None, subtype=None, payment_state=None, limit=2000):
    query = select(models.Invoice).order_by(models.Invoice.id.desc()).limit(limit)
    if status:
        query = query.where(models.Invoice.status == status)
    if q:
        query = query.where(models.Invoice.number.contains(q.strip()))
    f, t = _dates(date_from, date_to)
    if f:
        query = query.where(models.Invoice.issue_date >= f)
    if t:
        query = query.where(models.Invoice.issue_date <= t)
    if customer_id:
        query = query.where(models.Invoice.customer_id == customer_id)
    if doc_type:
        query = query.where(models.Invoice.doc_type == doc_type)
    if subtype:
        query = query.where(models.Invoice.subtype == subtype)
    if not has_perm(user, "sales"):   # الكاشير يرى فواتيره فقط
        query = query.where(models.Invoice.created_by_id == user.id)
    out = [_invoice_out(i) for i in db.scalars(query)]
    if payment_state:
        out = [i for i in out if i["doc_type"] != "credit" and i["payment_state"] == payment_state]
    return out


@app.get("/api/invoices")
def list_invoices(status: Optional[str] = None, q: Optional[str] = None, date_from: Optional[str] = None,
                  date_to: Optional[str] = None, customer_id: Optional[int] = None, doc_type: Optional[str] = None,
                  subtype: Optional[str] = None, payment_state: Optional[str] = None,
                  user=Depends(require("view")), db: Session = Depends(get_db)):
    return _filtered_invoices(db, user, status, q, date_from, date_to, customer_id, doc_type, subtype, payment_state)


@app.get("/api/invoices/export")
def export_invoices(status: Optional[str] = None, q: Optional[str] = None, date_from: Optional[str] = None,
                    date_to: Optional[str] = None, customer_id: Optional[int] = None, doc_type: Optional[str] = None,
                    subtype: Optional[str] = None, payment_state: Optional[str] = None,
                    user=Depends(require("view")), db: Session = Depends(get_db)):
    rows = _filtered_invoices(db, user, status, q, date_from, date_to, customer_id, doc_type, subtype, payment_state,
                              limit=100000)
    from openpyxl import Workbook
    import io as _io
    wb = Workbook()
    ws = wb.active
    ws.title = "الفواتير"
    ws.sheet_view.rightToLeft = True
    doc = {"invoice": "فاتورة", "credit": "إشعار دائن", "debit": "إشعار مدين"}
    sub = {"standard": "ضريبية", "simplified": "مبسطة"}
    pst = {"paid": "مدفوعة", "partial": "مدفوعة جزئيًا", "unpaid": "غير مدفوعة"}
    ws.append(["الرقم", "التاريخ", "النوع", "العميل", "قبل الضريبة", "الضريبة", "الإجمالي", "المتبقي", "السداد",
               "الاستحقاق", "حالة الهيئة"])
    for i in rows:
        k = -1 if i["doc_type"] == "credit" else 1
        ws.append([i["number"], i["issue_date"], f'{doc[i["doc_type"]]} {sub[i["subtype"]]}', i["customer_name"],
                   k * i["subtotal"], k * i["vat_total"], k * i["total"], i["outstanding"],
                   "" if i["doc_type"] == "credit" else pst.get(i["payment_state"], ""), i["due_date"] or "", i["status"]])
    buf = _io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="invoices-{dt.date.today()}.xlsx"'})


@app.post("/api/invoices")
def create_invoice(body: InvoiceIn, user=Depends(require("pos")), db: Session = Depends(get_db)):
    if not has_perm(user, "sales") and (body.subtype != "simplified" or body.doc_type != "invoice"):
        raise HTTPException(403, "صلاحيتك تسمح بإصدار الفواتير المبسطة فقط")
    payload = body.model_dump()
    payload["lines"] = [{k: v for k, v in l.items() if v is not None} for l in payload["lines"]]
    inv = einvoicing.issue_invoice(db, payload, _resolve_unit(db, user, body.egs_unit_id), user)
    db.refresh(inv)
    return _invoice_out(inv, full=True)


def _get_invoice(db, iid, user) -> models.Invoice:
    inv = db.get(models.Invoice, iid) or _404()
    if not has_perm(user, "sales") and inv.created_by_id != user.id:
        raise HTTPException(403, "ليست لديك صلاحية لعرض هذه الفاتورة")
    return inv


@app.get("/api/invoices/{iid}")
def get_invoice(iid: int, user=Depends(require("view")), db: Session = Depends(get_db)):
    inv = _get_invoice(db, iid, user)
    d = _invoice_out(inv, full=True)
    d["company"] = _row(einvoicing.get_company(db))
    return d


@app.post("/api/invoices/retry")
def retry_now(user=Depends(require("sales")), db: Session = Depends(get_db)):
    """إعادة إرسال جميع الفواتير المعلقة فورًا."""
    return einvoicing.retry_pending(db, base_seconds=0)


@app.post("/api/invoices/{iid}/submit")
def submit(iid: int, user=Depends(require("pos")), db: Session = Depends(get_db)):
    inv = _get_invoice(db, iid, user)
    return _invoice_out(einvoicing.submit_invoice(db, inv), full=True)


@app.get("/api/invoices/{iid}/xml")
def invoice_xml(iid: int, user=Depends(require("view")), db: Session = Depends(get_db)):
    inv = _get_invoice(db, iid, user)
    return Response(inv.cleared_xml or inv.xml, media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="{inv.number}.xml"'})


@app.get("/api/invoices/{iid}/pdf")
def invoice_pdf(iid: int, user=Depends(require("view")), db: Session = Depends(get_db)):
    from .services.pdf import invoice_pdf as make_pdf
    inv = _get_invoice(db, iid, user)
    return Response(make_pdf(inv, einvoicing.get_company(db)), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{inv.number}.pdf"'})


@app.get("/api/invoices/{iid}/qr.png")
def invoice_qr(iid: int, user=Depends(require("view")), db: Session = Depends(get_db)):
    return Response(qr_png(_get_invoice(db, iid, user).qr), media_type="image/png")


@app.get("/api/invoices/{iid}/qr-data")
def invoice_qr_data(iid: int, user=Depends(require("view")), db: Session = Depends(get_db)):
    tags = parse_tlv(_get_invoice(db, iid, user).qr)
    names = {1: "اسم البائع", 2: "الرقم الضريبي", 3: "التاريخ والوقت", 4: "الإجمالي", 5: "الضريبة"}
    return {names[k]: v.decode() for k, v in tags.items() if k in names}


@app.get("/api/alerts")
def get_alerts(user=Depends(require("view")), db: Session = Depends(get_db)):
    items = einvoicing.alerts(db)
    if not has_perm(user, "sales"):
        mine = {i for (i,) in db.execute(select(models.Invoice.id).where(models.Invoice.created_by_id == user.id))}
        items = [a for a in items if a["invoice_id"] in mine]
    return items


# ------------------------------------------------------------ المشتريات

class PurchaseIn(BaseModel):
    date: dt.date
    supplier_id: Optional[int] = None
    due_date: Optional[dt.date] = None
    supplier_name: str = ""
    supplier_vat: str = ""
    reference: str = ""
    description: str = ""
    account_id: int
    net: Decimal = Field(ge=0)
    vat: Decimal = Field(ge=0, default=Decimal("0"))
    paid: bool = True


@app.get("/api/purchases")
def list_purchases(_=Depends(require("purchases")), db: Session = Depends(get_db)):
    out = []
    for p in db.scalars(select(models.Purchase).order_by(models.Purchase.id.desc())):
        d = _row(p)
        d["account_name"] = p.account.name
        o = receivables.purchase_outstanding(db, p)
        d["outstanding"] = float(o)
        d["payment_state"] = receivables.payment_state(p.total, o) if not p.paid else "paid"
        out.append(d)
    return out


@app.post("/api/purchases")
def create_purchase(body: PurchaseIn, user=Depends(require("purchases")), db: Session = Depends(get_db)):
    if not db.get(models.Account, body.account_id):
        _404()
    data = body.model_dump()
    if body.supplier_id:
        sup = db.get(models.Supplier, body.supplier_id) or _404()
        data["supplier_name"], data["supplier_vat"] = sup.name, data["supplier_vat"] or sup.vat_number
        if not body.paid and not body.due_date:
            data["due_date"] = body.date + dt.timedelta(days=sup.payment_terms_days or 0)
    elif not body.supplier_name.strip():
        raise ValidationError(["اختر المورد أو اكتب اسمه"])
    elif not body.paid:
        raise ValidationError(["المشتريات الآجلة تتطلب اختيار مورد مسجل لمتابعة رصيده"])
    p = models.Purchase(**data, total=body.net + body.vat)
    db.add(p)
    db.flush()
    db.refresh(p)
    accounting.post_purchase(db, p)
    audit(db, user, "purchase.create", f"{p.supplier_name} {p.total}")
    db.commit()
    return _row(p)


# ------------------------------------------------------------ المحاسبة

@app.get("/api/accounts")
def list_accounts(_=Depends(require("view")), db: Session = Depends(get_db)):
    return [_row(a) for a in db.scalars(select(models.Account).order_by(models.Account.code))]


class AccountIn(BaseModel):
    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    type: str


@app.post("/api/accounts")
def create_account(body: AccountIn, user=Depends(require("journal")), db: Session = Depends(get_db)):
    if body.type not in ("asset", "liability", "equity", "revenue", "expense"):
        raise HTTPException(400, "نوع حساب غير صحيح")
    if db.scalar(select(models.Account).where(models.Account.code == body.code)):
        raise ValidationError(["رمز الحساب مستخدم مسبقًا"])
    a = models.Account(**body.model_dump())
    db.add(a)
    audit(db, user, "account.create", f"{a.code} {a.name}")
    db.commit()
    return _row(a)


@app.get("/api/journal")
def list_journal(_=Depends(require("journal")), db: Session = Depends(get_db)):
    out = []
    for e in db.scalars(select(models.JournalEntry).order_by(models.JournalEntry.id.desc()).limit(300)):
        d = _row(e)
        d["lines"] = [{"account": f"{l.account.code} {l.account.name}", "debit": float(l.debit),
                       "credit": float(l.credit)} for l in e.lines]
        out.append(d)
    return out


class JournalLineIn(BaseModel):
    account_id: int
    debit: Decimal = Field(ge=0, default=Decimal("0"))
    credit: Decimal = Field(ge=0, default=Decimal("0"))
    customer_id: Optional[int] = None
    supplier_id: Optional[int] = None


class JournalIn(BaseModel):
    date: dt.date
    description: str = Field(min_length=1)
    lines: list[JournalLineIn]


@app.post("/api/journal")
def create_journal(body: JournalIn, user=Depends(require("journal")), db: Session = Depends(get_db)):
    if len(body.lines) < 2:
        raise ValidationError(["القيد يحتاج سطرين على الأقل"])
    lines = [(db.get(models.Account, l.account_id) or _404(), l.debit, l.credit,
              {"customer_id": l.customer_id, "supplier_id": l.supplier_id}) for l in body.lines]
    try:
        e = accounting.post_entry(db, body.date, body.description, lines)
    except ValueError as ex:
        raise ValidationError([str(ex)])
    audit(db, user, "journal.create", body.description)
    db.commit()
    return {"id": e.id}


# ------------------------------------------------------------ التقارير

def _dates(date_from: Optional[str], date_to: Optional[str]):
    f = dt.date.fromisoformat(date_from) if date_from else None
    t = dt.date.fromisoformat(date_to) if date_to else None
    return f, t


@app.get("/api/reports/trial-balance")
def r_tb(date_from: Optional[str] = None, date_to: Optional[str] = None, _=Depends(require("reports")),
         db: Session = Depends(get_db)):
    return _jsonable(accounting.trial_balance(db, *_dates(date_from, date_to)))


@app.get("/api/reports/income-statement")
def r_is(date_from: Optional[str] = None, date_to: Optional[str] = None, _=Depends(require("reports")),
         db: Session = Depends(get_db)):
    return _jsonable(accounting.income_statement(db, *_dates(date_from, date_to)))


@app.get("/api/reports/ledger")
def r_ledger(account_id: int, date_from: Optional[str] = None, date_to: Optional[str] = None,
             _=Depends(require("reports")), db: Session = Depends(get_db)):
    db.get(models.Account, account_id) or _404()
    return _jsonable(accounting.ledger(db, account_id, *_dates(date_from, date_to)))


@app.get("/api/reports/sales")
def r_sales(group: str = "customer", date_from: Optional[str] = None, date_to: Optional[str] = None,
            _=Depends(require("reports")), db: Session = Depends(get_db)):
    if group not in ("customer", "product", "month"):
        raise HTTPException(400, "تجميع غير صحيح")
    return _jsonable(accounting.sales_report(db, group, *_dates(date_from, date_to)))


@app.get("/api/reports/balance-sheet")
def r_bs(date_to: Optional[str] = None, _=Depends(require("reports")), db: Session = Depends(get_db)):
    return _jsonable(accounting.balance_sheet(db, _dates(None, date_to)[1]))


@app.get("/api/reports/vat")
def r_vat(date_from: str, date_to: str, _=Depends(require("reports")), db: Session = Depends(get_db)):
    f, t = _dates(date_from, date_to)
    return _jsonable(accounting.vat_return(db, f, t))


@app.get("/api/dashboard")
def dashboard(user=Depends(current_user), db: Session = Depends(get_db)):
    today = dt.date.today()
    c = einvoicing.get_company(db)
    units = db.scalars(select(models.EGSUnit)).all()
    out = {"company_ready": not einvoicing.validate_company(c),
           "units_total": len(units), "units_active": sum(u.onboarding_status == "active" for u in units)}
    if has_perm(user, "reports"):
        inc = accounting.income_statement(db, today.replace(day=1), today)
        out.update(month_revenue=inc["total_revenue"], month_expenses=inc["total_expenses"],
                   month_net=inc["net_income"])
    mine = not has_perm(user, "sales")
    q = select(models.Invoice.status, func.count()).group_by(models.Invoice.status)
    today_q = select(func.coalesce(func.sum(models.Invoice.total), 0), func.count()).where(
        models.Invoice.issue_date == today, models.Invoice.doc_type == "invoice")
    if mine:
        q = q.where(models.Invoice.created_by_id == user.id)
        today_q = today_q.where(models.Invoice.created_by_id == user.id)
    counts = dict(db.execute(q).all())
    t_sum, t_count = db.execute(today_q).one()
    out.update(invoice_status_counts=counts, invoices_count=sum(counts.values()),
               today_sales=t_sum, today_count=t_count)
    return _jsonable(out)


# ------------------------------------------------------------ السندات والذمم

class AllocationIn(BaseModel):
    id: int
    amount: Decimal = Field(ge=0)


class VoucherIn(BaseModel):
    kind: str
    date: Optional[dt.date] = None
    customer_id: Optional[int] = None
    supplier_id: Optional[int] = None
    amount: Decimal = Field(gt=0)
    method: str = "cash"
    reference: str = ""
    notes: str = ""
    allocations: Optional[list[AllocationIn]] = None


def _voucher_out(v: models.Voucher):
    d = _row(v)
    d["party_name"] = v.customer.name if v.customer else (v.supplier.name if v.supplier else "")
    d["account_name"] = v.account.name
    d["allocations"] = [{"number": a.invoice.number if a.invoice else (a.purchase.reference or f"P-{a.purchase.id}"),
                         "amount": float(a.amount)} for a in v.allocations]
    d["unallocated"] = float(v.amount - sum((a.amount for a in v.allocations), Decimal("0")))
    return d


@app.get("/api/vouchers")
def list_vouchers(kind: Optional[str] = None, _=Depends(require("sales")), db: Session = Depends(get_db)):
    q = select(models.Voucher).order_by(models.Voucher.id.desc()).limit(500)
    if kind:
        q = q.where(models.Voucher.kind == kind)
    return [_voucher_out(v) for v in db.scalars(q)]


@app.post("/api/vouchers")
def create_voucher(body: VoucherIn, user=Depends(require("sales")), db: Session = Depends(get_db)):
    data = body.model_dump()
    v = receivables.create_voucher(db, data, user)
    audit(db, user, f"voucher.{body.kind}", f"{v.number} {v.amount}")
    db.commit()
    return _voucher_out(v)


@app.get("/api/vouchers/{vid}")
def get_voucher(vid: int, _=Depends(require("sales")), db: Session = Depends(get_db)):
    v = db.get(models.Voucher, vid) or _404()
    d = _voucher_out(v)
    d["company"] = _row(einvoicing.get_company(db))
    return d


@app.get("/api/customers/{cid}/open-invoices")
def customer_open_invoices(cid: int, _=Depends(require("sales")), db: Session = Depends(get_db)):
    return _jsonable(receivables.open_invoices(db, cid))


@app.get("/api/suppliers/{sid}/open-purchases")
def supplier_open_purchases(sid: int, _=Depends(require("sales")), db: Session = Depends(get_db)):
    return _jsonable(receivables.open_purchases(db, sid))


@app.get("/api/customers/{cid}/statement")
def customer_statement(cid: int, date_from: Optional[str] = None, date_to: Optional[str] = None,
                       _=Depends(require("sales")), db: Session = Depends(get_db)):
    c = db.get(models.Customer, cid) or _404()
    f, t = _dates(date_from, date_to)
    st = receivables.statement(db, customer_id=cid, date_from=f, date_to=t)
    return _jsonable({**st, "party": _row(c), "kind": "customer", "company": _row(einvoicing.get_company(db)),
                      "date_from": f, "date_to": t})


@app.get("/api/suppliers/{sid}/statement")
def supplier_statement(sid: int, date_from: Optional[str] = None, date_to: Optional[str] = None,
                       _=Depends(require("sales")), db: Session = Depends(get_db)):
    s_ = db.get(models.Supplier, sid) or _404()
    f, t = _dates(date_from, date_to)
    st = receivables.statement(db, supplier_id=sid, date_from=f, date_to=t)
    return _jsonable({**st, "party": _row(s_), "kind": "supplier", "company": _row(einvoicing.get_company(db)),
                      "date_from": f, "date_to": t})


@app.get("/api/reports/aging")
def r_aging(kind: str = "customer", as_of: Optional[str] = None, _=Depends(require("reports")),
            db: Session = Depends(get_db)):
    if kind not in ("customer", "supplier"):
        raise HTTPException(400, "نوع غير صحيح")
    return _jsonable(receivables.aging(db, kind, _dates(None, as_of)[1]))


# ------------------------------------------------------------ عروض الأسعار

class QuotationIn(BaseModel):
    customer_id: Optional[int] = None
    date: Optional[dt.date] = None
    valid_until: Optional[dt.date] = None
    status: str = "draft"
    notes: str = ""
    terms: str = ""
    lines: list[LineIn]


class ConvertIn(BaseModel):
    subtype: str = "standard"
    egs_unit_id: Optional[int] = None
    paid: bool = False
    payment_means: str = "30"
    due_date: Optional[dt.date] = None


def _quotation_out(q: models.Quotation, full=False):
    d = _row(q)
    d["customer_name"] = q.customer.name if q.customer else "—"
    d["status_name"] = quotations.STATUSES.get(q.status, q.status)
    if full:
        d["lines"] = [_row(l) for l in q.lines]
        d["customer"] = _row(q.customer) if q.customer else None
    return d


@app.get("/api/quotations")
def list_quotations(_=Depends(require("sales")), db: Session = Depends(get_db)):
    return [_quotation_out(q) for q in db.scalars(select(models.Quotation).order_by(models.Quotation.id.desc()))]


@app.post("/api/quotations")
def create_quotation(body: QuotationIn, user=Depends(require("sales")), db: Session = Depends(get_db)):
    q = quotations.save_quotation(db, body.model_dump(), user)
    audit(db, user, "quotation.create", f"{q.number} {q.total}")
    db.commit()
    return _quotation_out(q, full=True)


@app.get("/api/quotations/{qid}")
def get_quotation(qid: int, _=Depends(require("sales")), db: Session = Depends(get_db)):
    q = db.get(models.Quotation, qid) or _404()
    d = _quotation_out(q, full=True)
    d["company"] = _row(einvoicing.get_company(db))
    return d


@app.put("/api/quotations/{qid}")
def update_quotation(qid: int, body: QuotationIn, user=Depends(require("sales")), db: Session = Depends(get_db)):
    q = db.get(models.Quotation, qid) or _404()
    quotations.save_quotation(db, body.model_dump(), user, q)
    audit(db, user, "quotation.update", q.number)
    db.commit()
    return _quotation_out(q, full=True)


@app.post("/api/quotations/{qid}/convert")
def convert_quotation(qid: int, body: ConvertIn, user=Depends(require("sales")), db: Session = Depends(get_db)):
    q = db.get(models.Quotation, qid) or _404()
    inv = quotations.convert_to_invoice(db, q, body.subtype, _resolve_unit(db, user, body.egs_unit_id), user,
                                        body.paid, body.payment_means, body.due_date)
    audit(db, user, "quotation.convert", f"{q.number} → {inv.number}")
    db.commit()
    db.refresh(inv)
    return _invoice_out(inv, full=True)


# ------------------------------------------------------------ Excel

def _entity(entity: str):
    if entity not in excel.FIELDS:
        raise HTTPException(404, "غير موجود")
    return entity


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@app.get("/api/excel/{entity}/template")
def excel_template(entity: str, _=Depends(require("masters"))):
    return Response(excel.template(_entity(entity)), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{entity}-template.xlsx"'})


@app.get("/api/excel/{entity}/export")
def excel_export(entity: str, _=Depends(require("masters")), db: Session = Depends(get_db)):
    return Response(excel.export(db, _entity(entity)), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{entity}-{dt.date.today()}.xlsx"'})


@app.post("/api/excel/{entity}/import")
async def excel_import(entity: str, dry_run: bool = True, file: UploadFile = File(...),
                       user=Depends(require("masters")), db: Session = Depends(get_db)):
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise ValidationError(["حجم الملف أكبر من 10 ميجابايت"])
    r = excel.import_file(db, _entity(entity), file.filename or "", content, dry_run)
    if not dry_run and r.get("ok"):
        audit(db, user, f"import.{entity}", f"created={r['created']} updated={r['updated']}")
        db.commit()
    return r


# ------------------------------------------------------------ الواجهة

app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
