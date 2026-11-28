"""اختبارات السندات والدفعات الجزئية وكشوف الحساب وأعمار الديون وعروض الأسعار والاستيراد من Excel."""
import datetime as dt
import io

import pytest
from openpyxl import Workbook, load_workbook

CUST = dict(name="شركة الذمم", vat_number="399999999700003", street="الملك فهد", building_number="1234",
            district="العليا", city="الرياض", postal_code="12345")


def _invoice(c, customer_id, price, paid=False, doc_type="invoice", ref="", reason=""):
    r = c.post("/api/invoices", json={"subtype": "standard", "doc_type": doc_type, "customer_id": customer_id, "paid": paid,
                                     "payment_means": "30", "billing_reference": ref, "reason": reason,
                                     "lines": [{"name": "خدمة", "quantity": 1, "unit_price": price}]})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def customer(admin):
    return admin.post("/api/customers", json=CUST).json()


def test_partial_payment_statement_and_aging(admin, customer):
    c, cid = admin, customer["id"]
    inv1 = _invoice(c, cid, 1000)                     # 1150 شامل الضريبة
    inv2 = _invoice(c, cid, 200)                      # 230
    assert inv1["payment_state"] == "unpaid" and inv1["outstanding"] == 1150.0 and inv1["due_date"]

    open_ = c.get(f"/api/customers/{cid}/open-invoices").json()
    assert [o["number"] for o in open_] == [inv1["number"], inv2["number"]]

    # سند قبض جزئي يوزع تلقائيًا على الأقدم
    v = c.post("/api/vouchers", json={"kind": "receipt", "customer_id": cid, "amount": 500, "method": "bank"}).json()
    assert v["number"].startswith("RV-") and v["allocations"] == [{"number": inv1["number"], "amount": 500.0}]
    got = c.get(f"/api/invoices/{inv1['id']}").json()
    assert got["outstanding"] == 650.0 and got["payment_state"] == "partial"

    # توزيع يدوي يتجاوز المتبقي -> خطأ
    r = c.post("/api/vouchers", json={"kind": "receipt", "customer_id": cid, "amount": 1000,
                                     "allocations": [{"id": inv2["id"], "amount": 999}]})
    assert r.status_code == 422

    # إشعار دائن آجل مرتبط بالفاتورة الثانية يقلل المتبقي عليها
    _invoice(c, cid, 100, doc_type="credit", ref=inv2["number"], reason="خصم")
    assert c.get(f"/api/invoices/{inv2['id']}").json()["outstanding"] == 115.0

    st = c.get(f"/api/customers/{cid}/statement").json()
    assert st["closing_balance"] == 1150 + 230 - 500 - 115
    assert st["rows"][-1]["balance"] == st["closing_balance"]
    bal = [x for x in c.get("/api/customers").json() if x["id"] == cid][0]["balance"]
    assert bal == st["closing_balance"]

    ag = c.get("/api/reports/aging", params={"kind": "customer"}).json()
    row = [r for r in ag["rows"] if r["id"] == cid][0]
    assert row["total"] == 650 + 115 and row["current"] == row["total"]
    later = (dt.date.today() + dt.timedelta(days=75)).isoformat()
    row = [r for r in c.get("/api/reports/aging", params={"kind": "customer", "as_of": later}).json()["rows"] if r["id"] == cid][0]
    assert row["d60"] == row["total"]          # مستحقة بعد 30 يومًا، وبعد 75 يومًا تكون متأخرة 45 يومًا

    # سند قبض يسدد الباقي بالكامل
    c.post("/api/vouchers", json={"kind": "receipt", "customer_id": cid, "amount": 765})
    assert c.get(f"/api/customers/{cid}/open-invoices").json() == []
    assert c.get(f"/api/customers/{cid}/statement").json()["closing_balance"] == 0
    tb = c.get("/api/reports/trial-balance").json()
    assert tb["total_debit"] == tb["total_credit"]


def test_supplier_purchase_and_payment(admin):
    c = admin
    sup = c.post("/api/suppliers", json={"name": "مورد الاختبار", "vat_number": "300000000000003", "payment_terms_days": 45}).json()
    accs = {a["code"]: a["id"] for a in c.get("/api/accounts").json()}
    assert c.post("/api/purchases", json=dict(date="2026-01-10", supplier_name="بدون مورد", account_id=accs["5206"],
                                             net=100, vat=15, paid=False)).status_code == 422
    p = c.post("/api/purchases", json=dict(date="2026-01-10", supplier_id=sup["id"], reference="B-77",
                                          account_id=accs["5206"], net=1000, vat=150, paid=False)).json()
    assert p["supplier_name"] == "مورد الاختبار" and p["due_date"] == "2026-02-24"
    v = c.post("/api/vouchers", json={"kind": "payment", "supplier_id": sup["id"], "amount": 400}).json()
    assert v["number"].startswith("PV-") and v["allocations"][0]["number"] == "B-77"
    st = c.get(f"/api/suppliers/{sup['id']}/statement").json()
    assert st["closing_balance"] == 750.0
    pl = [x for x in c.get("/api/purchases").json() if x["id"] == p["id"]][0]
    assert pl["payment_state"] == "partial" and pl["outstanding"] == 750.0
    ag = c.get("/api/reports/aging", params={"kind": "supplier", "as_of": "2026-03-01"}).json()
    assert [r for r in ag["rows"] if r["id"] == sup["id"]][0]["d30"] == 750.0
    assert c.delete(f"/api/suppliers/{sup['id']}").status_code == 409


