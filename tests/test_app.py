"""اختبارات المحاسبة عبر الواجهة البرمجية (وضع العمل دون اتصال)."""
import os, tempfile
os.environ["DATA_DIR"] = tempfile.mkdtemp()
from fastapi.testclient import TestClient
from app.main import app

COMPANY = dict(name="شركة الاختبار", vat_number="399999999900003", crn="1010010000", street="الأمير سلطان",
               building_number="2322", district="المربع", city="الرياض", postal_code="23333", branch_name="الرئيسي",
               industry="Retail", invoice_prefix="T-")


def test_full_offline_flow():
    with TestClient(app) as c:
        assert c.put("/api/company", json=COMPANY).json()["validation_errors"] == []
        # فاتورة ضريبية بدون عميل -> خطأ تحقق
        r = c.post("/api/invoices", json={"subtype": "standard", "lines": [{"name": "x", "quantity": 1, "unit_price": 10}]})
        assert r.status_code == 422
        cu = c.post("/api/customers", json=dict(name="عميل", vat_number="399999999800003", street="ش", building_number="1111",
                                                 district="ح", city="جدة", postal_code="22222")).json()
        inv1 = c.post("/api/invoices", json={"subtype": "standard", "customer_id": cu["id"], "paid": False,
                                            "lines": [{"name": "خدمة", "quantity": 2, "unit_price": 500}]}).json()
        assert inv1["status"] == "local" and inv1["total"] == 1150.0 and inv1["icv"] == 1
        inv2 = c.post("/api/invoices", json={"subtype": "simplified", "lines": [{"name": "قهوة", "quantity": 1, "unit_price": 100}]}).json()
        assert inv2["icv"] == 2 and inv2["pih"] == inv1["invoice_hash"]
        cn = c.post("/api/invoices", json={"subtype": "simplified", "doc_type": "credit", "billing_reference": inv2["number"],
                                          "reason": "مرتجع", "lines": [{"name": "قهوة", "quantity": 1, "unit_price": 100}]}).json()
        assert cn["doc_type"] == "credit"
        accs = {a["code"]: a["id"] for a in c.get("/api/accounts").json()}
        c.post("/api/purchases", json=dict(date="2026-01-01", supplier_name="مورد", account_id=accs["5202"], net=200, vat=30))
        tb = c.get("/api/reports/trial-balance").json()
        assert tb["total_debit"] == tb["total_credit"]
        assert c.get("/api/reports/balance-sheet").json()["balanced"]
        vat = c.get("/api/reports/vat", params={"date_from": "2000-01-01", "date_to": "2100-01-01"}).json()
        assert vat["output_vat"] == 150.0 and vat["input_vat"] == 30.0 and vat["net_vat_due"] == 120.0
        assert c.get(f"/api/invoices/{inv1['id']}/qr.png").headers["content-type"] == "image/png"
