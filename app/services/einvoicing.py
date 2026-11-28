"""عمليات الفوترة الإلكترونية: التسجيل لدى الهيئة، إصدار الفواتير، الاعتماد والإبلاغ."""
from __future__ import annotations

import base64
import datetime as dt
import re
import threading
import uuid as uuidlib
from decimal import Decimal

from lxml import etree
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Company, Customer, Invoice, InvoiceLine, Product
from ..security import decrypt, encrypt
from ..zatca.client import Credentials, ZatcaClient, ZatcaError
from ..zatca.constants import EXEMPTION_REASONS, FIRST_PIH, NS, SANDBOX_OTP
from ..zatca.csr import EGSInfo, csr_to_api_format, generate_csr, generate_private_key, generate_self_signed_cert
from ..zatca.invoice import InvoiceData, Line, Party
from ..zatca.signer import sign_invoice
from . import accounting

_chain_lock = threading.Lock()


class ValidationError(Exception):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


def get_company(db: Session, for_update=False) -> Company:
    q = select(Company)
    if for_update:
        q = q.with_for_update()
    c = db.scalar(q)
    if not c:
        c = Company(id=1, egs_serial=f"1-Hisab|2-1.0|3-{uuidlib.uuid4()}")
        db.add(c)
        db.commit()
    return c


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


def active_credentials(c: Company) -> Credentials | None:
    if c.production_token and c.production_secret_enc:
        return Credentials(c.production_token, decrypt(c.production_secret_enc))
    return None


def signing_material(c: Company) -> tuple[str, str, bool]:
    """(المفتاح الخاص، الشهادة، هل هي شهادة الهيئة)."""
    creds = active_credentials(c)
    if creds:
        key = decrypt(c.private_key_enc)
        cert = creds.certificate_b64
        # بيئة المطورين تعيد شهادة إنتاج تجريبية ثابتة لا تطابق مفتاحنا؛
        # في هذه الحالة نوقّع بشهادة الامتثال المطابقة للمفتاح.
        if not _cert_matches_key(cert, key) and c.compliance_token:
            cert = Credentials(c.compliance_token, "").certificate_b64
        return key, cert, True
    # عمل دون اتصال: مفتاح وشهادة محلية
    if not c.private_key_enc:
        c.private_key_enc = encrypt(generate_private_key())
    key = decrypt(c.private_key_enc)
    if not c.local_cert:
        c.local_cert = generate_self_signed_cert(_egs_info(c), key)
    return key, c.local_cert, False


def _cert_matches_key(cert_b64: str, key_pem: str) -> bool:
    from cryptography.hazmat.primitives import serialization as ser
    from ..zatca.csr import load_private_key
    from ..zatca.signer import load_certificate
    fmt = (ser.Encoding.DER, ser.PublicFormat.SubjectPublicKeyInfo)
    return (load_certificate(cert_b64).public_key().public_bytes(*fmt)
            == load_private_key(key_pem).public_key().public_bytes(*fmt))


def _egs_info(c: Company) -> EGSInfo:
    return EGSInfo(common_name=f"EGS-{c.vat_number or 'local'}", serial_number=c.egs_serial,
                   organization_name=c.name or "Local", organization_unit=c.branch_name or "Main",
                   vat_number=c.vat_number or "300000000000003", invoice_type="1100",
                   location=c.city or "Riyadh", industry=c.industry or "Retail")


# ------------------------------------------------------------ التسجيل (Onboarding)

