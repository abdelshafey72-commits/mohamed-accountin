"""برنامج الحسابات المتكامل مع منصة فاتورة - واجهة برمجة التطبيقات."""

import datetime as dt
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models
from .db import Base, engine, get_db, SessionLocal
from .services import accounting, einvoicing
from .services.einvoicing import ValidationError
from .zatca.constants import ENVIRONMENTS, EXEMPTION_REASONS, PAYMENT_MEANS, TAX_CATEGORIES
from .zatca.qr import parse_tlv, qr_png

STATIC = Path(__file__).resolve().parent.parent / "static"

@asynccontextmanager
async def lifespan(_app):
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        accounting.seed_chart(db)
        einvoicing.get_company(db)
    yield


app = FastAPI(title="حساب - برنامج محاسبة متكامل مع الفوترة الإلكترونية", version="1.0", lifespan=lifespan)


@app.exception_handler(ValidationError)
def _validation(_, exc: ValidationError):
    return JSONResponse(status_code=422, content={"errors": exc.errors})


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


# ------------------------------------------------------------ مراجع

@app.get("/api/meta")
def meta():
    return {"environments": {k: v["label"] for k, v in ENVIRONMENTS.items()}, "tax_categories": TAX_CATEGORIES,
            "exemption_reasons": EXEMPTION_REASONS, "payment_means": PAYMENT_MEANS}


# ------------------------------------------------------------ المنشأة والربط

SECRET_FIELDS = ("private_key_enc", "compliance_secret_enc", "production_secret_enc", "compliance_token",
                 "production_token", "csr", "local_cert", "last_hash")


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
    branch_name: str = ""
    industry: str = ""
    invoice_prefix: str = "INV-"


@app.get("/api/company")
def get_company(db: Session = Depends(get_db)):
    c = einvoicing.get_company(db)
    d = _row(c, SECRET_FIELDS)
    d["has_production_csid"] = bool(c.production_token)
    d["validation_errors"] = einvoicing.validate_company(c)
    return d


@app.put("/api/company")
def put_company(body: CompanyIn, db: Session = Depends(get_db)):
    c = einvoicing.get_company(db)
    for k, v in body.model_dump().items():
        setattr(c, k, v.strip() if isinstance(v, str) else v)
    db.commit()
    return get_company(db)


class OnboardIn(BaseModel):
    environment: str = "sandbox"
    otp: Optional[str] = None


@app.post("/api/onboarding")
def onboarding(body: OnboardIn, db: Session = Depends(get_db)):
    if body.environment not in ENVIRONMENTS:
        raise HTTPException(400, "بيئة غير معروفة")
    return einvoicing.onboard(db, body.otp, body.environment)


# ------------------------------------------------------------ العملاء

class CustomerIn(BaseModel):
    name: str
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


def _crud(model, schema, prefix):
    @app.get(f"/api/{prefix}", name=f"list_{prefix}")
    def list_(db: Session = Depends(get_db)):
        return [_row(o) for o in db.scalars(select(model).order_by(model.id.desc()))]

    @app.post(f"/api/{prefix}", name=f"create_{prefix}")
    def create(body: schema, db: Session = Depends(get_db)):
        o = model(**body.model_dump())
        db.add(o)
        db.commit()
        return _row(o)

    @app.put(f"/api/{prefix}/{{oid}}", name=f"update_{prefix}")
    def update(oid: int, body: schema, db: Session = Depends(get_db)):
        o = db.get(model, oid) or _404()
        for k, v in body.model_dump().items():
            setattr(o, k, v)
        db.commit()
        return _row(o)

    @app.delete(f"/api/{prefix}/{{oid}}", name=f"delete_{prefix}")
    def delete(oid: int, db: Session = Depends(get_db)):
        o = db.get(model, oid) or _404()
        if model is models.Customer and db.scalar(select(func.count()).where(models.Invoice.customer_id == oid)):
            raise HTTPException(409, "لا يمكن حذف عميل له فواتير")
        db.delete(o)
        db.commit()
        return {"ok": True}


def _404():
    raise HTTPException(404, "غير موجود")


