"""ثوابت منصة فاتورة (ZATCA) - المرحلة الثانية."""

ENVIRONMENTS = {
    # بيئة المطورين: للتجربة الحرة، رمز OTP ثابت 123345
    "sandbox": {
        "base_url": "https://gw-fatoora.zatca.gov.sa/e-invoicing/developer-portal",
        "cert_template": "TSTZATCA-Code-Signing",
        "label": "بيئة المطورين (Sandbox)",
    },
    # بيئة المحاكاة: بيانات حقيقية للمنشأة، بدون أثر قانوني
    "simulation": {
        "base_url": "https://gw-fatoora.zatca.gov.sa/e-invoicing/simulation",
        "cert_template": "PREZATCA-Code-Signing",
        "label": "بيئة المحاكاة (Simulation)",
    },
    # بيئة الإنتاج: فواتير حقيقية ملزمة
    "production": {
        "base_url": "https://gw-fatoora.zatca.gov.sa/e-invoicing/core",
        "cert_template": "ZATCA-Code-Signing",
        "label": "بيئة الإنتاج (Production)",
    },
}

SANDBOX_OTP = "123345"

NS = {
    "inv": "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    "ext": "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2",
    "sig": "urn:oasis:names:specification:ubl:schema:xsd:CommonSignatureComponents-2",
    "sac": "urn:oasis:names:specification:ubl:schema:xsd:SignatureAggregateComponents-2",
    "sbc": "urn:oasis:names:specification:ubl:schema:xsd:SignatureBasicComponents-2",
    "ds": "http://www.w3.org/2000/09/xmldsig#",
    "xades": "http://uri.etsi.org/01903/v1.3.2#",
}

# أنواع المستندات (UNTDID 1001)
DOC_TYPE_CODES = {"invoice": "388", "debit": "383", "credit": "381"}

# نوع الفاتورة: ضريبية (B2B) أو مبسطة (B2C)
INVOICE_SUBTYPES = {"standard": "0100000", "simplified": "0200000"}

# تجزئة الفاتورة الأولى (PIH) = base64(sha256("0") بصيغة hex)
FIRST_PIH = "NWZlY2ViNjZmZmM4NmYzOGQ5NTI3ODZjNmQ2OTZjNzljMmRiYzIzOWRkNGU5MWI0NjcyOWQ3M2EyN2ZiNTdlOQ=="

# فئات ضريبة القيمة المضافة
TAX_CATEGORIES = {
    "S": "خاضع للنسبة الأساسية",
    "Z": "خاضع لنسبة صفر",
    "E": "معفى",
    "O": "خارج نطاق الضريبة",
}

# رموز أسباب الإعفاء / النسبة الصفرية (أبرزها)
EXEMPTION_REASONS = {
    "VATEX-SA-29": "الخدمات المالية",
    "VATEX-SA-29-7": "عقود التأمين على الحياة",
    "VATEX-SA-30": "التوريدات العقارية المعفاة",
    "VATEX-SA-32": "صادرات السلع من المملكة",
    "VATEX-SA-33": "صادرات الخدمات من المملكة",
    "VATEX-SA-34-1": "النقل الدولي للسلع",
    "VATEX-SA-34-2": "النقل الدولي للركاب",
    "VATEX-SA-35": "الأدوية والمعدات الطبية",
    "VATEX-SA-36": "المعادن المؤهلة",
    "VATEX-SA-EDU": "الخدمات التعليمية الخاصة للمواطنين",
    "VATEX-SA-HEA": "الخدمات الصحية الخاصة للمواطنين",
    "VATEX-SA-OOS": "خارج نطاق الضريبة",
}

# طرق الدفع (UNTDID 4461)
PAYMENT_MEANS = {"10": "نقدًا", "30": "تحويل بنكي", "42": "دفع إلى حساب بنكي", "48": "بطاقة بنكية", "1": "غير محدد"}
