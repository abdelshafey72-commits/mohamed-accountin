"""عمليات الفوترة الإلكترونية: تسجيل الوحدات لدى الهيئة، إصدار الفواتير، الاعتماد والإبلاغ،
وإعادة المحاولة التلقائية والتنبيهات."""
from __future__ import annotations

import base64
import datetime as dt
import logging
import os
import re
import threading
import uuid as uuidlib
from collections import defaultdict
from decimal import Decimal

from cryptography.hazmat.primitives import serialization as ser
from lxml import etree
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Company, Customer, EGSUnit, Invoice, InvoiceLine, Product, User
from ..security import decrypt, encrypt
from ..zatca.client import Credentials, ZatcaClient, ZatcaError
from ..zatca.constants import EXEMPTION_REASONS, FIRST_PIH, NS, SANDBOX_OTP
from ..zatca.csr import (EGSInfo, csr_to_api_format, generate_csr, generate_private_key,
                         generate_self_signed_cert, load_private_key)
from ..zatca.invoice import InvoiceData, Line, Party
from ..zatca.signer import load_certificate, sign_invoice
from . import accounting

log = logging.getLogger("hisab.einvoicing")

# قفل لكل وحدة: يضمن تسلسل ICV/PIH داخل العملية الواحدة
_unit_locks: dict[int, threading.Lock] = defaultdict(threading.Lock)
# قفل الإرسال: يمنع إرسال الفاتورة نفسها مرتين بالتوازي (المستخدم + المهمة الخلفية)
_submit_lock = threading.Lock()

REPORTING_DEADLINE_HOURS = 24
REPORTING_WARNING_HOURS = 20


class ValidationError(Exception):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


# ------------------------------------------------------------ المنشأة والوحدات

def get_company(db: Session) -> Company:
    c = db.scalar(select(Company))
    if not c:
        c = Company(id=1)
        db.add(c)
        db.commit()
    return c


def ensure_default_unit(db: Session) -> EGSUnit:
    u = db.scalar(select(EGSUnit).order_by(EGSUnit.id))
    if not u:
        u = new_unit(db, "الجهاز الرئيسي", "الفرع الرئيسي", "INV-")
        db.commit()
    return u


def new_unit(db: Session, name: str, branch_name: str, prefix: str, city: str = "") -> EGSUnit:
    u = EGSUnit(name=name, branch_name=branch_name, invoice_prefix=prefix, city=city,
                egs_serial=f"1-Hisab|2-2.0|3-{uuidlib.uuid4()}",
                common_name=f"EGS-{uuidlib.uuid4().hex[:10]}")
    db.add(u)
    db.flush()
    return u


def is_valid_vat(v: str) -> bool:
    return bool(re.fullmatch(r"3\d{13}3", v or ""))


def validate_company(c: Company) -> list[str]:
    errs = []
    if not c.name:
        errs.append("اسم المنشأة مطلوب")
    if not is_valid_vat(c.vat_number):
        errs.append("الرقم الضريبي للمنشأة يجب أن يكون 15 رقمًا يبدأ وينتهي بالرقم 3")
    if not c.street or not c.city or not c.district:
        errs.append("العنوان الوطني للمنشأة (الشارع، الحي، المدينة) مطلوب")
    if not re.fullmatch(r"\d{4}", c.building_number or ""):
        errs.append("رقم المبنى يجب أن يكون 4 أرقام")
    if not re.fullmatch(r"\d{5}", c.postal_code or ""):
        errs.append("الرمز البريدي يجب أن يكون 5 أرقام")
    if not c.crn:
        errs.append("رقم السجل التجاري مطلوب")
    return errs


def supplier_party(c: Company) -> Party:
    return Party(name=c.name, vat_number=c.vat_number, street=c.street, building_number=c.building_number,
                 additional_number=c.additional_number, district=c.district, city=c.city,
                 postal_code=c.postal_code, id_scheme="CRN", id_value=c.crn)


def customer_party(cu: Customer | None) -> Party | None:
    if not cu:
        return None
    return Party(name=cu.name, vat_number=cu.vat_number, street=cu.street, building_number=cu.building_number,
                 additional_number=cu.additional_number, district=cu.district, city=cu.city,
                 postal_code=cu.postal_code, country=cu.country or "SA",
                 id_scheme=cu.id_scheme if not cu.vat_number else "", id_value=cu.id_value if not cu.vat_number else "")


