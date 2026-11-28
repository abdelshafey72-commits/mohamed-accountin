"""تصدير الفاتورة بصيغة PDF/A-3b مع تضمين ملف XML (حسب توصية الهيئة لمشاركة الفواتير)."""
import base64
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..models import Company, Invoice
from ..zatca.qr import qr_png

ROOT = Path(__file__).resolve().parent.parent.parent
_env = Environment(loader=FileSystemLoader(ROOT / "app" / "templates"), autoescape=select_autoescape(["html"]))

TITLES = {
    ("standard", "invoice"): ("فاتورة ضريبية", "Tax Invoice"),
    ("simplified", "invoice"): ("فاتورة ضريبية مبسطة", "Simplified Tax Invoice"),
    ("standard", "credit"): ("إشعار دائن", "Credit Note"),
    ("simplified", "credit"): ("إشعار دائن (مبسط)", "Simplified Credit Note"),
    ("standard", "debit"): ("إشعار مدين", "Debit Note"),
    ("simplified", "debit"): ("إشعار مدين (مبسط)", "Simplified Debit Note"),
}


def render_html(inv: Invoice, company: Company) -> str:
    title_ar, title_en = TITLES[(inv.subtype, inv.doc_type)]
    qr_uri = "data:image/png;base64," + base64.b64encode(qr_png(inv.qr)).decode()
    return _env.get_template("invoice_pdf.html").render(
        inv=inv, c=company, cu=inv.customer, title_ar=title_ar, title_en=title_en, qr_data_uri=qr_uri,
        fonts=(ROOT / "static" / "fonts").as_uri(),
        money=lambda v: f"{float(v):,.2f}", qty=lambda v: f"{float(v):g}")


def invoice_pdf(inv: Invoice, company: Company) -> bytes:
    from weasyprint import HTML, Attachment

    xml = (inv.cleared_xml or inv.xml).encode()
    attachment = Attachment(string=xml, name=f"{inv.number}.xml",
                            description="ZATCA e-invoice XML (UBL 2.1)", relationship="Source")
    return HTML(string=render_html(inv, company), base_url=str(ROOT)).write_pdf(
        pdf_variant="pdf/a-3b", attachments=[attachment],
        pdf_identifier=inv.uuid.replace("-", "").encode()[:32])
