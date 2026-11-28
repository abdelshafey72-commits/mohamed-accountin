"""عميل واجهات برمجة منصة فاتورة (Fatoora APIs)."""
from __future__ import annotations

import base64
from dataclasses import dataclass

import httpx

from .constants import ENVIRONMENTS


class ZatcaError(Exception):
    def __init__(self, status: int, body):
        self.status, self.body = status, body
        super().__init__(f"ZATCA HTTP {status}: {body}")


@dataclass
class Credentials:
    binary_security_token: str   # كما تعيده الهيئة
    secret: str

    @property
    def certificate_b64(self) -> str:
        """الشهادة (DER بصيغة base64) بعد فك ترميز التوكن."""
        return base64.b64decode(self.binary_security_token).decode()

    @property
    def auth(self) -> tuple[str, str]:
        return (self.binary_security_token, self.secret)


class ZatcaClient:
    def __init__(self, environment: str = "sandbox", timeout: float = 60):
        self.environment = environment
        self.base_url = ENVIRONMENTS[environment]["base_url"]
        self.timeout = timeout

    def _post(self, path, json, auth=None, headers=None, ok=(200, 202)):
        h = {"Accept-Version": "V2", "Accept-Language": "ar", "Content-Type": "application/json",
             "Accept": "application/json"}
        h.update(headers or {})
        r = httpx.post(self.base_url + path, json=json, auth=auth, headers=h, timeout=self.timeout)
        try:
            body = r.json()
        except ValueError:
            body = r.text
        if r.status_code not in ok:
            raise ZatcaError(r.status_code, body)
        return r.status_code, body

    # 1) شهادة الامتثال
    def compliance_csid(self, csr_b64: str, otp: str) -> dict:
        _, body = self._post("/compliance", {"csr": csr_b64}, headers={"OTP": otp})
        return body

    # 2) فحص الامتثال لنماذج الفواتير
    def compliance_check(self, creds: Credentials, invoice_hash: str, uuid: str, xml_b64: str) -> dict:
        _, body = self._post("/compliance/invoices",
                             {"invoiceHash": invoice_hash, "uuid": uuid, "invoice": xml_b64},
                             auth=creds.auth, ok=(200, 202, 400))
        return body

    # 3) شهادة الإنتاج
    def production_csid(self, creds: Credentials, compliance_request_id: str) -> dict:
        _, body = self._post("/production/csids", {"compliance_request_id": compliance_request_id},
                             auth=creds.auth)
        return body

    # 4) اعتماد الفاتورة الضريبية (B2B)
    def clearance(self, creds: Credentials, invoice_hash: str, uuid: str, xml_b64: str) -> tuple[int, dict]:
        return self._post("/invoices/clearance/single",
                          {"invoiceHash": invoice_hash, "uuid": uuid, "invoice": xml_b64},
                          auth=creds.auth, headers={"Clearance-Status": "1"}, ok=(200, 202, 400, 303))

    # 5) الإبلاغ عن الفاتورة المبسطة (B2C)
    def reporting(self, creds: Credentials, invoice_hash: str, uuid: str, xml_b64: str) -> tuple[int, dict]:
        return self._post("/invoices/reporting/single",
                          {"invoiceHash": invoice_hash, "uuid": uuid, "invoice": xml_b64},
                          auth=creds.auth, headers={"Clearance-Status": "0"}, ok=(200, 202, 400))