def production_credentials(u: EGSUnit) -> Credentials | None:
    if u.production_token and u.production_secret_enc:
        return Credentials(u.production_token, decrypt(u.production_secret_enc))
    return None


def compliance_credentials(u: EGSUnit) -> Credentials | None:
    if u.compliance_token and u.compliance_secret_enc:
        return Credentials(u.compliance_token, decrypt(u.compliance_secret_enc))
    return None


def _cert_matches_key(cert_b64: str, key_pem: str) -> bool:
    fmt = (ser.Encoding.DER, ser.PublicFormat.SubjectPublicKeyInfo)
    return (load_certificate(cert_b64).public_key().public_bytes(*fmt)
            == load_private_key(key_pem).public_key().public_bytes(*fmt))


def _egs_info(c: Company, u: EGSUnit) -> EGSInfo:
    return EGSInfo(common_name=u.common_name or f"EGS-{u.id}", serial_number=u.egs_serial,
                   organization_name=c.name or "Local", organization_unit=u.branch_name or "Main",
                   vat_number=c.vat_number or "300000000000003", invoice_type="1100",
                   location=u.city or c.city or "Riyadh", industry=c.industry or "Retail")


def signing_material(c: Company, u: EGSUnit) -> tuple[str, str, bool]:
    """(المفتاح الخاص، الشهادة، هل هي شهادة صادرة من الهيئة)."""
    creds = production_credentials(u)
    if creds:
        key = decrypt(u.private_key_enc)
        cert = creds.certificate_b64
        # بيئة المطورين تعيد شهادة إنتاج تجريبية ثابتة لا تطابق مفتاحنا؛
        # في هذه الحالة نوقّع بشهادة الامتثال المطابقة للمفتاح.
        if not _cert_matches_key(cert, key) and u.compliance_token:
            cert = compliance_credentials(u).certificate_b64
        return key, cert, True
    if not u.private_key_enc:
        u.private_key_enc = encrypt(generate_private_key())
    key = decrypt(u.private_key_enc)
    if not u.local_cert:
        u.local_cert = generate_self_signed_cert(_egs_info(c, u), key)
    return key, u.local_cert, False


# ------------------------------------------------------------ التسجيل (Onboarding)

