"""توليد المفاتيح وطلب توقيع الشهادة (CSR) حسب متطلبات هيئة الزكاة والضريبة والجمارك."""
import base64
import datetime as dt
from dataclasses import dataclass

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, ObjectIdentifier

from .constants import ENVIRONMENTS

OID_CERT_TEMPLATE = ObjectIdentifier("1.3.6.1.4.1.311.20.2")
OID_REGISTERED_ADDRESS = ObjectIdentifier("2.5.4.26")


@dataclass
class EGSInfo:
    """بيانات وحدة إصدار الفواتير (EGS Unit)."""
    common_name: str          # اسم الجهاز/الوحدة
    serial_number: str        # بالصيغة 1-اسم الحل|2-الإصدار|3-رقم تسلسلي
    organization_name: str    # اسم المنشأة
    organization_unit: str    # اسم الفرع (أو رقم ضريبي من 10 أرقام للمجموعات الضريبية)
    vat_number: str           # الرقم الضريبي 15 رقمًا
    invoice_type: str = "1100"  # 1000 ضريبية فقط، 0100 مبسطة فقط، 1100 الاثنين
    location: str = "Riyadh"  # العنوان
    industry: str = "Retail"  # النشاط
    country: str = "SA"


def generate_private_key() -> str:
    key = ec.generate_private_key(ec.SECP256K1())
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def load_private_key(pem: str) -> ec.EllipticCurvePrivateKey:
    return serialization.load_pem_private_key(pem.encode(), password=None)


def _printable_string(value: str) -> bytes:
    raw = value.encode("ascii")
    if len(raw) > 127:
        raise ValueError("template name too long")
    return bytes([0x13, len(raw)]) + raw


def generate_csr(info: EGSInfo, private_key_pem: str, environment: str = "sandbox") -> str:
    """يعيد CSR بصيغة PEM."""
    key = load_private_key(private_key_pem)
    template = ENVIRONMENTS[environment]["cert_template"]
    subject = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, info.country),
        x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, info.organization_unit),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, info.organization_name),
        x509.NameAttribute(NameOID.COMMON_NAME, info.common_name),
    ])
    san = x509.SubjectAlternativeName([
        x509.DirectoryName(x509.Name([
            x509.NameAttribute(NameOID.SURNAME, info.serial_number),
            x509.NameAttribute(NameOID.USER_ID, info.vat_number),
            x509.NameAttribute(NameOID.TITLE, info.invoice_type),
            x509.NameAttribute(OID_REGISTERED_ADDRESS, info.location),
            x509.NameAttribute(NameOID.BUSINESS_CATEGORY, info.industry),
        ]))
    ])
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(subject)
        .add_extension(x509.UnrecognizedExtension(OID_CERT_TEMPLATE, _printable_string(template)), critical=False)
        .add_extension(san, critical=False)
        .sign(key, hashes.SHA256())
    )
    return csr.public_bytes(serialization.Encoding.PEM).decode()


def csr_to_api_format(csr_pem: str) -> str:
    """الهيئة تطلب نص PEM كاملًا مرمّزًا بـ base64."""
    return base64.b64encode(csr_pem.encode()).decode()


def generate_self_signed_cert(info: EGSInfo, private_key_pem: str) -> str:
    """شهادة تجريبية محلية (للعمل دون اتصال فقط - لا تقبلها الهيئة).

    تعيد الشهادة بصيغة base64 (DER) كما تعيدها الهيئة بعد فك binarySecurityToken.
    """
    key = load_private_key(private_key_pem)
    name = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, info.country),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, info.organization_name),
        x509.NameAttribute(NameOID.COMMON_NAME, info.common_name),
    ])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=365))
        .sign(key, hashes.SHA256())
    )
    return base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode()
