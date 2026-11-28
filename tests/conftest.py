"""إعداد مشترك للاختبارات: قاعدة بيانات مؤقتة وحساب مدير ومنشأة جاهزة."""
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["RETRY_INTERVAL_SECONDS"] = "0"

import pytest
from fastapi.testclient import TestClient

from app.main import app

COMPANY = dict(name="شركة الاختبار", vat_number="399999999900003", crn="1010010000", street="الأمير سلطان",
               building_number="2322", district="المربع", city="الرياض", postal_code="23333", industry="Retail")


@pytest.fixture(scope="session")
def admin():
    with TestClient(app) as c:
        assert c.get("/api/auth/status").json()["needs_setup"] is True
        r = c.post("/api/auth/setup", json={"email": "Admin@Example.com", "full_name": "المدير", "password": "secret-pass-1"})
        assert r.status_code == 200 and r.json()["role"] == "admin"
        assert c.post("/api/auth/setup", json={"email": "second@example.com", "password": "secret-pass-1"}).status_code == 409
        assert c.put("/api/company", json=COMPANY).json()["validation_errors"] == []
        yield c
