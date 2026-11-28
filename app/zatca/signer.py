"""التجزئة والتوقيع الرقمي (XAdES) ورمز QR للفواتير.

ملاحظات تصميمية:
- الفاتورة تُسلسل بدون مسافات بيضاء بين العناصر، فتكون نتيجة حذف العناصر المستثناة
  (UBLExtensions و cac:Signature و QR) واحدة سواء احتُفظ بالمسافات أم لا، وبالتالي
  تطابق التجزئة ما تحسبه الهيئة.
- التجزئة: SHA-256 على الصيغة القياسية (C14N) للفاتورة بعد الحذف، ثم base64.
- التوقيع: ECDSA (secp256k1) مع SHA-256 على بايتات التجزئة.
"""
from __future__ import annotations

import base64
import copy
import datetime as dt
import hashlib
from dataclasses import dataclass

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from lxml import etree

from .constants import NS
from .csr import load_private_key
from .invoice import InvoiceData, build_invoice_xml, fmt, _q, _el
from .qr import build_tlv


@dataclass
class SignedInvoice:
    xml: bytes
    invoice_hash: str
    qr: str
    signature: str

    @property
    def xml_b64(self) -> str:
        return base64.b64encode(self.xml).decode()


def _strip_for_hash(root: etree._Element) -> etree._Element:
    r = copy.deepcopy(root)
    for path in ("ext:UBLExtensions", "cac:Signature"):
        for e in r.findall(path, NS):
            r.remove(e)
    for adr in r.findall("cac:AdditionalDocumentReference", NS):
        id_el = adr.find("cbc:ID", NS)
        if id_el is not None and id_el.text == "QR":
            r.remove(adr)
    return r


def compute_invoice_hash(root: etree._Element) -> str:
    stripped = _strip_for_hash(root)
    canonical = etree.tostring(stripped, method="c14n", exclusive=False, with_comments=False)
    return base64.b64encode(hashlib.sha256(canonical).digest()).decode()


def compute_hash_from_xml(xml_bytes: bytes) -> str:
    parser = etree.XMLParser(remove_blank_text=False)
    return compute_invoice_hash(etree.fromstring(xml_bytes, parser))


def load_certificate(cert_b64: str) -> x509.Certificate:
    return x509.load_der_x509_certificate(base64.b64decode(cert_b64))


def _issuer_name(cert: x509.Certificate) -> str:
    return ", ".join(rdn.rfc4514_string() for rdn in reversed(cert.issuer.rdns))


def _sign(hash_b64: str, key: ec.EllipticCurvePrivateKey) -> str:
    sig = key.sign(base64.b64decode(hash_b64), ec.ECDSA(hashes.SHA256()))
    return base64.b64encode(sig).decode()


def _build_extensions(signature_b64, invoice_hash, cert_b64, cert, signing_time):
    """يبني عنصر UBLExtensions الذي يحمل التوقيع."""
    ext_root = etree.Element(_q("ext", "UBLExtensions"))
    ue = _el(ext_root, "ext:UBLExtension")
    _el(ue, "ext:ExtensionURI", "urn:oasis:names:specification:ubl:dsig:enveloped:xades")
    ec_ = _el(ue, "ext:ExtensionContent")
    uds = etree.SubElement(ec_, _q("sig", "UBLDocumentSignatures"),
                           nsmap={"sig": NS["sig"], "sac": NS["sac"], "sbc": NS["sbc"]})
    si = _el(uds, "sac:SignatureInformation")
    _el(si, "cbc:ID", "urn:oasis:names:specification:ubl:signature:1")
    _el(si, "sbc:ReferencedSignatureID", "urn:oasis:names:specification:ubl:signature:Invoice")
    sig = etree.SubElement(si, _q("ds", "Signature"), {"Id": "signature"}, nsmap={"ds": NS["ds"]})
    sinfo = _el(sig, "ds:SignedInfo")
    _el(sinfo, "ds:CanonicalizationMethod", Algorithm="http://www.w3.org/2006/12/xml-c14n11")
    _el(sinfo, "ds:SignatureMethod", Algorithm="http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256")
    ref = _el(sinfo, "ds:Reference", Id="invoiceSignedData", URI="")
    trs = _el(ref, "ds:Transforms")
    for xp in ("not(//ancestor-or-self::ext:UBLExtensions)",
               "not(//ancestor-or-self::cac:Signature)",
               "not(//ancestor-or-self::cac:AdditionalDocumentReference[cbc:ID='QR'])"):
        t = _el(trs, "ds:Transform", Algorithm="http://www.w3.org/TR/1999/REC-xpath-19991116")
        _el(t, "ds:XPath", xp)
    _el(trs, "ds:Transform", Algorithm="http://www.w3.org/2006/12/xml-c14n11")
    _el(ref, "ds:DigestMethod", Algorithm="http://www.w3.org/2001/04/xmlenc#sha256")
    _el(ref, "ds:DigestValue", invoice_hash)
    ref2 = _el(sinfo, "ds:Reference", Type="http://www.w3.org/2000/09/xmldsig#SignatureProperties",
               URI="#xadesSignedProperties")
    _el(ref2, "ds:DigestMethod", Algorithm="http://www.w3.org/2001/04/xmlenc#sha256")
    props_digest = _el(ref2, "ds:DigestValue", "")
    _el(sig, "ds:SignatureValue", signature_b64)
    ki = _el(sig, "ds:KeyInfo")
    xd = _el(ki, "ds:X509Data")
    _el(xd, "ds:X509Certificate", cert_b64)
    obj = _el(sig, "ds:Object")
    qp = etree.SubElement(obj, _q("xades", "QualifyingProperties"), {"Target": "signature"},
                          nsmap={"xades": NS["xades"]})
    sp = _el(qp, "xades:SignedProperties", Id="xadesSignedProperties")
    ssp = _el(sp, "xades:SignedSignatureProperties")
    _el(ssp, "xades:SigningTime", signing_time)
    sc = _el(ssp, "xades:SigningCertificate")
    c = _el(sc, "xades:Cert")
    cd = _el(c, "xades:CertDigest")
    _el(cd, "ds:DigestMethod", Algorithm="http://www.w3.org/2001/04/xmlenc#sha256")
    cert_hash = base64.b64encode(hashlib.sha256(cert_b64.encode()).hexdigest().encode()).decode()
    _el(cd, "ds:DigestValue", cert_hash)
    iss = _el(c, "xades:IssuerSerial")
    _el(iss, "ds:X509IssuerName", _issuer_name(cert))
    _el(iss, "ds:X509SerialNumber", str(cert.serial_number))
    return ext_root, sp, props_digest