def onboard(db: Session, unit: EGSUnit, otp: str | None, environment: str) -> dict:
    c = get_company(db)
    errs = validate_company(c)
    if errs:
        raise ValidationError(errs)
    if environment == "sandbox":
        otp = otp or SANDBOX_OTP
    if not otp or not re.fullmatch(r"\d{6}", otp.strip()):
        raise ValidationError(["رمز OTP (6 أرقام) مطلوب. استخرجه من بوابة فاتورة"])
    otp = otp.strip()

    steps = []
    client = ZatcaClient(environment)
    with _unit_locks[unit.id]:
        unit.environment = environment
        unit.egs_serial = f"1-Hisab|2-2.0|3-{uuidlib.uuid4()}"
        unit.common_name = f"EGS-{uuidlib.uuid4().hex[:10]}"
        key = generate_private_key()
        csr = generate_csr(_egs_info(c, unit), key, environment)
        unit.private_key_enc, unit.csr = encrypt(key), csr
        unit.production_token = unit.production_secret_enc = None
        unit.compliance_token = unit.compliance_secret_enc = None
        unit.local_cert = None
        steps.append({"step": "إنشاء المفتاح الخاص وطلب الشهادة (CSR)", "ok": True})

        def fail(step, detail):
            unit.onboarding_status = "failed"
            unit.onboarding_log = steps + [{"step": step, "ok": False, "detail": detail}]
            db.commit()
            return {"status": unit.onboarding_status, "log": unit.onboarding_log}

        try:
            r = client.compliance_csid(csr_to_api_format(csr), otp)
        except ZatcaError as e:
            return fail("شهادة الامتثال", e.body)
        except Exception as e:
            return fail("الاتصال بالهيئة", str(e))
        unit.compliance_token = r["binarySecurityToken"]
        unit.compliance_secret_enc = encrypt(r["secret"])
        unit.compliance_request_id = str(r["requestID"])
        steps.append({"step": "الحصول على شهادة الامتثال (Compliance CSID)", "ok": True})
        creds = Credentials(unit.compliance_token, r["secret"])

        sample_customer = Party(name="عميل تجريبي", vat_number="399999999800003", street="الملك فهد",
                                building_number="1234", district="العليا", city="الرياض", postal_code="12345")
        pih, all_ok = FIRST_PIH, True
        now = dt.datetime.now()
        labels = {"standard": "ضريبية", "simplified": "مبسطة", "invoice": "فاتورة",
                  "credit": "إشعار دائن", "debit": "إشعار مدين"}
        combos = [(s, d) for s in ("standard", "simplified") for d in ("invoice", "credit", "debit")]
        for i, (sub, doc) in enumerate(combos, 1):
            inv = InvoiceData(number=f"CMP-{i}", uuid=str(uuidlib.uuid4()), issue_date=now.strftime("%Y-%m-%d"),
                              issue_time=now.strftime("%H:%M:%S"), subtype=sub, doc_type=doc, icv=i, pih=pih,
                              supplier=supplier_party(c), customer=sample_customer if sub == "standard" else None,
                              lines=[Line("منتج تجريبي", Decimal("1"), Decimal("100"))],
                              billing_reference="CMP-1", reason="إرجاع")
            s = sign_invoice(inv, key, creds.certificate_b64)
            try:
                res = client.compliance_check(creds, s.invoice_hash, inv.uuid, s.xml_b64)
                vr = res.get("validationResults", {})
                ok = vr.get("status") in ("PASS", "WARNING")
                msgs = [f'{m.get("code")}: {m.get("message")}'
                        for m in vr.get("errorMessages", []) + vr.get("warningMessages", [])]
            except ZatcaError as e:
                ok, msgs = False, [str(e.body)]
            except Exception as e:
                ok, msgs = False, [str(e)]
            all_ok &= ok
            steps.append({"step": f"فحص الامتثال: {labels[doc]} {labels[sub]}", "ok": ok, "detail": msgs or None})
            pih = s.invoice_hash

        if not all_ok:
            unit.onboarding_status, unit.onboarding_log = "failed", steps
            db.commit()
            return {"status": "failed", "log": steps}

        try:
            p = client.production_csid(creds, unit.compliance_request_id)
        except ZatcaError as e:
            return fail("شهادة الإنتاج", e.body)
        except Exception as e:
            return fail("الاتصال بالهيئة", str(e))
        unit.production_token = p["binarySecurityToken"]
        unit.production_secret_enc = encrypt(p["secret"])
        unit.onboarding_status = "active"
        unit.onboarded_at = dt.datetime.now()
        steps.append({"step": "الحصول على شهادة الإنتاج (Production CSID)", "ok": True})
        unit.onboarding_log = steps
        db.commit()
    return {"status": unit.onboarding_status, "log": steps}


# ------------------------------------------------------------ إصدار الفواتير

