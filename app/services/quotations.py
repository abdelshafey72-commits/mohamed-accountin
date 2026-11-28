"""عروض الأسعار وتحويلها إلى فواتير."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy.orm import Session

from ..models import Customer, EGSUnit, Product, Quotation, QuotationLine, User
from ..zatca.invoice import Line, money
from . import einvoicing
from .einvoicing import ValidationError
from .receivables import next_number

STATUSES = {"draft": "مسودة", "sent": "مُرسل", "accepted": "مقبول", "rejected": "مرفوض", "invoiced": "تمت فوترته"}


def _apply_lines(db: Session, q: Quotation, lines: list[dict]):
    errs, rows = [], []
    for ln in lines:
        ln = {k: v for k, v in ln.items() if v is not None}
        product = db.get(Product, ln["product_id"]) if ln.get("product_id") else None
        cat = ln.get("tax_category") or (product.tax_category if product else "S")
        pct = Decimal(str(ln.get("tax_percent", product.tax_percent if product else 15))) if cat == "S" else Decimal("0")
        zl = Line(name=ln.get("name") or (product.name if product else "بند"), quantity=Decimal(str(ln["quantity"])),
                  unit_price=Decimal(str(ln["unit_price"])), tax_category=cat, tax_percent=pct,
                  discount=Decimal(str(ln.get("discount") or 0)))
        if zl.quantity <= 0 or zl.unit_price < 0 or zl.net < 0:
            errs.append(f"بيانات البند «{zl.name}» غير صحيحة")
        rows.append(QuotationLine(product_id=product.id if product else None, name=zl.name, quantity=zl.quantity,
                                  unit_price=zl.unit_price, discount=zl.discount, tax_category=cat, tax_percent=pct,
                                  exemption_code=ln.get("exemption_code") or (product.exemption_code if product else ""),
                                  net=zl.net, vat=zl.vat))
    if not rows:
        errs.append("أضف بندًا واحدًا على الأقل")
    if errs:
        raise ValidationError(errs)
    q.lines = rows
    q.subtotal = money(sum((r.net for r in rows), Decimal("0")))
    q.vat_total = money(sum((r.vat for r in rows), Decimal("0")))
    q.total = q.subtotal + q.vat_total


def save_quotation(db: Session, data: dict, user: User | None, q: Quotation | None = None) -> Quotation:
    if q and q.status == "invoiced":
        raise ValidationError(["لا يمكن تعديل عرض سعر تمت فوترته"])
    if data.get("customer_id") and not db.get(Customer, data["customer_id"]):
        raise ValidationError(["العميل غير موجود"])
    if not q:
        q = Quotation(number=next_number(db, "quotation", "QT-"), created_by_id=user.id if user else None)
        db.add(q)
    q.customer_id = data.get("customer_id")
    q.date = data.get("date") or dt.date.today()
    q.valid_until = data.get("valid_until") or (q.date + dt.timedelta(days=15))
    q.notes, q.terms = data.get("notes", ""), data.get("terms", "")
    if data.get("status") in STATUSES and data["status"] != "invoiced":
        q.status = data["status"]
    _apply_lines(db, q, data.get("lines", []))
    db.flush()
    return q


def convert_to_invoice(db: Session, q: Quotation, subtype: str, unit: EGSUnit, user: User | None,
                       paid: bool, payment_means: str, due_date=None):
    if q.status == "invoiced":
        raise ValidationError(["تمت فوترة هذا العرض مسبقًا"])
    payload = {
        "subtype": subtype, "doc_type": "invoice", "customer_id": q.customer_id, "paid": paid,
        "payment_means": payment_means, "due_date": due_date, "note": f"بناءً على عرض السعر {q.number}",
        "lines": [{"product_id": l.product_id, "name": l.name, "quantity": l.quantity, "unit_price": l.unit_price,
                   "discount": l.discount, "tax_category": l.tax_category, "tax_percent": l.tax_percent,
                   "exemption_code": l.exemption_code} for l in q.lines],
    }
    inv = einvoicing.issue_invoice(db, payload, unit, user)
    q.status, q.invoice_id = "invoiced", inv.id
    db.commit()
    return inv