class ProductIn(BaseModel):
    name: str
    sku: str = ""
    unit_price: Decimal = Decimal("0")
    cost: Decimal = Decimal("0")
    tax_category: str = "S"
    tax_percent: Decimal = Decimal("15")
    exemption_code: str = ""
    unit_code: str = "PCE"
    track_stock: bool = False
    stock_qty: Decimal = Decimal("0")


_crud(models.Customer, CustomerIn, "customers")
_crud(models.Product, ProductIn, "products")


# ------------------------------------------------------------ الفواتير

class LineIn(BaseModel):
    product_id: Optional[int] = None
    name: str = ""
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    discount: Decimal = Decimal("0")
    tax_category: Optional[str] = None
    tax_percent: Optional[Decimal] = None
    exemption_code: str = ""


class InvoiceIn(BaseModel):
    subtype: str = "simplified"
    doc_type: str = "invoice"
    customer_id: Optional[int] = None
    payment_means: str = "10"
    paid: bool = True
    billing_reference: str = ""
    reason: str = ""
    note: str = ""
    submit: bool = True
    lines: list[LineIn]


def _invoice_out(inv: models.Invoice, full=False):
    d = _row(inv, () if full else ("xml", "cleared_xml", "pih", "zatca_response"))
    d["customer_name"] = inv.customer.name if inv.customer else "عميل نقدي"
    if full:
        d["lines"] = [_row(l) for l in inv.lines]
        d["customer"] = _row(inv.customer) if inv.customer else None
    return d


@app.get("/api/invoices")
def list_invoices(db: Session = Depends(get_db)):
    invs = db.scalars(select(models.Invoice).order_by(models.Invoice.id.desc()))
    return [_invoice_out(i) for i in invs]


@app.post("/api/invoices")
def create_invoice(body: InvoiceIn, db: Session = Depends(get_db)):
    payload = body.model_dump()
    payload["lines"] = [{k: v for k, v in l.items() if v is not None} for l in payload["lines"]]
    inv = einvoicing.issue_invoice(db, payload)
    db.refresh(inv)
    return _invoice_out(inv, full=True)


@app.get("/api/invoices/{iid}")
def get_invoice(iid: int, db: Session = Depends(get_db)):
    inv = db.get(models.Invoice, iid) or _404()
    d = _invoice_out(inv, full=True)
    d["company"] = _row(einvoicing.get_company(db), SECRET_FIELDS)
    return d


@app.post("/api/invoices/{iid}/submit")
def submit(iid: int, db: Session = Depends(get_db)):
    inv = db.get(models.Invoice, iid) or _404()
    return _invoice_out(einvoicing.submit_invoice(db, inv), full=True)


