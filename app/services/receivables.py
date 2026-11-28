"""الذمم المدينة والدائنة: سندات القبض والصرف، توزيع الدفعات، كشوف الحساب، وأعمار الديون."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (Account, Counter, Customer, Invoice, JournalEntry, JournalLine, Purchase, Supplier, User,
                      Voucher, VoucherAllocation)
from . import accounting
from .einvoicing import ValidationError

D0 = Decimal("0")
AR, AP = "1201", "2101"


def next_number(db: Session, key: str, prefix: str) -> str:
    c = db.get(Counter, key)
    if not c:
        c = Counter(key=key, value=0)
        db.add(c)
    c.value += 1
    db.flush()
    return f"{prefix}{c.value:06d}"


# ------------------------------------------------------------ المبالغ المستحقة

def _allocated(db: Session, *, invoice_id=None, purchase_id=None) -> Decimal:
    q = select(func.coalesce(func.sum(VoucherAllocation.amount), 0))
    q = q.where(VoucherAllocation.invoice_id == invoice_id) if invoice_id else q.where(
        VoucherAllocation.purchase_id == purchase_id)
    return Decimal(str(db.scalar(q)))


def invoice_outstanding(db: Session, inv: Invoice) -> Decimal:
    """المتبقي على فاتورة آجلة = الإجمالي - التحصيلات - الإشعارات الدائنة الآجلة المرتبطة بها."""
    if inv.paid or inv.doc_type == "credit" or inv.status == "rejected":
        return D0
    credits = db.scalar(select(func.coalesce(func.sum(Invoice.total), 0)).where(
        Invoice.doc_type == "credit", Invoice.paid.is_(False), Invoice.billing_reference == inv.number,
        Invoice.customer_id == inv.customer_id, Invoice.status != "rejected"))
    return max(Decimal(str(inv.total)) - _allocated(db, invoice_id=inv.id) - Decimal(str(credits)), D0)


def purchase_outstanding(db: Session, p: Purchase) -> Decimal:
    if p.paid:
        return D0
    return max(Decimal(str(p.total)) - _allocated(db, purchase_id=p.id), D0)


def payment_state(total, outstanding) -> str:
    if outstanding <= 0:
        return "paid"
    return "partial" if outstanding < Decimal(str(total)) else "unpaid"


def open_invoices(db: Session, customer_id: int) -> list[dict]:
    out = []
    q = select(Invoice).where(Invoice.customer_id == customer_id, Invoice.paid.is_(False),
                              Invoice.doc_type != "credit").order_by(Invoice.issue_date, Invoice.id)
    for inv in db.scalars(q):
        o = invoice_outstanding(db, inv)
        if o > 0:
            out.append({"id": inv.id, "number": inv.number, "date": inv.issue_date, "due_date": inv.due_date,
                        "total": inv.total, "outstanding": o})
    return out


def open_purchases(db: Session, supplier_id: int) -> list[dict]:
    out = []
    q = select(Purchase).where(Purchase.supplier_id == supplier_id, Purchase.paid.is_(False)).order_by(
        Purchase.date, Purchase.id)
    for p in db.scalars(q):
        o = purchase_outstanding(db, p)
        if o > 0:
            out.append({"id": p.id, "number": p.reference or f"P-{p.id}", "date": p.date, "due_date": p.due_date,
                        "total": p.total, "outstanding": o})
    return out


# ------------------------------------------------------------ السندات

def create_voucher(db: Session, data: dict, user: User | None) -> Voucher:
    kind = data["kind"]
    if kind not in ("receipt", "payment"):
        raise ValidationError(["نوع السند غير صحيح"])
    amount = Decimal(str(data["amount"])).quantize(Decimal("0.01"))
    errs = []
    if amount <= 0:
        errs.append("المبلغ يجب أن يكون أكبر من صفر")
    customer = supplier = None
    if kind == "receipt":
        customer = db.get(Customer, data.get("customer_id") or 0)
        if not customer:
            errs.append("اختر العميل")
    else:
        supplier = db.get(Supplier, data.get("supplier_id") or 0)
        if not supplier:
            errs.append("اختر المورد")
    method = data.get("method", "cash")
    cash_acc = accounting.acc(db, "1101" if method == "cash" else "1102")
    if errs:
        raise ValidationError(errs)

    # التوزيع: يدوي إن أُرسل، وإلا تلقائيًا على الأقدم فالأحدث
    open_docs = open_invoices(db, customer.id) if customer else open_purchases(db, supplier.id)
    by_id = {d["id"]: d for d in open_docs}
    allocations: list[tuple[int, Decimal]] = []
    if data.get("allocations"):
        for a in data["allocations"]:
            amt = Decimal(str(a["amount"])).quantize(Decimal("0.01"))
            if amt <= 0:
                continue
            doc = by_id.get(a["id"])
            if not doc:
                errs.append("إحدى الفواتير المختارة غير مستحقة أو لا تخص هذا الطرف")
            elif amt > doc["outstanding"]:
                errs.append(f"المبلغ الموزع على {doc['number']} أكبر من المتبقي عليها ({doc['outstanding']})")
            allocations.append((a["id"], amt))
        if sum((a for _, a in allocations), D0) > amount:
            errs.append("مجموع التوزيع أكبر من مبلغ السند")
    else:
        remaining = amount
        for d in open_docs:
            if remaining <= 0:
                break
            a = min(remaining, d["outstanding"])
            allocations.append((d["id"], a))
            remaining -= a
    if errs:
        raise ValidationError(errs)

    date = data.get("date") or dt.date.today()
    v = Voucher(number=next_number(db, kind, "RV-" if kind == "receipt" else "PV-"), kind=kind, date=date,
                customer_id=customer.id if customer else None, supplier_id=supplier.id if supplier else None,
                amount=amount, method=method, account_id=cash_acc.id, reference=data.get("reference", ""),
                notes=data.get("notes", ""), created_by_id=user.id if user else None)
    for doc_id, amt in allocations:
        v.allocations.append(VoucherAllocation(invoice_id=doc_id if customer else None,
                                               purchase_id=doc_id if supplier else None, amount=amt))
    db.add(v)
    db.flush()
    if customer:
        lines = [(cash_acc, amount, 0), (accounting.acc(db, AR), 0, amount, {"customer_id": customer.id})]
        desc = f"سند قبض {v.number} من {customer.name}"
    else:
        lines = [(accounting.acc(db, AP), amount, 0, {"supplier_id": supplier.id}), (cash_acc, 0, amount)]
        desc = f"سند صرف {v.number} إلى {supplier.name}"
    accounting.post_entry(db, date, desc, lines, "voucher", v.id)
    return v


# ------------------------------------------------------------ كشف الحساب

def statement(db: Session, *, customer_id=None, supplier_id=None, date_from=None, date_to=None) -> dict:
    """كشف حساب من واقع القيود على حساب العملاء (1201) أو الموردين (2101)."""
    code = AR if customer_id else AP
    account = accounting.acc(db, code)
    partner_col = JournalLine.customer_id if customer_id else JournalLine.supplier_id
    partner_id = customer_id or supplier_id
    base = (select(JournalEntry.date, JournalEntry.description, JournalEntry.source, JournalEntry.source_id,
                   JournalLine.debit, JournalLine.credit)
            .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
            .where(JournalLine.account_id == account.id, partner_col == partner_id))
    opening = D0
    if date_from:
        ob = select(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0)).join(
            JournalEntry, JournalEntry.id == JournalLine.entry_id).where(
            JournalLine.account_id == account.id, partner_col == partner_id, JournalEntry.date < date_from)
        opening = Decimal(str(db.scalar(ob)))
        base = base.where(JournalEntry.date >= date_from)
    if date_to:
        base = base.where(JournalEntry.date <= date_to)
    sign = 1 if customer_id else -1   # رصيد العميل مدين، ورصيد المورد دائن
    balance = opening * sign
    rows = []
    for date, desc, source, source_id, d, c in db.execute(base.order_by(JournalEntry.date, JournalEntry.id)):
        d, c = Decimal(str(d)), Decimal(str(c))
        balance += (d - c) * sign
        rows.append({"date": date, "description": desc, "source": source, "source_id": source_id,
                     "debit": d, "credit": c, "balance": balance})
    return {"opening_balance": opening * sign, "rows": rows, "closing_balance": balance,
            "total_debit": sum((r["debit"] for r in rows), D0), "total_credit": sum((r["credit"] for r in rows), D0)}


def balances(db: Session, kind: str) -> dict[int, Decimal]:
    code = AR if kind == "customer" else AP
    col = JournalLine.customer_id if kind == "customer" else JournalLine.supplier_id
    q = (select(col, func.sum(JournalLine.debit - JournalLine.credit)).where(
        JournalLine.account_id == accounting.acc(db, code).id, col.is_not(None)).group_by(col))
    sign = 1 if kind == "customer" else -1
    return {pid: Decimal(str(v)) * sign for pid, v in db.execute(q)}


# ------------------------------------------------------------ أعمار الديون

BUCKETS = [("current", "غير مستحقة بعد"), ("d30", "1-30 يومًا"), ("d60", "31-60 يومًا"),
           ("d90", "61-90 يومًا"), ("d90p", "أكثر من 90 يومًا")]


def _bucket(due: dt.date, as_of: dt.date) -> str:
    days = (as_of - due).days
    if days <= 0:
        return "current"
    if days <= 30:
        return "d30"
    if days <= 60:
        return "d60"
    if days <= 90:
        return "d90"
    return "d90p"


def aging(db: Session, kind: str, as_of: dt.date | None = None) -> dict:
    as_of = as_of or dt.date.today()
    parties: dict[int, dict] = {}
    if kind == "customer":
        docs = db.scalars(select(Invoice).where(Invoice.paid.is_(False), Invoice.doc_type != "credit",
                                                Invoice.customer_id.is_not(None)))
        for inv in docs:
            o = invoice_outstanding(db, inv)
            if o <= 0:
                continue
            due = inv.due_date or inv.issue_date
            p = parties.setdefault(inv.customer_id, {"id": inv.customer_id, "name": inv.customer.name,
                                                     **{k: D0 for k, _ in BUCKETS}, "total": D0})
            p[_bucket(due, as_of)] += o
            p["total"] += o
    else:
        for pu in db.scalars(select(Purchase).where(Purchase.paid.is_(False), Purchase.supplier_id.is_not(None))):
            o = purchase_outstanding(db, pu)
            if o <= 0:
                continue
            due = pu.due_date or pu.date
            p = parties.setdefault(pu.supplier_id, {"id": pu.supplier_id, "name": pu.supplier.name,
                                                    **{k: D0 for k, _ in BUCKETS}, "total": D0})
            p[_bucket(due, as_of)] += o
            p["total"] += o
    rows = sorted(parties.values(), key=lambda r: -r["total"])
    totals = {k: sum((r[k] for r in rows), D0) for k, _ in BUCKETS}
    totals["total"] = sum((r["total"] for r in rows), D0)
    return {"as_of": as_of, "buckets": BUCKETS, "rows": rows, "totals": totals}
