"""بناء الفاتورة الإلكترونية بصيغة UBL 2.1 حسب مواصفات هيئة الزكاة والضريبة والجمارك."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from lxml import etree

from .constants import NS, DOC_TYPE_CODES, INVOICE_SUBTYPES

TWO = Decimal("0.01")


def money(v) -> Decimal:
    return Decimal(str(v)).quantize(TWO, rounding=ROUND_HALF_UP)


def fmt(v) -> str:
    return f"{money(v):.2f}"


@dataclass
class Party:
    name: str
    vat_number: str = ""
    street: str = ""
    building_number: str = ""
    district: str = ""
    city: str = ""
    postal_code: str = ""
    country: str = "SA"
    additional_number: str = ""          # الرقم الإضافي للعنوان
    id_scheme: str = ""                  # CRN, MOM, MLS, SAG, NAT, IQA, PAS, TIN, 700, OTH
    id_value: str = ""


@dataclass
class Line:
    name: str
    quantity: Decimal
    unit_price: Decimal                   # السعر قبل الضريبة
    tax_category: str = "S"
    tax_percent: Decimal = Decimal("15")
    exemption_code: str = ""
    exemption_reason: str = ""
    unit_code: str = "PCE"
    discount: Decimal = Decimal("0")      # خصم على مستوى السطر (مبلغ)

    @property
    def net(self) -> Decimal:
        return money(Decimal(str(self.quantity)) * Decimal(str(self.unit_price)) - Decimal(str(self.discount)))

    @property
    def vat(self) -> Decimal:
        return money(self.net * Decimal(str(self.tax_percent)) / 100)


@dataclass
class InvoiceData:
    number: str
    uuid: str
    issue_date: str                       # YYYY-MM-DD
    issue_time: str                       # HH:MM:SS
    subtype: str                          # standard | simplified
    doc_type: str                         # invoice | credit | debit
    icv: int                              # عداد الفواتير
    pih: str                              # تجزئة الفاتورة السابقة
    supplier: Party
    customer: Optional[Party]
    lines: list[Line]
    currency: str = "SAR"
    delivery_date: str = ""
    payment_means_code: str = "10"
    billing_reference: str = ""           # رقم الفاتورة الأصلية (للإشعارات)
    reason: str = ""                      # سبب الإشعار الدائن/المدين
    note: str = ""

    @property
    def tax_groups(self):
        groups: dict[tuple, dict] = {}
        for ln in self.lines:
            key = (ln.tax_category, money(ln.tax_percent), ln.exemption_code, ln.exemption_reason)
            g = groups.setdefault(key, {"taxable": Decimal("0")})
            g["taxable"] += ln.net
        result = []
        for (cat, pct, code, reason), g in groups.items():
            result.append({
                "category": cat, "percent": pct, "exemption_code": code, "exemption_reason": reason,
                "taxable": money(g["taxable"]), "tax": money(g["taxable"] * pct / 100),
            })
        return result

    @property
    def totals(self) -> dict:
        line_ext = money(sum((ln.net for ln in self.lines), Decimal("0")))
        tax = money(sum((g["tax"] for g in self.tax_groups), Decimal("0")))
        return {
            "line_extension": line_ext,
            "tax_exclusive": line_ext,
            "tax": tax,
            "tax_inclusive": money(line_ext + tax),
            "payable": money(line_ext + tax),
        }


def _q(prefix: str, tag: str) -> str:
    return f"{{{NS[prefix]}}}{tag}"


def _el(parent, qname: str, text=None, **attrib):
    prefix, tag = qname.split(":")
    e = etree.SubElement(parent, _q(prefix, tag), {k.replace("__", ":"): v for k, v in attrib.items()})
    if text is not None:
        e.text = str(text)
    return e


def _party(parent, party: Party, with_ids=True):
    p = _el(parent, "cac:Party")
    if with_ids and party.id_scheme and party.id_value:
        pid = _el(p, "cac:PartyIdentification")
        _el(pid, "cbc:ID", party.id_value, schemeID=party.id_scheme)
    addr = _el(p, "cac:PostalAddress")
    if party.street:
        _el(addr, "cbc:StreetName", party.street)
    if party.building_number:
        _el(addr, "cbc:BuildingNumber", party.building_number)
    if party.additional_number:
        _el(addr, "cbc:PlotIdentification", party.additional_number)
    if party.district:
        _el(addr, "cbc:CitySubdivisionName", party.district)
    if party.city:
        _el(addr, "cbc:CityName", party.city)
    if party.postal_code:
        _el(addr, "cbc:PostalZone", party.postal_code)
    country = _el(addr, "cac:Country")
    _el(country, "cbc:IdentificationCode", party.country or "SA")
    if party.vat_number:
        pts = _el(p, "cac:PartyTaxScheme")
        _el(pts, "cbc:CompanyID", party.vat_number)
        ts = _el(pts, "cac:TaxScheme")
        _el(ts, "cbc:ID", "VAT")
    else:
        pts = _el(p, "cac:PartyTaxScheme")
        ts = _el(pts, "cac:TaxScheme")
        _el(ts, "cbc:ID", "VAT")
    ple = _el(p, "cac:PartyLegalEntity")
    _el(ple, "cbc:RegistrationName", party.name)


def _tax_category(parent, tag, cat, pct, code="", reason="", full=True):
    tc = _el(parent, tag)
    if full:
        _el(tc, "cbc:ID", cat, schemeID="UN/ECE 5305", schemeAgencyID="6")
    else:
        _el(tc, "cbc:ID", cat)
    _el(tc, "cbc:Percent", fmt(pct))
    if cat != "S" and code:
        _el(tc, "cbc:TaxExemptionReasonCode", code)
        _el(tc, "cbc:TaxExemptionReason", reason or code)
    ts = _el(tc, "cac:TaxScheme")
    if full:
        _el(ts, "cbc:ID", "VAT", schemeID="UN/ECE 5153", schemeAgencyID="6")
    else:
        _el(ts, "cbc:ID", "VAT")


def build_invoice_xml(inv: InvoiceData) -> etree._ElementTree:
    """يبني الفاتورة غير الموقعة (بدون UBLExtensions و QR)."""
    nsmap = {None: NS["inv"], "cac": NS["cac"], "cbc": NS["cbc"], "ext": NS["ext"]}
    root = etree.Element(_q("inv", "Invoice"), nsmap=nsmap)
    cur = inv.currency

    _el(root, "cbc:ProfileID", "reporting:1.0")
    _el(root, "cbc:ID", inv.number)
    _el(root, "cbc:UUID", inv.uuid)
    _el(root, "cbc:IssueDate", inv.issue_date)
    _el(root, "cbc:IssueTime", inv.issue_time)
    _el(root, "cbc:InvoiceTypeCode", DOC_TYPE_CODES[inv.doc_type], name=INVOICE_SUBTYPES[inv.subtype])
    if inv.note:
        _el(root, "cbc:Note", inv.note, languageID="ar")
    _el(root, "cbc:DocumentCurrencyCode", cur)
    _el(root, "cbc:TaxCurrencyCode", "SAR")

    if inv.doc_type in ("credit", "debit"):
        br = _el(root, "cac:BillingReference")
        idr = _el(br, "cac:InvoiceDocumentReference")
        _el(idr, "cbc:ID", inv.billing_reference or "N/A")

    adr = _el(root, "cac:AdditionalDocumentReference")
    _el(adr, "cbc:ID", "ICV")
    _el(adr, "cbc:UUID", str(inv.icv))

    adr = _el(root, "cac:AdditionalDocumentReference")
    _el(adr, "cbc:ID", "PIH")
    att = _el(adr, "cac:Attachment")
    _el(att, "cbc:EmbeddedDocumentBinaryObject", inv.pih, mimeCode="text/plain")

    sup = _el(root, "cac:AccountingSupplierParty")
    _party(sup, inv.supplier)
    cust = _el(root, "cac:AccountingCustomerParty")
    if inv.customer:
        _party(cust, inv.customer)

    if inv.subtype == "standard" or inv.delivery_date:
        d = _el(root, "cac:Delivery")
        _el(d, "cbc:ActualDeliveryDate", inv.delivery_date or inv.issue_date)

    pm = _el(root, "cac:PaymentMeans")
    _el(pm, "cbc:PaymentMeansCode", inv.payment_means_code)
    if inv.doc_type in ("credit", "debit"):
        _el(pm, "cbc:InstructionNote", inv.reason or "تعديل")

    totals = inv.totals
    tt = _el(root, "cac:TaxTotal")
    _el(tt, "cbc:TaxAmount", fmt(totals["tax"]), currencyID="SAR")

    tt = _el(root, "cac:TaxTotal")
    _el(tt, "cbc:TaxAmount", fmt(totals["tax"]), currencyID=cur)
    for g in inv.tax_groups:
        st = _el(tt, "cac:TaxSubtotal")
        _el(st, "cbc:TaxableAmount", fmt(g["taxable"]), currencyID=cur)
        _el(st, "cbc:TaxAmount", fmt(g["tax"]), currencyID=cur)
        _tax_category(st, "cac:TaxCategory", g["category"], g["percent"], g["exemption_code"], g["exemption_reason"])

    lmt = _el(root, "cac:LegalMonetaryTotal")
    _el(lmt, "cbc:LineExtensionAmount", fmt(totals["line_extension"]), currencyID=cur)
    _el(lmt, "cbc:TaxExclusiveAmount", fmt(totals["tax_exclusive"]), currencyID=cur)
    _el(lmt, "cbc:TaxInclusiveAmount", fmt(totals["tax_inclusive"]), currencyID=cur)
    _el(lmt, "cbc:AllowanceTotalAmount", "0.00", currencyID=cur)
    _el(lmt, "cbc:PrepaidAmount", "0.00", currencyID=cur)
    _el(lmt, "cbc:PayableAmount", fmt(totals["payable"]), currencyID=cur)

    for i, ln in enumerate(inv.lines, start=1):
        il = _el(root, "cac:InvoiceLine")
        _el(il, "cbc:ID", str(i))
        _el(il, "cbc:InvoicedQuantity", f"{Decimal(str(ln.quantity)):.6f}", unitCode=ln.unit_code)
        _el(il, "cbc:LineExtensionAmount", fmt(ln.net), currencyID=cur)
        if ln.discount and Decimal(str(ln.discount)) > 0:
            ac = _el(il, "cac:AllowanceCharge")
            _el(ac, "cbc:ChargeIndicator", "false")
            _el(ac, "cbc:AllowanceChargeReason", "discount")
            _el(ac, "cbc:Amount", fmt(ln.discount), currencyID=cur)
        ltt = _el(il, "cac:TaxTotal")
        _el(ltt, "cbc:TaxAmount", fmt(ln.vat), currencyID=cur)
        _el(ltt, "cbc:RoundingAmount", fmt(ln.net + ln.vat), currencyID=cur)
        item = _el(il, "cac:Item")
        _el(item, "cbc:Name", ln.name)
        _tax_category(item, "cac:ClassifiedTaxCategory", ln.tax_category, ln.tax_percent, full=False)
        price = _el(il, "cac:Price")
        _el(price, "cbc:PriceAmount", f"{Decimal(str(ln.unit_price)):.2f}", currencyID=cur)

    return etree.ElementTree(root)