def issue_invoice(db: Session, payload: dict, unit: EGSUnit, user: User | None = None) -> Invoice:
    """ينشئ الفاتورة، يوقعها، يربطها بسلسلة الوحدة، ويسجل القيد المحاسبي."""
    if not unit.active:
        raise ValidationError(["وحدة الفوترة هذه معطلة"])
    with _unit_locks[unit.id]:
        # قفل صف الوحدة في قواعد البيانات التي تدعمه (PostgreSQL) لحماية السلسلة بين عدة عمليات
        unit = db.scalar(select(EGSUnit).where(EGSUnit.id == unit.id).with_for_update())
        c = get_company(db)
        errs = validate_company(c)
        subtype, doc_type = payload["subtype"], payload.get("doc_type", "invoice")
        if subtype not in ("standard", "simplified") or doc_type not in ("invoice", "credit", "debit"):
            raise ValidationError(["نوع فاتورة غير صحيح"])
        customer = db.get(Customer, payload["customer_id"]) if payload.get("customer_id") else None

        if subtype == "standard":
            if not customer:
                errs.append("الفاتورة الضريبية تتطلب اختيار عميل")
            else:
                if not (customer.street and customer.city and customer.district
                        and customer.building_number and customer.postal_code):
                    errs.append("الفاتورة الضريبية تتطلب العنوان الوطني الكامل للعميل")
                if customer.country == "SA" and not customer.vat_number and not customer.id_value:
                    errs.append("العميل يحتاج رقمًا ضريبيًا أو رقم هوية/سجل تجاري")
                if customer.vat_number and not is_valid_vat(customer.vat_number):
                    errs.append("الرقم الضريبي للعميل غير صحيح")
        if doc_type in ("credit", "debit"):
            if not payload.get("billing_reference"):
                errs.append("رقم الفاتورة الأصلية مطلوب للإشعار")
            if not payload.get("reason"):
                errs.append("سبب إصدار الإشعار مطلوب")
        if not payload.get("lines"):
            errs.append("أضف بندًا واحدًا على الأقل")

        lines: list[Line] = []
        line_rows: list[InvoiceLine] = []
        for ln in payload.get("lines", []):
            product = db.get(Product, ln["product_id"]) if ln.get("product_id") else None
            cat = ln.get("tax_category") or (product.tax_category if product else "S")
            pct = Decimal(str(ln.get("tax_percent", product.tax_percent if product else 15)))
            if cat != "S":
                pct = Decimal("0")
            code = ln.get("exemption_code") or (product.exemption_code if product else "")
            if cat != "S" and not code:
                errs.append(f"البند «{ln.get('name')}» يحتاج سبب إعفاء/نسبة صفرية")
            if code in ("VATEX-SA-EDU", "VATEX-SA-HEA") and not (
                    customer and customer.id_scheme == "NAT" and customer.id_value):
                errs.append("الإعفاء للتعليم/الصحة للمواطنين يتطلب عميلًا برقم هوية وطنية (NAT)")
            zl = Line(name=ln.get("name") or (product.name if product else "بند"),
                      quantity=Decimal(str(ln["quantity"])), unit_price=Decimal(str(ln["unit_price"])),
                      tax_category=cat, tax_percent=pct, exemption_code=code,
                      exemption_reason=EXEMPTION_REASONS.get(code, code),
                      unit_code=product.unit_code if product else "PCE",
                      discount=Decimal(str(ln.get("discount") or 0)))
            if zl.quantity <= 0 or zl.unit_price < 0:
                errs.append("الكمية يجب أن تكون أكبر من صفر والسعر غير سالب")
            elif zl.net < 0:
                errs.append(f"الخصم على البند «{zl.name}» أكبر من قيمته")
            lines.append(zl)
            line_rows.append(InvoiceLine(product_id=product.id if product else None, name=zl.name,
                                         quantity=zl.quantity, unit_price=zl.unit_price, discount=zl.discount,
                                         tax_category=cat, tax_percent=pct, exemption_code=code,
                                         net=zl.net, vat=zl.vat))
        if errs:
            raise ValidationError(errs)

        now = dt.datetime.now()
        number = f"{unit.invoice_prefix}{unit.next_number:06d}"
        inv_data = InvoiceData(
            number=number, uuid=str(uuidlib.uuid4()), issue_date=now.strftime("%Y-%m-%d"),
            issue_time=now.strftime("%H:%M:%S"), subtype=subtype, doc_type=doc_type,
            icv=unit.icv + 1, pih=unit.last_hash or FIRST_PIH, supplier=supplier_party(c),
            customer=customer_party(customer), lines=lines,
            payment_means_code=payload.get("payment_means", "10"),
            billing_reference=payload.get("billing_reference", ""), reason=payload.get("reason", ""),
            note=payload.get("note", ""))
        key, cert, official = signing_material(c, unit)
        signed = sign_invoice(inv_data, key, cert)
        totals = inv_data.totals

        tendered = payload.get("amount_tendered")
        inv = Invoice(number=number, egs_unit_id=unit.id, created_by_id=user.id if user else None,
                      uuid=inv_data.uuid, subtype=subtype, doc_type=doc_type,
                      customer_id=customer.id if customer else None, issue_date=now.date(),
                      issue_time=inv_data.issue_time, payment_means=inv_data.payment_means_code,
                      paid=bool(payload.get("paid", True)), billing_reference=inv_data.billing_reference,
                      reason=inv_data.reason, note=inv_data.note, subtotal=totals["tax_exclusive"],
                      vat_total=totals["tax"], total=totals["tax_inclusive"], icv=inv_data.icv, pih=inv_data.pih,
                      invoice_hash=signed.invoice_hash, qr=signed.qr, xml=signed.xml.decode(),
                      amount_tendered=Decimal(str(tendered)) if tendered not in (None, "") else None,
                      due_date=(payload.get("due_date") or (now.date() + dt.timedelta(days=30)))
                      if not payload.get("paid", True) else None,
                      status="signed" if official else "local")
        inv.lines = line_rows
        db.add(inv)
        unit.icv, unit.last_hash, unit.next_number = inv_data.icv, signed.invoice_hash, unit.next_number + 1
        db.flush()

        for ln in line_rows:
            p = db.get(Product, ln.product_id) if ln.product_id else None
            if p and p.track_stock:
                sign = 1 if doc_type == "credit" else -1
                p.stock_qty = Decimal(str(p.stock_qty)) + sign * Decimal(str(ln.quantity))

        accounting.post_invoice(db, inv)
        from ..auth import audit
        audit(db, user, "invoice.issue", f"{number} ({subtype}/{doc_type}) {totals['tax_inclusive']}")
        db.commit()

    if official and payload.get("submit", True):
        submit_invoice(db, inv)
    return inv


