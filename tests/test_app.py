"""اختبارات التطبيق عبر الواجهة البرمجية (وضع العمل دون اتصال)."""
import datetime as dt
import io
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["RETRY_INTERVAL_SECONDS"] = "0"

import pytest
from fastapi.testclient import TestClient

from app.main import app

COMPANY = dict(name="شركة الاختبار", vat_number="399999999900003", crn="1010010000", street="الأمير سلطان",
               building_number="2322", district="المربع", city="الرياض", postal_code="23333", industry="Retail")
CUSTOMER = dict(name="عميل", vat_number="399999999800003", street="ش", building_number="1111",
                district="ح", city="جدة", postal_code="22222")


@pytest.fixture(scope="module")
def admin():
    with TestClient(app) as c:
        assert c.get("/api/auth/status").json()["needs_setup"] is True
        r = c.post("/api/auth/setup", json={"email": "Admin@Example.com", "full_name": "المدير", "password": "secret-pass-1"})
        assert r.status_code == 200 and r.json()["role"] == "admin"
        assert c.post("/api/auth/setup", json={"email": "second@example.com", "password": "secret-pass-1"}).status_code == 409
        assert c.put("/api/company", json=COMPANY).json()["validation_errors"] == []
        yield c


def _login(email, password):
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return c


def test_requires_login():
    with TestClient(app) as anon:
        assert anon.get("/api/invoices").status_code == 401
        assert anon.get("/api/reports/vat", params={"date_from": "2026-01-01", "date_to": "2026-12-31"}).status_code == 401


def test_full_offline_flow(admin):
    c = admin
    r = c.post("/api/invoices", json={"subtype": "standard", "lines": [{"name": "x", "quantity": 1, "unit_price": 10}]})
    assert r.status_code == 422
    cu = c.post("/api/customers", json=CUSTOMER).json()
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


def test_units_have_independent_chains(admin):
    c = admin
    u2 = c.post("/api/units", json={"name": "كاشير 2", "branch_name": "فرع جدة", "invoice_prefix": "JED-"}).json()
    assert c.post("/api/units", json={"name": "x", "branch_name": "y", "invoice_prefix": "JED-"}).status_code == 422
    a = c.post("/api/invoices", json={"subtype": "simplified", "egs_unit_id": u2["id"],
                                     "lines": [{"name": "ب", "quantity": 1, "unit_price": 10}]}).json()
    b = c.post("/api/invoices", json={"subtype": "simplified", "egs_unit_id": u2["id"],
                                     "lines": [{"name": "ب", "quantity": 1, "unit_price": 10}]}).json()
    assert a["number"] == "JED-000001" and a["icv"] == 1 and b["icv"] == 2 and b["pih"] == a["invoice_hash"]


def test_cashier_permissions(admin):
    units = admin.get("/api/units").json()
    r = admin.post("/api/users", json={"email": "cashier1@example.com", "full_name": "كاشير", "password": "cashier-pass", "role": "cashier",
                                      "egs_unit_id": units[-1]["id"]})
    assert r.status_code == 200
    assert admin.post("/api/users", json={"email": "not-an-email", "password": "cashier-pass", "role": "cashier"}).status_code == 422
    cash = _login("cashier1@example.com", "cashier-pass")
    assert cash.get("/api/reports/trial-balance").status_code == 403
    assert cash.get("/api/users").status_code == 403
    assert cash.post("/api/customers", json={"name": "x"}).status_code == 403
    assert cash.post("/api/invoices", json={"subtype": "standard", "lines": [{"name": "x", "quantity": 1, "unit_price": 1}]}).status_code == 403
    inv = cash.post("/api/invoices", json={"subtype": "simplified", "amount_tendered": 50,
                                          "lines": [{"name": "شاي", "quantity": 2, "unit_price": 5}]}).json()
    assert inv["number"].startswith("JED-") and inv["created_by"] == "كاشير"
    mine = cash.get("/api/invoices").json()
    assert [i["id"] for i in mine] == [inv["id"]]           # يرى فواتيره فقط
    other = admin.get("/api/invoices").json()[-1]["id"]
    assert cash.get(f"/api/invoices/{other}").status_code == 403
    assert len(admin.get("/api/audit").json()) > 0


def test_login_lockout():
    with TestClient(app) as c:
        for _ in range(5):
            assert c.post("/api/auth/login", json={"email": "admin@example.com", "password": "wrong"}).status_code == 401
        assert c.post("/api/auth/login", json={"email": "ADMIN@example.com", "password": "secret-pass-1"}).status_code == 429
    from app.auth import clear_failures
    clear_failures("admin@example.com")


def test_pdf_a3_with_embedded_xml(admin):
    import pikepdf
    inv_id = admin.get("/api/invoices").json()[0]["id"]
    r = admin.get(f"/api/invoices/{inv_id}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    pdf = pikepdf.open(io.BytesIO(r.content))
    files = pdf.attachments
    assert len(files) == 1
    name = list(files.keys())[0]
    assert name.endswith(".xml") and b"<Invoice" in files[name].get_file().read_bytes()
    with pdf.open_metadata() as meta:
        assert meta.get("pdfaid:part") == "3"
    assert "/OutputIntents" in pdf.Root


def test_retry_backoff_and_alerts(admin):
    from app.db import SessionLocal
    from app.models import Invoice
    from app.services.einvoicing import alerts, retry_due
    with SessionLocal() as db:
        inv = db.query(Invoice).filter(Invoice.subtype == "simplified").first()
        now = dt.datetime.now()
        inv.submit_attempts, inv.last_attempt_at = 3, now - dt.timedelta(seconds=1000)
        assert not retry_due(inv, now, 300)       # الانتظار 1200 ثانية بعد المحاولة الثالثة
        inv.last_attempt_at = now - dt.timedelta(seconds=1300)
        assert retry_due(inv, now, 300)
        inv.status = "signed"
        inv.issue_date = (now - dt.timedelta(hours=22)).date()
        inv.issue_time = (now - dt.timedelta(hours=22)).strftime("%H:%M:%S")
        db.commit()
        a = [x for x in alerts(db) if x["invoice_id"] == inv.id][0]
        assert a["level"] == "warn"
        inv.issue_date = (now - dt.timedelta(hours=30)).date()
        inv.issue_time = (now - dt.timedelta(hours=30)).strftime("%H:%M:%S")
        db.commit()
        a = [x for x in alerts(db) if x["invoice_id"] == inv.id][0]
        assert a["level"] == "bad"
