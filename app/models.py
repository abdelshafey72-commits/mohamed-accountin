import datetime as dt
from decimal import Decimal

from sqlalchemy import (JSON, Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

Money = Numeric(18, 2)


class Company(Base):
    """بيانات المنشأة (البائع) - سجل واحد."""
    __tablename__ = "company"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    vat_number: Mapped[str] = mapped_column(String(15), default="")
    crn: Mapped[str] = mapped_column(String(20), default="")          # السجل التجاري
    street: Mapped[str] = mapped_column(String(200), default="")
    building_number: Mapped[str] = mapped_column(String(4), default="")
    additional_number: Mapped[str] = mapped_column(String(4), default="")
    district: Mapped[str] = mapped_column(String(100), default="")
    city: Mapped[str] = mapped_column(String(100), default="")
    postal_code: Mapped[str] = mapped_column(String(5), default="")
    industry: Mapped[str] = mapped_column(String(100), default="Retail")


class EGSUnit(Base):
    """وحدة إصدار فواتير (جهاز/فرع). لكل وحدة شهادتها وسلسلة فواتيرها المستقلة."""
    __tablename__ = "egs_units"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))                    # مثل: كاشير 1 - فرع العليا
    branch_name: Mapped[str] = mapped_column(String(100), default="الفرع الرئيسي")
    city: Mapped[str] = mapped_column(String(100), default="")
    invoice_prefix: Mapped[str] = mapped_column(String(10), default="INV-")
    next_number: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    environment: Mapped[str] = mapped_column(String(20), default="sandbox")
    egs_serial: Mapped[str] = mapped_column(String(200), default="")
    common_name: Mapped[str] = mapped_column(String(100), default="")
    private_key_enc: Mapped[str | None] = mapped_column(Text)
    csr: Mapped[str | None] = mapped_column(Text)
    compliance_token: Mapped[str | None] = mapped_column(Text)
    compliance_secret_enc: Mapped[str | None] = mapped_column(Text)
    compliance_request_id: Mapped[str | None] = mapped_column(String(50))
    production_token: Mapped[str | None] = mapped_column(Text)
    production_secret_enc: Mapped[str | None] = mapped_column(Text)
    onboarding_status: Mapped[str] = mapped_column(String(30), default="not_started")
    onboarding_log: Mapped[list | None] = mapped_column(JSON)
    onboarded_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    local_cert: Mapped[str | None] = mapped_column(Text)

    # سلسلة الفواتير الخاصة بالوحدة
    icv: Mapped[int] = mapped_column(Integer, default=0)
    last_hash: Mapped[str | None] = mapped_column(Text)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)    # يُستخدم لتسجيل الدخول
    full_name: Mapped[str] = mapped_column(String(100), default="")
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(20), default="cashier")  # admin | accountant | cashier
    egs_unit_id: Mapped[int | None] = mapped_column(ForeignKey("egs_units.id"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.now)
    egs_unit: Mapped[EGSUnit | None] = relationship()


class UserSession(Base):
    __tablename__ = "user_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime)
    user: Mapped[User] = relationship()


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.now)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    username: Mapped[str] = mapped_column(String(254), default="")   # البريد الإلكتروني وقت العملية
    action: Mapped[str] = mapped_column(String(50))
    details: Mapped[str] = mapped_column(String(1000), default="")


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20), default="business")    # business | individual
    vat_number: Mapped[str] = mapped_column(String(15), default="")
    id_scheme: Mapped[str] = mapped_column(String(10), default="")
    id_value: Mapped[str] = mapped_column(String(50), default="")
    street: Mapped[str] = mapped_column(String(200), default="")
    building_number: Mapped[str] = mapped_column(String(4), default="")
    additional_number: Mapped[str] = mapped_column(String(4), default="")
    district: Mapped[str] = mapped_column(String(100), default="")
    city: Mapped[str] = mapped_column(String(100), default="")
    postal_code: Mapped[str] = mapped_column(String(10), default="")
    country: Mapped[str] = mapped_column(String(2), default="SA")
    phone: Mapped[str] = mapped_column(String(30), default="")
    email: Mapped[str] = mapped_column(String(100), default="")


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    sku: Mapped[str] = mapped_column(String(50), default="")
    barcode: Mapped[str] = mapped_column(String(50), default="")
    unit_price: Mapped[Decimal] = mapped_column(Money, default=0)
    cost: Mapped[Decimal] = mapped_column(Money, default=0)
    tax_category: Mapped[str] = mapped_column(String(1), default="S")
    tax_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=15)
    exemption_code: Mapped[str] = mapped_column(String(20), default="")
    unit_code: Mapped[str] = mapped_column(String(10), default="PCE")
    track_stock: Mapped[bool] = mapped_column(Boolean, default=False)
    stock_qty: Mapped[Decimal] = mapped_column(Numeric(18, 3), default=0)


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(50), unique=True)
    egs_unit_id: Mapped[int] = mapped_column(ForeignKey("egs_units.id"))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    uuid: Mapped[str] = mapped_column(String(36), unique=True)
    subtype: Mapped[str] = mapped_column(String(20))         # standard | simplified
    doc_type: Mapped[str] = mapped_column(String(20))        # invoice | credit | debit
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))
    issue_date: Mapped[dt.date] = mapped_column(Date)
    issue_time: Mapped[str] = mapped_column(String(8))
    payment_means: Mapped[str] = mapped_column(String(5), default="10")
    paid: Mapped[bool] = mapped_column(Boolean, default=True)  # نقدًا أم آجل
    due_date: Mapped[dt.date | None] = mapped_column(Date)       # تاريخ الاستحقاق للفواتير الآجلة
    billing_reference: Mapped[str] = mapped_column(String(50), default="")
    reason: Mapped[str] = mapped_column(String(500), default="")
    note: Mapped[str] = mapped_column(String(500), default="")

    subtotal: Mapped[Decimal] = mapped_column(Money, default=0)
    vat_total: Mapped[Decimal] = mapped_column(Money, default=0)
    total: Mapped[Decimal] = mapped_column(Money, default=0)

    icv: Mapped[int] = mapped_column(Integer)
    pih: Mapped[str] = mapped_column(Text)
    invoice_hash: Mapped[str] = mapped_column(Text)
    qr: Mapped[str] = mapped_column(Text)
    xml: Mapped[str] = mapped_column(Text)
    cleared_xml: Mapped[str | None] = mapped_column(Text)

    # draft | signed | reported | cleared | warning | rejected | error | local
    status: Mapped[str] = mapped_column(String(20), default="signed")
    zatca_response: Mapped[dict | None] = mapped_column(JSON)
    submitted_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    submit_attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_attempt_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    amount_tendered: Mapped[Decimal | None] = mapped_column(Money)    # المبلغ المستلم (نقاط البيع)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.now)

    customer: Mapped[Customer | None] = relationship()
    egs_unit: Mapped[EGSUnit] = relationship()
    created_by: Mapped[User | None] = relationship()
    lines: Mapped[list["InvoiceLine"]] = relationship(cascade="all, delete-orphan", order_by="InvoiceLine.id")


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"))
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"))
    name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 3))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    discount: Mapped[Decimal] = mapped_column(Money, default=0)
    tax_category: Mapped[str] = mapped_column(String(1), default="S")
    tax_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=15)
    exemption_code: Mapped[str] = mapped_column(String(20), default="")
    net: Mapped[Decimal] = mapped_column(Money)
    vat: Mapped[Decimal] = mapped_column(Money)