def submit_invoice(db: Session, inv: Invoice) -> Invoice:
    unit = inv.egs_unit
    creds = production_credentials(unit)
    if not creds:
        raise ValidationError(["وحدة الفوترة غير مسجلة لدى الهيئة بعد. أكمل الربط من صفحة «الإعدادات»"])
    if inv.status in ("cleared", "reported", "warning"):
        return inv
    if inv.status == "local":
        raise ValidationError(["هذه الفاتورة وُقعت بشهادة محلية قبل التسجيل ولا يمكن إرسالها. أصدر فاتورة جديدة"])
    if inv.status == "rejected":
        raise ValidationError(["الفاتورة مرفوضة من الهيئة. صحّح البيانات وأصدر فاتورة جديدة (أو إشعارًا دائنًا)"])

    with _submit_lock:
        db.refresh(inv)
        if inv.status not in ("signed", "error"):
            return inv
        client = ZatcaClient(unit.environment)
        xml_b64 = base64.b64encode(inv.xml.encode()).decode()
        inv.submit_attempts = (inv.submit_attempts or 0) + 1
        inv.last_attempt_at = dt.datetime.now()
        # في بيئة المطورين فقط: شهادة الإنتاج التجريبية لا تطابق مفتاحنا، فتُرسل الفواتير المبسطة
        # إلى نقطة فحص الامتثال (تتحقق من التوقيع كاملًا وتعيد REPORTED).
        sandbox_demo = (unit.environment == "sandbox" and unit.compliance_token
                        and not _cert_matches_key(creds.certificate_b64, decrypt(unit.private_key_enc)))
        try:
            if inv.subtype == "standard":
                status, body = client.clearance(creds, inv.invoice_hash, inv.uuid, xml_b64)
            elif sandbox_demo:
                body = client.compliance_check(compliance_credentials(unit), inv.invoice_hash, inv.uuid, xml_b64)
                vr = body.get("validationResults", {})
                status = 400 if vr.get("status") == "ERROR" else (202 if vr.get("warningMessages") else 200)
            else:
                status, body = client.reporting(creds, inv.invoice_hash, inv.uuid, xml_b64)
        except ZatcaError as e:
            # أخطاء 4xx (غير 429) نهائية، وأخطاء الخادم/الضغط قابلة لإعادة المحاولة
            inv.status = "error" if (e.status >= 500 or e.status in (401, 429)) else "rejected"
            inv.zatca_response = {"http": e.status, "body": e.body}
            db.commit()
            return inv
        except Exception as e:  # انقطاع الشبكة
            inv.status, inv.zatca_response = "error", {"error": str(e)}
            db.commit()
            return inv

        inv.zatca_response = body if isinstance(body, dict) else {"body": body}
        inv.submitted_at = dt.datetime.now()
        vr = (body or {}).get("validationResults", {}) if isinstance(body, dict) else {}
        if status == 400 or vr.get("status") == "ERROR":
            inv.status = "rejected"
        elif inv.subtype == "standard":
            inv.status = "warning" if status == 202 else "cleared"
            cleared = body.get("clearedInvoice")
            if cleared:
                inv.cleared_xml = base64.b64decode(cleared).decode()
                root = etree.fromstring(inv.cleared_xml.encode())
                for adr in root.findall("cac:AdditionalDocumentReference", NS):
                    if adr.find("cbc:ID", NS).text == "QR":
                        inv.qr = adr.find(".//cbc:EmbeddedDocumentBinaryObject", NS).text
        else:
            inv.status = "warning" if status == 202 else "reported"
        db.commit()
    return inv