def test_quotation_to_invoice(admin, customer):
    c = admin
    q = c.post("/api/quotations", json={"customer_id": customer["id"], "notes": "صالح 15 يومًا",
                                       "lines": [{"name": "تحليل بيانات", "quantity": 2, "unit_price": 1500, "discount": 100}]}).json()
    assert q["number"].startswith("QT-") and q["total"] == 3335.0 and q["status"] == "draft"
    q = c.put(f"/api/quotations/{q['id']}", json={"customer_id": customer["id"], "status": "accepted",
                                                  "lines": [{"name": "تحليل بيانات", "quantity": 3, "unit_price": 1500}]}).json()
    assert q["total"] == 5175.0 and q["status"] == "accepted"
    inv = c.post(f"/api/quotations/{q['id']}/convert", json={"subtype": "standard", "paid": False}).json()
    assert inv["total"] == 5175.0 and inv["payment_state"] == "unpaid" and q["number"] in inv["note"]
    q2 = c.get(f"/api/quotations/{q['id']}").json()
    assert q2["status"] == "invoiced" and q2["invoice_id"] == inv["id"]
    assert c.post(f"/api/quotations/{q['id']}/convert", json={"subtype": "standard"}).status_code == 422
    assert c.put(f"/api/quotations/{q['id']}", json={"lines": [{"name": "x", "quantity": 1, "unit_price": 1}]}).status_code == 422


def _xlsx(headers, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_excel_import_export(admin):
    c = admin
    t = c.get("/api/excel/customers/template")
    assert t.status_code == 200 and load_workbook(io.BytesIO(t.content)).active["A1"].value == "الاسم"

    bad = _xlsx(["الاسم", "الرقم الضريبي"], [["", "123"], ["عميل سليم", ""]])
    r = c.post("/api/excel/customers/import", params={"dry_run": "true"},
               files={"file": ("c.xlsx", bad, "application/octet-stream")}).json()
    assert not r["ok"] and r["errors"][0]["row"] == 2 and len(r["errors"][0]["messages"]) == 2

    good = _xlsx(["الاسم", "المدينة", "الرصيد الافتتاحي (مدين)"], [["عميل مستورد 1", "جدة", 500], ["عميل مستورد 2", "الدمام", None]])
    r = c.post("/api/excel/customers/import", params={"dry_run": "true"}, files={"file": ("c.xlsx", good)}).json()
    assert r["ok"] and r["valid"] == 2 and r["dry_run"]
    r = c.post("/api/excel/customers/import", params={"dry_run": "false"}, files={"file": ("c.xlsx", good)}).json()
    assert r["created"] == 2
    cust = {x["name"]: x for x in c.get("/api/customers").json()}
    assert cust["عميل مستورد 1"]["balance"] == 500.0 and cust["عميل مستورد 2"]["city"] == "الدمام"
    # إعادة الاستيراد تحدّث ولا تكرر
    r = c.post("/api/excel/customers/import", params={"dry_run": "false"}, files={"file": ("c.xlsx", good)}).json()
    assert r["created"] == 0 and r["updated"] == 2

    csv = "name,unit_price,tax_category,barcode\nقلم,3.5,S,111\nكتاب,20,Z,222\n".encode("utf-8-sig")
    r = c.post("/api/excel/products/import", params={"dry_run": "true"}, files={"file": ("p.csv", csv)}).json()
    assert not r["ok"] and "سبب إعفاء" in r["errors"][0]["messages"][0]
    csv = "name,unit_price,tax_category,exemption_code,barcode\nقلم,3.5,S,,111\nكتاب,20,Z,VATEX-SA-32,222\n".encode("utf-8-sig")
    r = c.post("/api/excel/products/import", params={"dry_run": "false"}, files={"file": ("p.csv", csv)}).json()
    assert r["created"] == 2

    exp = c.get("/api/excel/customers/export")
    names = [row[0].value for row in load_workbook(io.BytesIO(exp.content)).active.iter_rows(min_row=2)]
    assert "عميل مستورد 1" in names
    tb = c.get("/api/reports/trial-balance").json()
    assert tb["total_debit"] == tb["total_credit"]


def test_migration_adds_columns(tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from app.migrate import migrate
    eng = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE invoices (id INTEGER PRIMARY KEY, number VARCHAR(50), customer_id INTEGER)"))
        conn.execute(text("CREATE TABLE journal_lines (id INTEGER PRIMARY KEY, entry_id INTEGER, account_id INTEGER)"))
        conn.execute(text("CREATE TABLE accounts (id INTEGER PRIMARY KEY, code VARCHAR(20))"))
        conn.execute(text("CREATE TABLE journal_entries (id INTEGER PRIMARY KEY, source VARCHAR(30), source_id INTEGER)"))
        conn.execute(text("INSERT INTO invoices VALUES (1, 'X', NULL)"))
    added = migrate(eng)
    assert "invoices.due_date" in added and "journal_lines.customer_id" in added
    assert "due_date" in {c["name"] for c in inspect(eng).get_columns("invoices")}
    assert migrate(eng) == []                  # تشغيلها مرة ثانية لا يفعل شيئًا