class Purchase(Base):
    """فواتير المشتريات والمصروفات (لحساب ضريبة المدخلات)."""
    __tablename__ = "purchases"
    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"))
    supplier_name: Mapped[str] = mapped_column(String(200))
    supplier_vat: Mapped[str] = mapped_column(String(15), default="")
    due_date: Mapped[dt.date | None] = mapped_column(Date)
    reference: Mapped[str] = mapped_column(String(50), default="")
    description: Mapped[str] = mapped_column(String(500), default="")
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    net: Mapped[Decimal] = mapped_column(Money)
    vat: Mapped[Decimal] = mapped_column(Money, default=0)
    total: Mapped[Decimal] = mapped_column(Money)
    paid: Mapped[bool] = mapped_column(Boolean, default=True)
    account: Mapped["Account"] = relationship()
    supplier: Mapped["Supplier | None"] = relationship()


class Account(Base):
    """دليل الحسابات."""
    __tablename__ = "accounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    type: Mapped[str] = mapped_column(String(20))    # asset | liability | equity | revenue | expense


class JournalEntry(Base):
    __tablename__ = "journal_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date)
    description: Mapped[str] = mapped_column(String(500))
    source: Mapped[str] = mapped_column(String(30), default="manual")   # manual | invoice | purchase
    source_id: Mapped[int | None] = mapped_column(Integer)
    lines: Mapped[list["JournalLine"]] = relationship(cascade="all, delete-orphan")


