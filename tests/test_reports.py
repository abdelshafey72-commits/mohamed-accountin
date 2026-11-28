"""اختبارات ميزان المراجعة بالأرصدة والمجاميع، وكشف حساب الأستاذ العام، وتقرير المبيعات، وفلاتر الفواتير."""
import datetime as dt
import io

from openpyxl import load_workbook


def test_trial_balance_three_columns_and_ledger(admin):
    c = admin
    accs = {a["code"]: a["id"] for a in c.get("/api/accounts").json()}
    # قيد قديم (قبل الفترة) وقيد داخل الفترة على حساب الإيجار
    c.post("/api/journal", json={"date": "2025-01-15", "description": "إيجار 2025",
                                 "lines": [{"account_id": accs["5202"], "debit": 1000}, {"account_id": accs["1101"], "credit": 1000}]})
    c.post("/api/journal", json={"date": "2025-03-10", "description": "إيجار مارس",
                                 "lines": [{"account_id": accs["5202"], "debit": 400}, {"account_id": accs["1101"], "credit": 400}]})
    tb = c.get("/api/reports/trial-balance", params={"date_from": "2025-02-01", "date_to": "2025-12-31"}).json()
    for k in ("opening", "", "balance"):
        pre = f"total_{k}_" if k else "total_"
        assert round(tb[pre + "debit"], 2) == round(tb[pre + "credit"], 2), k
    rent = [r for r in tb["rows"] if r["code"] == "5202"][0]
    assert rent["opening_debit"] == 1000 and rent["debit"] == 400 and rent["balance_debit"] == 1400

    led = c.get("/api/reports/ledger", params={"account_id": accs["5202"], "date_from": "2025-02-01", "date_to": "2025-12-31"}).json()
    assert led["opening_balance"] == 1000 and len(led["rows"]) == 1 and led["closing_balance"] == 1400
    assert led["rows"][0]["description"] == "إيجار مارس"


def test_sales_report_and_invoice_filters(admin):
    c = admin
    cu = c.post("/api/customers", json={"name": "عميل التقارير", "vat_number": "399999999600003", "street": "ش",
                                        "building_number": "1000", "district": "ح", "city": "الرياض", "postal_code": "11111"}).json()
    p = c.post("/api/products", json={"name": "منتج التقرير", "unit_price": 100}).json()
    inv = c.post("/api/invoices", json={"subtype": "standard", "customer_id": cu["id"], "paid": False,
                                       "lines": [{"product_id": p["id"], "quantity": 3, "unit_price": 100}]}).json()
    c.post("/api/invoices", json={"subtype": "standard", "doc_type": "credit", "customer_id": cu["id"], "paid": False,
                                 "billing_reference": inv["number"], "reason": "مرتجع",
                                 "lines": [{"product_id": p["id"], "quantity": 1, "unit_price": 100}]})
    today = dt.date.today().isoformat()
    rep = c.get("/api/reports/sales", params={"group": "product", "date_from": today, "date_to": today}).json()
    row = [r for r in rep["rows"] if r["label"] == "منتج التقرير"][0]
    assert row["quantity"] == 2 and row["net"] == 200 and row["total"] == 230 and row["count"] == 2
    rep = c.get("/api/reports/sales", params={"group": "customer"}).json()
    assert [r for r in rep["rows"] if r["label"] == "عميل التقارير"][0]["total"] == 230
    assert c.get("/api/reports/sales", params={"group": "month"}).json()["rows"]

    lst = c.get("/api/invoices", params={"customer_id": cu["id"], "doc_type": "invoice"}).json()
    assert [i["id"] for i in lst] == [inv["id"]]
    assert c.get("/api/invoices", params={"customer_id": cu["id"], "payment_state": "partial"}).json()[0]["outstanding"] == 230
    assert c.get("/api/invoices", params={"customer_id": cu["id"], "date_from": "2000-01-01", "date_to": "2000-12-31"}).json() == []
    x = c.get("/api/invoices/export", params={"customer_id": cu["id"]})
    ws = load_workbook(io.BytesIO(x.content)).active
    assert ws.max_row == 3 and ws["A1"].value == "الرقم"