def onboard(db: Session, otp: str | None, environment: str) -> dict:
    c = get_company(db)
    errs = validate_company(c)
    if errs:
        raise ValidationError(errs)
    if environment == "sandbox":
        otp = otp or SANDBOX_OTP
    if not otp:
        raise ValidationError(["رمز OTP مطلوب. استخرجه من بوابة فاتورة (fatoora.zatca.gov.sa)"])

    log = []
    client = ZatcaClient(environment)
    c.environment = environment
    c.egs_serial = f"1-Hisab|2-1.0|3-{uuidlib.uuid4()}"
    key = generate_private_key()
    info = _egs_info(c)
    info.common_name = f"EGS-{uuidlib.uuid4().hex[:8]}"
    csr = generate_csr(info, key, environment)
    c.private_key_enc, c.csr = encrypt(key), csr
    c.production_token = c.production_secret_enc = None
    log.append({"step": "إنشاء المفتاح الخاص وطلب الشهادة (CSR)", "ok": True})

    try:
        r = client.compliance_csid(csr_to_api_format(csr), otp)
    except ZatcaError as e:
        c.onboarding_status, c.onboarding_log = "failed", log + [{"step": "شهادة الامتثال", "ok": False, "detail": e.body}]
        db.commit()
        return {"status": c.onboarding_status, "log": c.onboarding_log}
    c.compliance_token = r["binarySecurityToken"]
    c.compliance_secret_enc = encrypt(r["secret"])
    c.compliance_request_id = str(r["requestID"])
    log.append({"step": "الحصول على شهادة الامتثال (Compliance CSID)", "ok": True})
    creds = Credentials(c.compliance_token, r["secret"])

    # فحوصات الامتثال: 6 نماذج (ضريبية/مبسطة × فاتورة/دائن/مدين)
    sample_customer = Party(name="عميل تجريبي", vat_number="399999999800003", street="الملك فهد",
                            building_number="1234", district="العليا", city="الرياض", postal_code="12345")
    pih, all_ok = FIRST_PIH, True
    now = dt.datetime.now()
    labels = {"standard": "ضريبية", "simplified": "مبسطة", "invoice": "فاتورة", "credit": "إشعار دائن", "debit": "إشعار مدين"}
    for i, (sub, doc) in enumerate([(s, d) for s in ("standard", "simplified") for d in ("invoice", "credit", "debit")], 1):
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
            msgs = [f'{m.get("code")}: {m.get("message")}' for m in vr.get("errorMessages", []) + vr.get("warningMessages", [])]
        except ZatcaError as e:
            ok, msgs = False, [str(e.body)]
        all_ok &= ok
        log.append({"step": f"فحص الامتثال: {labels[doc]} {labels[sub]}", "ok": ok, "detail": msgs or None})
        pih = s.invoice_hash

    if not all_ok:
        c.onboarding_status, c.onboarding_log = "failed", log
        db.commit()
        return {"status": c.onboarding_status, "log": log}

    try:
        p = client.production_csid(creds, c.compliance_request_id)
        c.production_token = p["binarySecurityToken"]
        c.production_secret_enc = encrypt(p["secret"])
        c.onboarding_status = "active"
        log.append({"step": "الحصول على شهادة الإنتاج (Production CSID)", "ok": True})
    except ZatcaError as e:
        c.onboarding_status = "failed"
        log.append({"step": "شهادة الإنتاج", "ok": False, "detail": e.body})

    # بدء سلسلة جديدة بعد التسجيل
    if c.onboarding_status == "active":
        c.local_cert = None
    c.onboarding_log = log
    db.commit()
    return {"status": c.onboarding_status, "log": log}


# ------------------------------------------------------------ إصدار الفواتير