class JournalLine(Base):
    __tablename__ = "journal_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("journal_entries.id"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    debit: Mapped[Decimal] = mapped_column(Money, default=0)
    credit: Mapped[Decimal] = mapped_column(Money, default=0)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"), index=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"), index=True)
    account: Mapped[Account] = relationship()


class Supplier(Base):
    """الموردون."""
    __tablename__ = "suppliers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    vat_number: Mapped[str] = mapped_column(String(15), default="")
    crn: Mapped[str] = mapped_column(String(20), default="")
    street: Mapped[str] = mapped_column(String(200), default="")
    building_number: Mapped[str] = mapped_column(String(4), default="")
    district: Mapped[str] = mapped_column(String(100), default="")
    city: Mapped[str] = mapped_column(String(100), default="")
    postal_code: Mapped[str] = mapped_column(String(10), default="")
    country: Mapped[str] = mapped_column(String(2), default="SA")
    phone: Mapped[str] = mapped_column(String(30), default="")
    email: Mapped[str] = mapped_column(String(100), default="")
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30)


class Voucher(Base):
    """سندات القبض (من العملاء) والصرف (للموردين)."""
    __tablename__ = "vouchers"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(30), unique=True)
    kind: Mapped[str] = mapped_column(String(10))                   # receipt | payment
    date: Mapped[dt.date] = mapped_column(Date)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"))
    amount: Mapped[Decimal] = mapped_column(Money)
    method: Mapped[str] = mapped_column(String(10), default="cash")  # cash | bank | card
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))  # الصندوق أو البنك
    reference: Mapped[str] = mapped_column(String(100), default="")
    notes: Mapped[str] = mapped_column(String(500), default="")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.now)
    customer: Mapped[Customer | None] = relationship()
    supplier: Mapped[Supplier | None] = relationship()
    account: Mapped[Account] = relationship()
    allocations: Mapped[list["VoucherAllocation"]] = relationship(cascade="all, delete-orphan")


class VoucherAllocation(Base):
    """توزيع مبلغ السند على الفواتير (يدعم الدفعات الجزئية)."""
    __tablename__ = "voucher_allocations"
    id: Mapped[int] = mapped_column(primary_key=True)
    voucher_id: Mapped[int] = mapped_column(ForeignKey("vouchers.id"))
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id"), index=True)
    purchase_id: Mapped[int | None] = mapped_column(ForeignKey("purchases.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    invoice: Mapped["Invoice | None"] = relationship()
    purchase: Mapped["Purchase | None"] = relationship()


class Quotation(Base):
    """عروض الأسعار."""
    __tablename__ = "quotations"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(30), unique=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))
    date: Mapped[dt.date] = mapped_column(Date)
    valid_until: Mapped[dt.date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|sent|accepted|rejected|invoiced
    notes: Mapped[str] = mapped_column(String(1000), default="")
    terms: Mapped[str] = mapped_column(String(2000), default="")
    subtotal: Mapped[Decimal] = mapped_column(Money, default=0)
    vat_total: Mapped[Decimal] = mapped_column(Money, default=0)
    total: Mapped[Decimal] = mapped_column(Money, default=0)
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id"))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.now)
    customer: Mapped[Customer | None] = relationship()
    lines: Mapped[list["QuotationLine"]] = relationship(cascade="all, delete-orphan", order_by="QuotationLine.id")


class QuotationLine(Base):
    __tablename__ = "quotation_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    quotation_id: Mapped[int] = mapped_column(ForeignKey("quotations.id"))
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"))
    name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 3))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    discount: Mapped[Decimal] = mapped_column(Money, default=0)
    tax_category: Mapped[str] = mapped_column(String(1), default="S")
    tax_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=15)
    exemption_code: Mapped[str] = mapped_column(String(20), default="")
    net: Mapped[Decimal] = mapped_column(Money)
    vat: Mapped[Decimal] = mapped_column(Money)


class Counter(Base):
    """عدادات ترقيم المستندات (سندات، عروض أسعار...)."""
    __tablename__ = "counters"
    key: Mapped[str] = mapped_column(String(30), primary_key=True)
    value: Mapped[int] = mapped_column(Integer, default=0)
