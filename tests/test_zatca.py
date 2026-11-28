"""اختبارات وحدة التكامل مع الهيئة (لا تحتاج اتصالًا)."""
import base64
from decimal import Decimal

from cryptography import x509
from lxml import etree

from app.zatca.constants import FIRST_PIH, NS
from app.zatca.csr import EGSInfo, generate_csr, generate_private_key, generate_self_signed_cert
from app.zatca.invoice import InvoiceData, Line, Party
from app.zatca.qr import build_tlv, parse_tlv
from app.zatca.signer import compute_hash_from_xml, sign_invoice, verify_signature

INFO = EGSInfo("EGS1", "1-A|2-B|3-C", "شركة", "فرع", "399999999900003")
SUPPLIER = Party("شركة", "399999999900003", "شارع", "1234", "حي", "الرياض", "12345", id_scheme="CRN", id_value="1010")


def _inv(**kw):
    d = dict(number="1", uuid="3cf5ee18-ee25-44ea-a444-2c37ba7f28be", issue_date="2025-01-01", issue_time="10:00:00",
             subtype="simplified", doc_type="invoice", icv=1, pih=FIRST_PIH, supplier=SUPPLIER, customer=None,
             lines=[Line("أ", Decimal("3"), Decimal("33.33")), Line("ب", Decimal("1"), Decimal("10"), "Z", Decimal("0"), "VATEX-SA-32")])
    d.update(kw)
    return InvoiceData(**d)


def test_first_pih():
    import hashlib
    assert FIRST_PIH == base64.b64encode(hashlib.sha256(b"0").hexdigest().encode()).decode()


def test_totals_and_rounding():
    t = _inv().totals
    assert t["line_extension"] == Decimal("109.99")
    assert t["tax"] == Decimal("15.00")  # 99.99 * 15% = 14.9985 -> 15.00
    assert t["tax_inclusive"] == Decimal("124.99")


def test_csr_contains_zatca_fields():
    key = generate_private_key()
    csr = x509.load_pem_x509_csr(generate_csr(INFO, key).encode())
    assert csr.is_signature_valid
    san = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    names = san.get_values_for_type(x509.DirectoryName)[0]
    assert any(a.value == "399999999900003" for a in names)


def test_sign_and_verify_roundtrip():
    key = generate_private_key()
    cert = generate_self_signed_cert(INFO, key)
    s = sign_invoice(_inv(), key, cert)
    assert verify_signature(s.xml)
    assert compute_hash_from_xml(s.xml) == s.invoice_hash
    tags = parse_tlv(s.qr)
    assert tags[2] == b"399999999900003" and tags[4] == b"124.99" and tags[6].decode() == s.invoice_hash
    assert len(tags) == 9


def test_tampering_breaks_signature():
    key = generate_private_key()
    s = sign_invoice(_inv(), key, generate_self_signed_cert(INFO, key))
    tampered = s.xml.replace(b">124.99<", b">99.99<")
    assert not verify_signature(tampered)


def test_credit_note_has_billing_reference():
    key = generate_private_key()
    s = sign_invoice(_inv(doc_type="credit", billing_reference="INV-9", reason="مرتجع"), key, generate_self_signed_cert(INFO, key))
    root = etree.fromstring(s.xml)
    assert root.find("cbc:InvoiceTypeCode", NS).text == "381"
    assert root.find("cac:BillingReference/cac:InvoiceDocumentReference/cbc:ID", NS).text == "INV-9"
    assert root.find("cac:PaymentMeans/cbc:InstructionNote", NS).text == "مرتجع"


def test_tlv_roundtrip():
    assert parse_tlv(build_tlv(["سلام", "1"])) == {1: "سلام".encode(), 2: b"1"}
