"""الاستيراد والتصدير من وإلى Excel (xlsx) و CSV."""
from __future__ import annotations

import csv
import datetime as dt
import io
from decimal import Decimal, InvalidOperation

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..models import Account, Customer, Product, Supplier
from . import accounting

# الحقل، العنوان العربي، إلزامي، النوع
FIELDS = {
    "customers": [
        ("name", "الاسم", True, str), ("kind", "النوع (business/individual)", False, str),
        ("vat_number", "الرقم الضريبي", False, str), ("id_scheme", "نوع الهوية (CRN/NAT/IQA...)", False, str),
        ("id_value", "رقم الهوية/السجل", False, str), ("street", "الشارع", False, str),
        ("building_number", "رقم المبنى", False, str), ("additional_number", "الرقم الإضافي", False, str),
        ("district", "الحي", False, str), ("city", "المدينة", False, str), ("postal_code", "الرمز البريدي", False, str),
        ("country", "الدولة", False, str), ("phone", "الجوال", False, str), ("email", "البريد الإلكتروني", False, str),
        ("opening_balance", "الرصيد الافتتاحي (مدين)", False, Decimal),
    ],
    "suppliers": [
        ("name", "الاسم", True, str), ("vat_number", "الرقم الضريبي", False, str), ("crn", "السجل التجاري", False, str),
        ("street", "الشارع", False, str), ("building_number", "رقم المبنى", False, str), ("district", "الحي", False, str),
        ("city", "المدينة", False, str), ("postal_code", "الرمز البريدي", False, str), ("country", "الدولة", False, str),
        ("phone", "الجوال", False, str), ("email", "البريد الإلكتروني", False, str),
        ("payment_terms_days", "مدة السداد (أيام)", False, int),
        ("opening_balance", "الرصيد الافتتاحي (دائن)", False, Decimal),
    ],
    "products": [
        ("name", "الاسم", True, str), ("sku", "الرمز", False, str), ("barcode", "الباركود", False, str),
        ("unit_price", "سعر البيع قبل الضريبة", True, Decimal), ("cost", "التكلفة", False, Decimal),
        ("tax_category", "فئة الضريبة (S/Z/E/O)", False, str), ("exemption_code", "سبب الإعفاء", False, str),
        ("unit_code", "الوحدة (PCE/KGM/HUR...)", False, str), ("stock_qty", "الكمية في المخزون", False, Decimal),
    ],
}
MODELS = {"customers": Customer, "suppliers": Supplier, "products": Product}
TITLES = {"customers": "العملاء", "suppliers": "الموردون", "products": "المنتجات"}
EXAMPLES = {
    "customers": ["شركة المثال التجارية", "business", "300000000000003", "", "", "الملك فهد", "1234", "5678", "العليا",
                  "الرياض", "12345", "SA", "0500000000", "info@example.com", 0],
    "suppliers": ["مؤسسة التوريد", "300000000000003", "1010000000", "التخصصي", "2222", "المعذر", "الرياض", "12345", "SA",
                  "0500000000", "", 30, 0],
    "products": ["منتج تجريبي", "P-001", "6280000000000", 100, 70, "S", "", "PCE", 10],
}


def _workbook(entity: str, rows: list[list]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = TITLES[entity]
    ws.sheet_view.rightToLeft = True
    ws.append([h for _, h, _, _ in FIELDS[entity]])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="0D6B4F")
        c.alignment = Alignment(horizontal="center")
    for r in rows:
        ws.append(r)
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = max(14, len(str(col[0].value)) + 4)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def template(entity: str) -> bytes:
    return _workbook(entity, [EXAMPLES[entity]])


def export(db: Session, entity: str) -> bytes:
    from .receivables import balances
    model = MODELS[entity]
    bal = balances(db, "customer" if entity == "customers" else "supplier") if entity != "products" else {}
    rows = []
    for o in db.scalars(select(model).order_by(model.id)):
        row = []
        for f, _, _, typ in FIELDS[entity]:
            v = bal.get(o.id, Decimal("0")) if f == "opening_balance" else getattr(o, f, "")
            row.append(float(v) if isinstance(v, Decimal) else v)
        rows.append(row)
    return _workbook(entity, rows)


def _read_rows(filename: str, content: bytes) -> list[dict]:
    if filename.lower().endswith(".csv"):
        text = content.decode("utf-8-sig", errors="replace")
        return list(csv.DictReader(io.StringIO(text)))
    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    it = ws.iter_rows(values_only=True)
    headers = [str(h).strip() if h is not None else "" for h in next(it, [])]
    rows = []
    for values in it:
        if values is None or all(v in (None, "") for v in values):
            continue
        rows.append({headers[i]: v for i, v in enumerate(values) if i < len(headers)})
    return rows


