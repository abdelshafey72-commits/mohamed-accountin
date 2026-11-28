"""المحرك المحاسبي: دليل الحسابات، القيود التلقائية، والتقارير المالية."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Account, Invoice, InvoiceLine, JournalEntry, JournalLine, Purchase

D0 = Decimal("0")

DEFAULT_CHART = [
    ("1101", "الصندوق", "asset"),
    ("1102", "البنك", "asset"),
    ("1201", "العملاء (الذمم المدينة)", "asset"),
    ("1301", "المخزون", "asset"),
    ("1401", "ضريبة القيمة المضافة - المدخلات", "asset"),
    ("1501", "الأصول الثابتة", "asset"),
    ("2101", "الموردون (الذمم الدائنة)", "liability"),
    ("2201", "ضريبة القيمة المضافة - المخرجات", "liability"),
    ("2301", "مصروفات مستحقة", "liability"),
    ("3101", "رأس المال", "equity"),
    ("3201", "الأرباح المبقاة", "equity"),
    ("4101", "المبيعات", "revenue"),
    ("4102", "مردودات ومسموحات المبيعات", "revenue"),
    ("4201", "إيرادات أخرى", "revenue"),
    ("5101", "تكلفة المبيعات", "expense"),
    ("5201", "الرواتب والأجور", "expense"),
    ("5202", "الإيجار", "expense"),
    ("5203", "الكهرباء والمياه", "expense"),
    ("5204", "الاتصالات والإنترنت", "expense"),
    ("5205", "مصروفات عمومية وإدارية", "expense"),
    ("5206", "مشتريات بضاعة", "expense"),
]


def seed_chart(db: Session):
    if db.scalar(select(func.count(Account.id))):
        return
    for code, name, typ in DEFAULT_CHART:
        db.add(Account(code=code, name=name, type=typ))
    db.commit()


def acc(db: Session, code: str) -> Account:
    return db.scalar(select(Account).where(Account.code == code))


def post_entry(db: Session, date, description, lines, source="manual", source_id=None) -> JournalEntry:
    """lines: [(account, debit, credit)] أو [(account, debit, credit, {"customer_id": .., "supplier_id": ..})]"""
    total_d = sum((Decimal(str(l[1])) for l in lines), D0)
    total_c = sum((Decimal(str(l[2])) for l in lines), D0)
    if total_d != total_c:
        raise ValueError(f"القيد غير متوازن: مدين {total_d} ≠ دائن {total_c}")
    entry = JournalEntry(date=date, description=description, source=source, source_id=source_id)
    for line in lines:
        account, d, c = line[:3]
        partner = line[3] if len(line) > 3 else {}
        if Decimal(str(d)) == 0 and Decimal(str(c)) == 0:
            continue
        entry.lines.append(JournalLine(account_id=account.id, debit=d, credit=c,
                                       customer_id=partner.get("customer_id"),
                                       supplier_id=partner.get("supplier_id")))
    db.add(entry)
    return entry


def _cash_account(db, payment_means: str, paid: bool) -> Account:
    if not paid:
        return acc(db, "1201")
    return acc(db, "1101" if payment_means == "10" else "1102")


def post_invoice(db: Session, inv: Invoice):
    cash = _cash_account(db, inv.payment_means, inv.paid)
    sales, vat_out, returns = acc(db, "4101"), acc(db, "2201"), acc(db, "4102")
    label = {"invoice": "فاتورة مبيعات", "credit": "إشعار دائن", "debit": "إشعار مدين"}[inv.doc_type]
    desc = f"{label} رقم {inv.number}"
    partner = {"customer_id": inv.customer_id}
    if inv.doc_type == "credit":
        lines = [(returns, inv.subtotal, 0), (vat_out, inv.vat_total, 0), (cash, 0, inv.total, partner)]
    else:
        lines = [(cash, inv.total, 0, partner), (sales, 0, inv.subtotal), (vat_out, 0, inv.vat_total)]
    post_entry(db, inv.issue_date, desc, lines, "invoice", inv.id)


def post_purchase(db: Session, p: Purchase):
    credit_acc = acc(db, "1101") if p.paid else acc(db, "2101")
    lines = [(p.account, p.net, 0), (acc(db, "1401"), p.vat, 0), (credit_acc, 0, p.total, {"supplier_id": p.supplier_id})]
    post_entry(db, p.date, f"مشتريات من {p.supplier_name} {p.reference}".strip(), lines, "purchase", p.id)


# ---------------------------------------------------------------- التقارير

def _balances(db: Session, date_from=None, date_to=None):
    q = (select(Account, func.coalesce(func.sum(JournalLine.debit), 0), func.coalesce(func.sum(JournalLine.credit), 0))
         .join(JournalLine, JournalLine.account_id == Account.id, isouter=True)
         .join(JournalEntry, JournalEntry.id == JournalLine.entry_id, isouter=True))
    if date_from:
        q = q.where((JournalEntry.date >= date_from) | (JournalEntry.id.is_(None)))
    if date_to:
        q = q.where((JournalEntry.date <= date_to) | (JournalEntry.id.is_(None)))
    q = q.group_by(Account.id).order_by(Account.code)
    return [(a, Decimal(str(d)), Decimal(str(c))) for a, d, c in db.execute(q).all()]


def _sums(db: Session, *, start=None, end=None, before=None) -> dict[int, tuple[Decimal, Decimal]]:
    """مجاميع المدين والدائن لكل حساب ضمن فترة (أو قبل تاريخ)."""
    q = (select(JournalLine.account_id, func.coalesce(func.sum(JournalLine.debit), 0),
                func.coalesce(func.sum(JournalLine.credit), 0))
         .join(JournalEntry, JournalEntry.id == JournalLine.entry_id))
    if before:
        q = q.where(JournalEntry.date < before)
    if start:
        q = q.where(JournalEntry.date >= start)
    if end:
        q = q.where(JournalEntry.date <= end)
    return {aid: (Decimal(str(d)), Decimal(str(c))) for aid, d, c in db.execute(q.group_by(JournalLine.account_id))}


def _split(v: Decimal) -> tuple[Decimal, Decimal]:
    return (v, D0) if v > 0 else (D0, -v)


def trial_balance(db: Session, date_from=None, date_to=None):
    """ميزان المراجعة بالأرصدة والمجاميع: أول المدة، حركة الفترة، آخر المدة."""
    opening = _sums(db, before=date_from) if date_from else {}
    period = _sums(db, start=date_from, end=date_to)
    rows = []
    keys = ("opening_debit", "opening_credit", "debit", "credit", "balance_debit", "balance_credit")
    totals = {k: D0 for k in keys}
    for a in db.scalars(select(Account).order_by(Account.code)):
        od, oc = opening.get(a.id, (D0, D0))
        pd, pc = period.get(a.id, (D0, D0))
        if not any((od, oc, pd, pc)):
            continue
        o_dr, o_cr = _split(od - oc)
        c_dr, c_cr = _split(od - oc + pd - pc)
        row = {"id": a.id, "code": a.code, "name": a.name, "type": a.type, "opening_debit": o_dr, "opening_credit": o_cr,
               "debit": pd, "credit": pc, "balance_debit": c_dr, "balance_credit": c_cr}
        rows.append(row)
        for k in keys:
            totals[k] += row[k]
    return {"rows": rows, **{f"total_{k}": v for k, v in totals.items()},
            "total_debit": totals["debit"], "total_credit": totals["credit"]}


def ledger(db: Session, account_id: int, date_from=None, date_to=None):
    """كشف حساب لأي حساب في الدليل (دفتر الأستاذ العام)."""
    a = db.get(Account, account_id)
    od, oc = _sums(db, before=date_from).get(account_id, (D0, D0)) if date_from else (D0, D0)
    balance = od - oc
    q = (select(JournalEntry, JournalLine).join(JournalLine, JournalLine.entry_id == JournalEntry.id)
         .where(JournalLine.account_id == account_id))
    if date_from:
        q = q.where(JournalEntry.date >= date_from)
    if date_to:
        q = q.where(JournalEntry.date <= date_to)
    rows, td, tc = [], D0, D0
    for e, l in db.execute(q.order_by(JournalEntry.date, JournalEntry.id, JournalLine.id)):
        d, c = Decimal(str(l.debit)), Decimal(str(l.credit))
        balance += d - c
        td += d
        tc += c
        rows.append({"date": e.date, "entry_id": e.id, "description": e.description, "source": e.source,
                     "source_id": e.source_id, "debit": d, "credit": c, "balance": balance})
    return {"account": {"id": a.id, "code": a.code, "name": a.name, "type": a.type},
            "opening_balance": od - oc, "rows": rows, "total_debit": td, "total_credit": tc, "closing_balance": balance}


def sales_report(db: Session, group: str, date_from=None, date_to=None):
    """تقرير المبيعات حسب العميل أو المنتج أو الشهر (الإشعارات الدائنة تُخصم)."""
    q = select(Invoice, InvoiceLine).join(InvoiceLine, InvoiceLine.invoice_id == Invoice.id).where(
        Invoice.status != "rejected")
    if date_from:
        q = q.where(Invoice.issue_date >= date_from)
    if date_to:
        q = q.where(Invoice.issue_date <= date_to)
    groups: dict = {}
    for inv, ln in db.execute(q):
        k = -1 if inv.doc_type == "credit" else 1
        if group == "customer":
            key, label = inv.customer_id or 0, (inv.customer.name if inv.customer else "عملاء نقديون")
        elif group == "product":
            key, label = ln.product_id or f"n:{ln.name}", ln.name
        else:
            key = label = inv.issue_date.strftime("%Y-%m")
        g = groups.setdefault(key, {"key": str(key), "label": label, "invoices": set(), "quantity": D0,
                                    "net": D0, "vat": D0, "total": D0})
        g["invoices"].add(inv.id)
        g["quantity"] += k * Decimal(str(ln.quantity))
        g["net"] += k * Decimal(str(ln.net))
        g["vat"] += k * Decimal(str(ln.vat))
        g["total"] += k * (Decimal(str(ln.net)) + Decimal(str(ln.vat)))
    rows = []
    for g in groups.values():
        g["count"] = len(g.pop("invoices"))
        rows.append(g)
    rows.sort(key=(lambda r: r["label"]) if group == "month" else (lambda r: -r["total"]))
    totals = {k: sum((r[k] for r in rows), D0) for k in ("net", "vat", "total")}
    return {"group": group, "rows": rows, "totals": totals}


def income_statement(db: Session, date_from=None, date_to=None):
    revenue, expenses = [], []
    for a, d, c in _balances(db, date_from, date_to):
        if a.type == "revenue" and (d or c):
            revenue.append({"code": a.code, "name": a.name, "amount": c - d})
        elif a.type == "expense" and (d or c):
            expenses.append({"code": a.code, "name": a.name, "amount": d - c})
    tr = sum((r["amount"] for r in revenue), D0)
    te = sum((e["amount"] for e in expenses), D0)
    return {"revenue": revenue, "expenses": expenses, "total_revenue": tr, "total_expenses": te, "net_income": tr - te}


def balance_sheet(db: Session, date_to=None):
    groups = {"asset": [], "liability": [], "equity": []}
    for a, d, c in _balances(db, None, date_to):
        if a.type in groups and (d or c):
            amount = d - c if a.type == "asset" else c - d
            groups[a.type].append({"code": a.code, "name": a.name, "amount": amount})
    net = income_statement(db, None, date_to)["net_income"]
    groups["equity"].append({"code": "", "name": "صافي ربح (خسارة) الفترة", "amount": net})
    totals = {k: sum((x["amount"] for x in v), D0) for k, v in groups.items()}
    return {**groups, "total_assets": totals["asset"], "total_liabilities": totals["liability"],
            "total_equity": totals["equity"], "balanced": totals["asset"] == totals["liability"] + totals["equity"]}


def vat_return(db: Session, date_from: dt.date, date_to: dt.date):
    """إقرار ضريبة القيمة المضافة (مبسّط حسب نموذج الهيئة)."""
    q = (select(Invoice.doc_type, InvoiceLine.tax_category,
                func.sum(InvoiceLine.net), func.sum(InvoiceLine.vat))
         .join(InvoiceLine, InvoiceLine.invoice_id == Invoice.id)
         .where(Invoice.issue_date >= date_from, Invoice.issue_date <= date_to,
                Invoice.status.notin_(["rejected"]))
         .group_by(Invoice.doc_type, InvoiceLine.tax_category))
    cats = {k: {"sales": D0, "adjustments": D0, "vat": D0} for k in ("S", "Z", "E", "O")}
    for doc_type, cat, net, vat in db.execute(q).all():
        net, vat = Decimal(str(net or 0)), Decimal(str(vat or 0))
        c = cats.setdefault(cat, {"sales": D0, "adjustments": D0, "vat": D0})
        if doc_type == "credit":
            c["adjustments"] -= net
            c["vat"] -= vat
        else:
            c["sales"] += net
            c["vat"] += vat
    pq = select(func.coalesce(func.sum(Purchase.net), 0), func.coalesce(func.sum(Purchase.vat), 0)).where(
        Purchase.date >= date_from, Purchase.date <= date_to)
    p_net, p_vat = db.execute(pq).one()
    p_net, p_vat = Decimal(str(p_net)), Decimal(str(p_vat))
    output_vat = sum((c["vat"] for c in cats.values()), D0)
    return {
        "from": date_from, "to": date_to,
        "sales": {
            "standard": cats["S"], "zero_rated": cats["Z"], "exempt": cats["E"], "out_of_scope": cats["O"],
        },
        "total_sales": sum((c["sales"] + c["adjustments"] for c in cats.values()), D0),
        "output_vat": output_vat,
        "purchases": {"net": p_net, "vat": p_vat},
        "input_vat": p_vat,
        "net_vat_due": output_vat - p_vat,
    }