@app.get("/api/invoices/{iid}/xml")
def invoice_xml(iid: int, db: Session = Depends(get_db)):
    inv = db.get(models.Invoice, iid) or _404()
    return Response(inv.cleared_xml or inv.xml, media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="{inv.number}.xml"'})


@app.get("/api/invoices/{iid}/qr.png")
def invoice_qr(iid: int, db: Session = Depends(get_db)):
    inv = db.get(models.Invoice, iid) or _404()
    return Response(qr_png(inv.qr), media_type="image/png")


@app.get("/api/invoices/{iid}/qr-data")
def invoice_qr_data(iid: int, db: Session = Depends(get_db)):
    inv = db.get(models.Invoice, iid) or _404()
    tags = parse_tlv(inv.qr)
    names = {1: "اسم البائع", 2: "الرقم الضريبي", 3: "التاريخ والوقت", 4: "الإجمالي", 5: "الضريبة"}
    return {names[k]: v.decode() for k, v in tags.items() if k in names}


# ------------------------------------------------------------ المشتريات

class PurchaseIn(BaseModel):
    date: dt.date
    supplier_name: str
    supplier_vat: str = ""
    reference: str = ""
    description: str = ""
    account_id: int
    net: Decimal = Field(ge=0)
    vat: Decimal = Field(ge=0, default=Decimal("0"))
    paid: bool = True


@app.get("/api/purchases")
def list_purchases(db: Session = Depends(get_db)):
    out = []
    for p in db.scalars(select(models.Purchase).order_by(models.Purchase.id.desc())):
        d = _row(p)
        d["account_name"] = p.account.name
        out.append(d)
    return out


@app.post("/api/purchases")
def create_purchase(body: PurchaseIn, db: Session = Depends(get_db)):
    p = models.Purchase(**body.model_dump(), total=body.net + body.vat)
    db.add(p)
    db.flush()
    db.refresh(p)
    accounting.post_purchase(db, p)
    db.commit()
    return _row(p)


# ------------------------------------------------------------ المحاسبة

@app.get("/api/accounts")
def list_accounts(db: Session = Depends(get_db)):
    return [_row(a) for a in db.scalars(select(models.Account).order_by(models.Account.code))]


class AccountIn(BaseModel):
    code: str
    name: str
    type: str


@app.post("/api/accounts")
def create_account(body: AccountIn, db: Session = Depends(get_db)):
    if body.type not in ("asset", "liability", "equity", "revenue", "expense"):
        raise HTTPException(400, "نوع حساب غير صحيح")
    a = models.Account(**body.model_dump())
    db.add(a)
    db.commit()
    return _row(a)


@app.get("/api/journal")
def list_journal(db: Session = Depends(get_db)):
    out = []
    for e in db.scalars(select(models.JournalEntry).order_by(models.JournalEntry.id.desc()).limit(300)):
        d = _row(e)
        d["lines"] = [{"account": f"{l.account.code} {l.account.name}", "debit": float(l.debit),
                       "credit": float(l.credit)} for l in e.lines]
        out.append(d)
    return out


class JournalLineIn(BaseModel):
    account_id: int
    debit: Decimal = Decimal("0")
    credit: Decimal = Decimal("0")


class JournalIn(BaseModel):
    date: dt.date
    description: str
    lines: list[JournalLineIn]


@app.post("/api/journal")
def create_journal(body: JournalIn, db: Session = Depends(get_db)):
    lines = [(db.get(models.Account, l.account_id) or _404(), l.debit, l.credit) for l in body.lines]
    try:
        e = accounting.post_entry(db, body.date, body.description, lines)
    except ValueError as ex:
        raise ValidationError([str(ex)])
    db.commit()
    return {"id": e.id}


# ------------------------------------------------------------ التقارير

def _dates(date_from: Optional[str], date_to: Optional[str]):
    f = dt.date.fromisoformat(date_from) if date_from else None
    t = dt.date.fromisoformat(date_to) if date_to else None
    return f, t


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


@app.get("/api/reports/trial-balance")
def r_tb(date_from: Optional[str] = None, date_to: Optional[str] = None, db: Session = Depends(get_db)):
    return _jsonable(accounting.trial_balance(db, *_dates(date_from, date_to)))


@app.get("/api/reports/income-statement")
def r_is(date_from: Optional[str] = None, date_to: Optional[str] = None, db: Session = Depends(get_db)):
    return _jsonable(accounting.income_statement(db, *_dates(date_from, date_to)))


@app.get("/api/reports/balance-sheet")
def r_bs(date_to: Optional[str] = None, db: Session = Depends(get_db)):
    return _jsonable(accounting.balance_sheet(db, _dates(None, date_to)[1]))


@app.get("/api/reports/vat")
def r_vat(date_from: str, date_to: str, db: Session = Depends(get_db)):
    f, t = _dates(date_from, date_to)
    return _jsonable(accounting.vat_return(db, f, t))


@app.get("/api/dashboard")
def dashboard(db: Session = Depends(get_db)):
    today = dt.date.today()
    month_start = today.replace(day=1)
    inc = accounting.income_statement(db, month_start, today)
    counts = dict(db.execute(select(models.Invoice.status, func.count()).group_by(models.Invoice.status)).all())
    c = einvoicing.get_company(db)
    return _jsonable({
        "month_revenue": inc["total_revenue"], "month_expenses": inc["total_expenses"],
        "month_net": inc["net_income"], "invoice_status_counts": counts,
        "invoices_count": sum(counts.values()), "onboarding_status": c.onboarding_status,
        "environment": c.environment, "company_ready": not einvoicing.validate_company(c),
        "pending": counts.get("signed", 0) + counts.get("error", 0),
    })


# ------------------------------------------------------------ الواجهة

app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