# ------------------------------------------------------------ إعادة المحاولة والتنبيهات

def retry_due(inv: Invoice, now: dt.datetime, base_seconds: int) -> bool:
    """تأخير متزايد: 1، 2، 4، 8... أضعاف الفاصل الأساسي، بحد أقصى ساعة."""
    if not inv.last_attempt_at:
        return True
    wait = min(base_seconds * (2 ** max(inv.submit_attempts - 1, 0)), 3600)
    return (now - inv.last_attempt_at).total_seconds() >= wait


def retry_pending(db: Session, base_seconds: int = 300) -> dict:
    now = dt.datetime.now()
    pending = db.scalars(select(Invoice).where(Invoice.status.in_(["signed", "error"])).order_by(Invoice.id)).all()
    done = {"attempted": 0, "succeeded": 0}
    for inv in pending:
        if not production_credentials(inv.egs_unit) or not retry_due(inv, now, base_seconds):
            continue
        done["attempted"] += 1
        try:
            submit_invoice(db, inv)
        except ValidationError:
            continue
        if inv.status in ("cleared", "reported", "warning"):
            done["succeeded"] += 1
    return done


def alerts(db: Session) -> list[dict]:
    now = dt.datetime.now()
    out = []
    for inv in db.scalars(select(Invoice).where(Invoice.status.in_(["signed", "error", "rejected"]))):
        created = dt.datetime.combine(inv.issue_date, dt.time.fromisoformat(inv.issue_time))
        age_h = (now - created).total_seconds() / 3600
        base = {"invoice_id": inv.id, "number": inv.number, "status": inv.status, "age_hours": round(age_h, 1)}
        if inv.status == "rejected":
            out.append({**base, "level": "bad", "message": f"الفاتورة {inv.number} مرفوضة من الهيئة وتحتاج تصحيحًا"})
        elif inv.subtype == "simplified" and age_h >= REPORTING_DEADLINE_HOURS:
            out.append({**base, "level": "bad", "message": f"تجاوزت الفاتورة {inv.number} مهلة الإبلاغ (24 ساعة)"})
        elif inv.subtype == "simplified" and age_h >= REPORTING_WARNING_HOURS:
            left = REPORTING_DEADLINE_HOURS - age_h
            out.append({**base, "level": "warn",
                        "message": f"الفاتورة {inv.number} لم يُبلغ عنها، متبقٍ {left:.1f} ساعة على المهلة"})
        elif inv.subtype == "standard":
            out.append({**base, "level": "warn",
                        "message": f"الفاتورة الضريبية {inv.number} لم تُعتمد بعد ولا يجوز تسليمها للعميل قبل اعتمادها"})
        else:
            out.append({**base, "level": "info", "message": f"الفاتورة {inv.number} بانتظار الإبلاغ (محاولات: {inv.submit_attempts})"})
    return sorted(out, key=lambda a: {"bad": 0, "warn": 1, "info": 2}[a["level"]])


class RetryWorker:
    """مهمة خلفية تعيد إرسال الفواتير المعلقة دوريًا."""

    def __init__(self, session_factory, interval: int):
        self.session_factory, self.interval = session_factory, interval
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="zatca-retry", daemon=True)

    def start(self):
        if self.interval > 0:
            self.thread.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        while not self._stop.wait(self.interval):
            try:
                with self.session_factory() as db:
                    r = retry_pending(db, self.interval)
                    if r["attempted"]:
                        log.info("retry: %s", r)
            except Exception:
                log.exception("retry worker failed")


def retry_interval() -> int:
    return int(os.environ.get("RETRY_INTERVAL_SECONDS", "300"))