def _convert(value, typ):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if typ is Decimal:
        try:
            return Decimal(str(value).replace(",", "").strip())
        except InvalidOperation:
            raise ValueError("رقم غير صحيح")
    if typ is int:
        try:
            return int(Decimal(str(value).strip()))
        except (InvalidOperation, ValueError):
            raise ValueError("رقم غير صحيح")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _find_existing(db: Session, entity: str, data: dict):
    model = MODELS[entity]
    if entity == "products":
        conds = [model.sku == data["sku"]] if data.get("sku") else []
        if data.get("barcode"):
            conds.append(model.barcode == data["barcode"])
        if not conds:
            conds = [model.name == data["name"]]
        return db.scalar(select(model).where(or_(*conds)))
    if data.get("vat_number"):
        return db.scalar(select(model).where(model.vat_number == data["vat_number"]))
    return db.scalar(select(model).where(model.name == data["name"]))


def _opening_account(db: Session) -> Account:
    a = accounting.acc(db, "3901")
    if not a:
        a = Account(code="3901", name="الأرصدة الافتتاحية", type="equity")
        db.add(a)
        db.flush()
    return a


def post_opening_balance(db: Session, entity: str, obj, amount: Decimal):
    """رصيد العميل الافتتاحي مدين، ورصيد المورد دائن؛ القيمة السالبة تعكس الاتجاه."""
    eq = _opening_account(db)
    a = abs(Decimal(str(amount)))
    if entity == "customers":
        party = (accounting.acc(db, "1201"), {"customer_id": obj.id})
        debit_party = amount > 0
        label = f"رصيد افتتاحي للعميل {obj.name}"
    else:
        party = (accounting.acc(db, "2101"), {"supplier_id": obj.id})
        debit_party = amount < 0
        label = f"رصيد افتتاحي للمورد {obj.name}"
    lines = ([(party[0], a, 0, party[1]), (eq, 0, a)] if debit_party
             else [(eq, a, 0), (party[0], 0, a, party[1])])
    accounting.post_entry(db, dt.date.today(), label, lines, "opening", obj.id)


def import_file(db: Session, entity: str, filename: str, content: bytes, dry_run: bool = True) -> dict:
    fields = FIELDS[entity]
    lookup = {}
    for f, h, req, typ in fields:
        lookup[h] = lookup[f] = (f, req, typ)
    try:
        raw_rows = _read_rows(filename, content)
    except Exception:
        return {"ok": False, "errors": [{"row": 0, "messages": ["تعذر قراءة الملف. استخدم ملف Excel (xlsx) أو CSV"]}]}
    errors, created, updated, parsed = [], 0, 0, []
    for i, raw in enumerate(raw_rows, start=2):
        data, msgs = {}, []
        for key, value in raw.items():
            spec = lookup.get(str(key).strip())
            if not spec:
                continue
            f, _, typ = spec
            try:
                data[f] = _convert(value, typ)
            except ValueError as e:
                msgs.append(f"{key}: {e}")
        for f, h, req, _ in fields:
            if req and data.get(f) in (None, ""):
                msgs.append(f"«{h}» مطلوب")
        if data.get("vat_number") and not (len(data["vat_number"]) == 15 and data["vat_number"].isdigit()):
            msgs.append("الرقم الضريبي يجب أن يكون 15 رقمًا")
        if entity == "products":
            cat = (data.get("tax_category") or "S").upper()
            if cat not in ("S", "Z", "E", "O"):
                msgs.append("فئة الضريبة يجب أن تكون S أو Z أو E أو O")
            elif cat != "S" and not data.get("exemption_code"):
                msgs.append("المنتج غير الخاضع للنسبة الأساسية يحتاج سبب إعفاء")
            data["tax_category"] = cat
            data["tax_percent"] = Decimal("15") if cat == "S" else Decimal("0")
            if data.get("stock_qty") is not None:
                data["track_stock"] = True
        if msgs:
            errors.append({"row": i, "messages": msgs})
        else:
            parsed.append(data)

    if dry_run or errors:
        return {"ok": not errors, "dry_run": True, "rows": len(raw_rows), "valid": len(parsed), "errors": errors}

    model = MODELS[entity]
    for data in parsed:
        opening = data.pop("opening_balance", None)
        existing = _find_existing(db, entity, data)
        clean = {k: v for k, v in data.items() if v is not None}
        if existing:
            for k, v in clean.items():
                setattr(existing, k, v)
            obj = existing
            updated += 1
        else:
            obj = model(**clean)
            db.add(obj)
            created += 1
        db.flush()
        if opening and opening != 0 and not existing:
            post_opening_balance(db, entity, obj, opening)
    db.commit()
    return {"ok": True, "dry_run": False, "rows": len(raw_rows), "created": created, "updated": updated, "errors": []}