def issue_invoice(db: Session, payload: dict) -> Invoice:
    """ينشئ الفاتورة، يوقعها، يربطها بالسلسلة، ويسجل القيد المحاسبي."""
    with _chain_lock:
        c = get_company(db, for_update=True)
        errs = validate_company(c)
        subtype, doc_type = payload["subtype"], payload.get("doc_type", "invoice")
        customer = db.get(Customer, payload["customer_id"]) if payload.get("customer_id") else None

        if subtype == "standard":
            if not customer:
                errs.append("الفاتورة الضريبية تتطلب اختيار عميل")
            else:
                if not (customer.street and customer.city and customer.district and customer.building_number and customer.postal_code):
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
            if code in ("VATEX-SA-EDU", "VATEX-SA-HEA") and not (customer and customer.id_scheme == "NAT" and customer.id_value):
                errs.append("الإعفاء للتعليم/الصحة للمواطنين يتطلب عميلًا برقم هوية وطنية (NAT)")
            zl = Line(name=ln.get("name") or (product.name if product else "بند"),
                      quantity=Decimal(str(ln["quantity"])), unit_price=Decimal(str(ln["unit_price"])),
                      tax_category=cat, tax_percent=pct, exemption_code=code,
                      exemption_reason=EXEMPTION_REASONS.get(code, code),
                      unit_code=product.unit_code if product else "PCE",
                      discount=Decimal(str(ln.get("discount") or 0)))
            if zl.quantity <= 0 or zl.unit_price < 0:
                errs.append("الكمية يجب أن تكون أكبر من صفر والسعر غير سالب")
            lines.append(zl)
            line_rows.append(InvoiceLine(product_id=product.id if product else None, name=zl.name,
                                         quantity=zl.quantity, unit_price=zl.unit_price, discount=zl.discount,
                                         tax_category=cat, tax_percent=pct, exemption_code=code,
                                         net=zl.net, vat=zl.vat))
        if errs:
            raise ValidationError(errs)

        now = dt.datetime.now()
        number = f"{c.invoice_prefix}{c.next_number:06d}"
        inv_data = InvoiceData(
            number=number, uuid=str(uuidlib.uuid4()), issue_date=now.strftime("%Y-%m-%d"),
            issue_time=now.strftime("%H:%M:%S"), subtype=subtype, doc_type=doc_type,
            icv=c.icv + 1, pih=c.last_hash or FIRST_PIH, supplier=supplier_party(c),
            customer=customer_party(customer), lines=lines,
            payment_means_code=payload.get("payment_means", "10"),
            billing_reference=payload.get("billing_reference", ""), reason=payload.get("reason", ""),
            note=payload.get("note", ""))
        key, cert, official = signing_material(c)
        signed = sign_invoice(inv_data, key, cert)
        totals = inv_data.totals

        inv = Invoice(number=number, uuid=inv_data.uuid, subtype=subtype, doc_type=doc_type,
                      customer_id=customer.id if customer else None, issue_date=now.date(),
                      issue_time=inv_data.issue_time, payment_means=inv_data.payment_means_code,
                      paid=bool(payload.get("paid", True)), billing_reference=inv_data.billing_reference,
                      reason=inv_data.reason, note=inv_data.note, subtotal=totals["tax_exclusive"],
                      vat_total=totals["tax"], total=totals["tax_inclusive"], icv=inv_data.icv, pih=inv_data.pih,
                      invoice_hash=signed.invoice_hash, qr=signed.qr, xml=signed.xml.decode(),
                      status="signed" if official else "local")
        inv.lines = line_rows
        db.add(inv)
        c.icv, c.last_hash, c.next_number = inv_data.icv, signed.invoice_hash, c.next_number + 1
        db.flush()

        # المخزون
        for ln in line_rows:
            p = db.get(Product, ln.product_id) if ln.product_id else None
            if p and p.track_stock:
                sign = 1 if doc_type == "credit" else -1
                p.stock_qty = Decimal(str(p.stock_qty)) + sign * Decimal(str(ln.quantity))

        accounting.post_invoice(db, inv)
        db.commit()

    if official and payload.get("submit", True):
        submit_invoice(db, inv)
    return inv


def submit_invoice(db: Session, inv: Invoice) -> Invoice:
    c = get_company(db)
    creds = active_credentials(c)
    if not creds:
        raise ValidationError(["المنشأة غير مسجلة لدى الهيئة بعد. أكمل خطوات الربط من صفحة «الربط مع الهيئة»"])
    if inv.status in ("cleared", "reported", "warning"):
        return inv
    if inv.status == "local":
        raise ValidationError(["هذه الفاتورة وُقعت بشهادة محلية قبل التسجيل ولا يمكن إرسالها. أصدر فاتورة جديدة"])
    client = ZatcaClient(c.environment)
    xml_b64 = base64.b64encode(inv.xml.encode()).decode()
    # في بيئة المطورين فقط: شهادة الإنتاج التجريبية لا تطابق مفتاحنا، فتُرسل الفواتير المبسطة
    # إلى نقطة فحص الامتثال (تتحقق من التوقيع كاملًا وتعيد REPORTED).
    sandbox_demo = (c.environment == "sandbox" and c.compliance_token
                    and not _cert_matches_key(creds.certificate_b64, decrypt(c.private_key_enc)))
    try:
        if inv.subtype == "standard":
            status, body = client.clearance(creds, inv.invoice_hash, inv.uuid, xml_b64)
        elif sandbox_demo:
            ccreds = Credentials(c.compliance_token, decrypt(c.compliance_secret_enc))
            body = client.compliance_check(ccreds, inv.invoice_hash, inv.uuid, xml_b64)
            status = 400 if body.get("validationResults", {}).get("status") == "ERROR" else (
                202 if body.get("validationResults", {}).get("warningMessages") else 200)
        else:
            status, body = client.reporting(creds, inv.invoice_hash, inv.uuid, xml_b64)
    except ZatcaError as e:
        inv.status, inv.zatca_response = "error", {"http": e.status, "body": e.body}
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