def sign_invoice(inv: InvoiceData, private_key_pem: str, cert_b64: str,
                 signing_time: str | None = None) -> SignedInvoice:
    """يوقّع الفاتورة ويضيف رمز QR ويعيد XML النهائي."""
    key = load_private_key(private_key_pem)
    cert = load_certificate(cert_b64)
    signing_time = signing_time or dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

    tree = build_invoice_xml(inv)
    root = tree.getroot()

    invoice_hash = compute_invoice_hash(root)
    signature_b64 = _sign(invoice_hash, key)

    ext, signed_props, props_digest_el = _build_extensions(signature_b64, invoice_hash, cert_b64, cert, signing_time)
    root.insert(0, ext)

    # تجزئة SignedProperties: SHA-256 (hex) ثم base64 على الصيغة القياسية الحصرية
    sp_c14n = etree.tostring(signed_props, method="c14n", exclusive=True)
    props_digest_el.text = base64.b64encode(hashlib.sha256(sp_c14n).hexdigest().encode()).decode()

    # رمز QR
    totals = inv.totals
    public_key_der = cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    qr = build_tlv([
        inv.supplier.name,
        inv.supplier.vat_number,
        f"{inv.issue_date}T{inv.issue_time}",
        fmt(totals["tax_inclusive"]),
        fmt(totals["tax"]),
        invoice_hash,
        signature_b64,
        public_key_der,
        cert.signature,
    ])

    # إدراج QR و cac:Signature بعد PIH
    pih_ref = [a for a in root.findall("cac:AdditionalDocumentReference", NS)
               if a.find("cbc:ID", NS).text == "PIH"][0]
    idx = list(root).index(pih_ref)
    qr_ref = etree.Element(_q("cac", "AdditionalDocumentReference"))
    _el(qr_ref, "cbc:ID", "QR")
    att = _el(qr_ref, "cac:Attachment")
    _el(att, "cbc:EmbeddedDocumentBinaryObject", qr, mimeCode="text/plain")
    root.insert(idx + 1, qr_ref)
    sig_el = etree.Element(_q("cac", "Signature"))
    _el(sig_el, "cbc:ID", "urn:oasis:names:specification:ubl:signature:Invoice")
    _el(sig_el, "cbc:SignatureMethod", "urn:oasis:names:specification:ubl:dsig:enveloped:xades")
    root.insert(idx + 2, sig_el)

    xml = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
    return SignedInvoice(xml=xml, invoice_hash=invoice_hash, qr=qr, signature=signature_b64)


def verify_signature(xml_bytes: bytes) -> bool:
    """يتحقق محليًا من التجزئة والتوقيع (للاختبار)."""
    root = etree.fromstring(xml_bytes)
    h = compute_invoice_hash(root)
    digest = root.find(".//ds:Reference[@Id='invoiceSignedData']/ds:DigestValue", NS).text
    if h != digest:
        return False
    sig = base64.b64decode(root.find(".//ds:SignatureValue", NS).text)
    cert = load_certificate(root.find(".//ds:X509Certificate", NS).text)
    try:
        cert.public_key().verify(sig, base64.b64decode(h), ec.ECDSA(hashes.SHA256()))
        return True
    except Exception:
        return False
