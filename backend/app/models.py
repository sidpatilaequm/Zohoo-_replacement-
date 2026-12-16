from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import (String, Integer, BigInteger, SmallInteger, Numeric, Date, DateTime, Boolean,
                        ForeignKey, Enum, Text, UniqueConstraint, LargeBinary, func)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base

PERMS = ["invoice","saved","po","vinv","so","del","grn","disc","phys","stock","proforma","signatures",
         "audit","bankstmt","cardstmt","employees","expenses","finstmt",
         "crec","vpay","reports","registers","gstr","customers","vendors",
         "materials","attrs","hsn","org","users","data"]

# Only these types are our own goods; consignment belongs to the vendor
# until it is consumed, so it never raises the sellable figure.
OWNED_TYPES = {"NORMAL", "RESERVED", "DAMAGED"}
STOCK_TYPES = ["NORMAL", "RESERVED", "DAMAGED", "CONSIGNMENT"]

class State(Base):
    __tablename__="states"
    code: Mapped[str]=mapped_column(String(2),primary_key=True)
    name: Mapped[str]=mapped_column(String(60))

class Uom(Base):
    __tablename__="uoms"
    code: Mapped[str]=mapped_column(String(6),primary_key=True)
    name: Mapped[str]=mapped_column(String(40))

class Tenant(Base):
    __tablename__="tenants"
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    name: Mapped[str]=mapped_column(String(160))
    gstin: Mapped[str|None]=mapped_column(String(15),nullable=True,unique=True)
    pan: Mapped[str|None]=mapped_column(String(10),nullable=True)
    addr: Mapped[str|None]=mapped_column(String(255),nullable=True)
    city: Mapped[str|None]=mapped_column(String(80),nullable=True)
    state_code: Mapped[str]=mapped_column(String(2),ForeignKey("states.code"))
    pin: Mapped[str|None]=mapped_column(String(6),nullable=True)
    user_limit: Mapped[int]=mapped_column(Integer,default=5)
    company_type: Mapped[str]=mapped_column(
        Enum("TRADING","NONTRADING",name="cotype"),default="NONTRADING")
    logo: Mapped[str|None]=mapped_column(Text,nullable=True)
    inv_prefix: Mapped[str]=mapped_column(String(24),default="INV/")
    inv_seq: Mapped[int]=mapped_column(Integer,default=1)
    po_prefix: Mapped[str]=mapped_column(String(24),default="PO/")
    po_seq: Mapped[int]=mapped_column(Integer,default=1)
    bank: Mapped[str|None]=mapped_column(String(255),nullable=True)
        # v2.4 financial year / numbering
    fy_start_month: Mapped[int]=mapped_column(Integer,default=4)
    fy_start_day: Mapped[int]=mapped_column(Integer,default=1)
    inv_fy: Mapped[bool]=mapped_column(Boolean,default=False)
    po_fy: Mapped[bool]=mapped_column(Boolean,default=False)
    vinv_prefix: Mapped[str]=mapped_column(String(24),default="PINV/")
    vinv_seq: Mapped[int]=mapped_column(Integer,default=1)
    vinv_fy: Mapped[bool]=mapped_column(Boolean,default=False)
    pro_prefix: Mapped[str]=mapped_column(String(20),default="PI/")
    pro_seq: Mapped[int]=mapped_column(Integer,default=1)
    pro_fy: Mapped[bool]=mapped_column(Boolean,default=False)
    inv_notes: Mapped[str|None]=mapped_column(Text,nullable=True)
    inv_terms: Mapped[str|None]=mapped_column(Text,nullable=True)
    sig_on_tax: Mapped[bool]=mapped_column(Boolean,default=True)
    sig_on_pro: Mapped[bool]=mapped_column(Boolean,default=True)

    # automatic master codes
    cust_prefix: Mapped[str]=mapped_column(String(12),default="C")
    cust_seq: Mapped[int]=mapped_column(Integer,default=1)
    vend_prefix: Mapped[str]=mapped_column(String(12),default="V")
    vend_seq: Mapped[int]=mapped_column(Integer,default=1)
    mat_prefix: Mapped[str]=mapped_column(String(12),default="M")
    mat_seq: Mapped[int]=mapped_column(Integer,default=1)

    # structured organisation bank details
    bank_name: Mapped[str|None]=mapped_column(String(120),nullable=True)
    bank_ifsc: Mapped[str|None]=mapped_column(String(11),nullable=True)
    bank_account: Mapped[str|None]=mapped_column(String(30),nullable=True)
    smtp_from_name: Mapped[str|None]=mapped_column(String(120),nullable=True)
    smtp_from_email: Mapped[str|None]=mapped_column(String(160),nullable=True)
    smtp_reply_to: Mapped[str|None]=mapped_column(String(160),nullable=True)
    smtp_bcc: Mapped[str|None]=mapped_column(String(160),nullable=True)
    smtp_host: Mapped[str|None]=mapped_column(String(160),nullable=True)
    smtp_port: Mapped[int|None]=mapped_column(Integer,nullable=True)
    smtp_encryption: Mapped[str|None]=mapped_column(
        Enum("STARTTLS","SSL","NONE",name="smtp_enc"),nullable=True)
    smtp_username: Mapped[str|None]=mapped_column(String(160),nullable=True)
    smtp_password: Mapped[str|None]=mapped_column(String(255),nullable=True)

class User(Base):
    __tablename__="users"
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    name: Mapped[str]=mapped_column(String(120))
    email: Mapped[str]=mapped_column(String(160),unique=True)
    pwd_hash: Mapped[str]=mapped_column(String(255))
    entra_tenant_id: Mapped[str|None]=mapped_column(
    String(64), nullable=True
    )
    entra_object_id: Mapped[str|None]=mapped_column(
        String(64), nullable=True
    )
    status: Mapped[str]=mapped_column(Enum("ACTIVE","PENDING","DISABLED",name="ustatus"),default="PENDING")
    requested_tenant: Mapped[int|None]=mapped_column(ForeignKey("tenants.id"),nullable=True)
    roles: Mapped[list["UserRole"]]=relationship(back_populates="user",
        cascade="all, delete-orphan",lazy="selectin")

class Group(Base):
    __tablename__="user_groups"
    __table_args__=(UniqueConstraint("tenant_id","name",name="uq_g"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    name: Mapped[str]=mapped_column(String(80))
    read_only: Mapped[bool]=mapped_column(Boolean,default=False)
    perms: Mapped[list["GroupPerm"]]=relationship(back_populates="group",
        cascade="all, delete-orphan",lazy="selectin")

class GroupPerm(Base):
    __tablename__="group_perms"
    group_id: Mapped[int]=mapped_column(ForeignKey("user_groups.id",ondelete="CASCADE"),primary_key=True)
    perm: Mapped[str]=mapped_column(String(32),primary_key=True)
    group: Mapped[Group]=relationship(back_populates="perms")

class UserRole(Base):
    __tablename__="user_roles"
    user_id: Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="CASCADE"),primary_key=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"),primary_key=True)
    group_id: Mapped[int]=mapped_column(ForeignKey("user_groups.id"))
    user: Mapped[User]=relationship(back_populates="roles")
    group: Mapped[Group]=relationship(lazy="selectin")
    tenant: Mapped[Tenant]=relationship(lazy="selectin")

class AuthHandoff(Base):
    __tablename__ = "auth_handoffs"

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    code_hash: Mapped[str] = mapped_column(
        String(64), unique=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE")
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False
    )
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

class Customer(Base):
    __tablename__="customers"
    __table_args__=(UniqueConstraint("tenant_id","code",name="uq_c"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    code: Mapped[str]=mapped_column(String(20))
    name: Mapped[str]=mapped_column(String(160))
    logo: Mapped[str|None]=mapped_column(Text,nullable=True)
    party_type: Mapped[str]=mapped_column(Enum("B2B","B2C",name="cpt"),default="B2B")
    bill_addr: Mapped[str]=mapped_column(String(255))
    bill_city: Mapped[str]=mapped_column(String(80))
    bill_state: Mapped[str]=mapped_column(String(2),ForeignKey("states.code"))
    bill_pin: Mapped[str|None]=mapped_column(String(6),nullable=True)
    ship_same: Mapped[bool]=mapped_column(Boolean,default=True)
    ship_addr: Mapped[str|None]=mapped_column(String(255),nullable=True)
    ship_city: Mapped[str|None]=mapped_column(String(80),nullable=True)
    ship_state: Mapped[str|None]=mapped_column(String(2),ForeignKey("states.code"),nullable=True)
    ship_pin: Mapped[str|None]=mapped_column(String(6),nullable=True)
    pan: Mapped[str|None]=mapped_column(String(10),nullable=True)
    msme_registered: Mapped[bool]=mapped_column(Boolean,default=False)
    msme_number: Mapped[str|None]=mapped_column(String(30),nullable=True)
    bank_name: Mapped[str|None]=mapped_column(String(120),nullable=True)
    bank_ifsc: Mapped[str|None]=mapped_column(String(11),nullable=True)
    bank_account: Mapped[str|None]=mapped_column(String(30),nullable=True)
    email: Mapped[str|None]=mapped_column(String(160),nullable=True)
    payment_term_days: Mapped[int]=mapped_column(Integer,default=0)
    payment_terms: Mapped[str|None]=mapped_column(String(120),nullable=True)
    pan: Mapped[str|None]=mapped_column(String(10),nullable=True)
    bank_ifsc: Mapped[str|None]=mapped_column(String(11),nullable=True)
    bank_account: Mapped[str|None]=mapped_column(String(24),nullable=True)
    gstins: Mapped[list["CustomerGstin"]]=relationship(back_populates="customer",
        cascade="all, delete-orphan",lazy="selectin")

class CustomerGstin(Base):
    __tablename__="customer_gstins"
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    customer_id: Mapped[int]=mapped_column(ForeignKey("customers.id",ondelete="CASCADE"))
    gstin: Mapped[str]=mapped_column(String(15),unique=True)
    state_code: Mapped[str]=mapped_column(String(2),ForeignKey("states.code"))
    label: Mapped[str|None]=mapped_column(String(80),nullable=True)
    is_default: Mapped[bool]=mapped_column(Boolean,default=False)
    customer: Mapped[Customer]=relationship(back_populates="gstins")

class Vendor(Base):
    __tablename__="vendors"
    __table_args__=(UniqueConstraint("tenant_id","code",name="uq_v"),)

    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    code: Mapped[str]=mapped_column(String(20))
    name: Mapped[str]=mapped_column(String(160))
    logo: Mapped[str|None]=mapped_column(Text,nullable=True)
    party_type: Mapped[str]=mapped_column(
        Enum("B2B","B2C",name="vpt"),default="B2B")
    addr: Mapped[str]=mapped_column(String(255))
    city: Mapped[str]=mapped_column(String(80))
    state_code: Mapped[str]=mapped_column(
        String(2),ForeignKey("states.code"))
    pin: Mapped[str|None]=mapped_column(String(6),nullable=True)

    pan: Mapped[str|None]=mapped_column(String(10),nullable=True)
    msme_registered: Mapped[bool]=mapped_column(Boolean,default=False)
    msme_number: Mapped[str|None]=mapped_column(String(30),nullable=True)
    bank_name: Mapped[str|None]=mapped_column(String(120),nullable=True)
    bank_ifsc: Mapped[str|None]=mapped_column(String(11),nullable=True)
    bank_account: Mapped[str|None]=mapped_column(String(24),nullable=True)
    email: Mapped[str|None]=mapped_column(String(160),nullable=True)
    payment_term_days: Mapped[int]=mapped_column(Integer,default=0)
    payment_terms: Mapped[str|None]=mapped_column(String(120),nullable=True)
    tds_section: Mapped[str|None]=mapped_column(String(10),nullable=True)
    tds_rate: Mapped[Decimal]=mapped_column(Numeric(5,2),default=0)
    # v5.4 — the financial-statement line this vendor's invoices are booked to
    fs_line: Mapped[str|None]=mapped_column(String(40),nullable=True)

    gstins: Mapped[list["VendorGstin"]]=relationship(
        back_populates="vendor",
        cascade="all, delete-orphan",
        lazy="selectin")
    
class VendorGstin(Base):
    __tablename__="vendor_gstins"
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    vendor_id: Mapped[int]=mapped_column(ForeignKey("vendors.id",ondelete="CASCADE"))
    gstin: Mapped[str]=mapped_column(String(15),unique=True)
    state_code: Mapped[str]=mapped_column(String(2),ForeignKey("states.code"))
    label: Mapped[str|None]=mapped_column(String(80),nullable=True)
    is_default: Mapped[bool]=mapped_column(Boolean,default=False)
    vendor: Mapped[Vendor]=relationship(back_populates="gstins")

class Material(Base):
    __tablename__="materials"
    __table_args__=(UniqueConstraint("tenant_id","code",name="uq_m"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    code: Mapped[str]=mapped_column(String(30))
    descr: Mapped[str]=mapped_column(String(200))
    price: Mapped[Decimal]=mapped_column(Numeric(14,2))
    price_inclusive: Mapped[bool]=mapped_column(Boolean,default=False)
    cost: Mapped[Decimal]=mapped_column(Numeric(14,2),default=0)
    hsn: Mapped[str]=mapped_column(String(8))
    stock_qty: Mapped[Decimal]=mapped_column(Numeric(14,3),default=0)
    uom: Mapped[str]=mapped_column(String(6),ForeignKey("uoms.code"))
    batch_managed: Mapped[bool]=mapped_column(Boolean,default=False)
    shelf_life_days: Mapped[int]=mapped_column(Integer,default=0)
    sgst_pct: Mapped[Decimal]=mapped_column(Numeric(5,2))
    cgst_pct: Mapped[Decimal]=mapped_column(Numeric(5,2))
    igst_pct: Mapped[Decimal]=mapped_column(Numeric(5,2))
    active: Mapped[bool]=mapped_column(Boolean,default=True)
    # v5.4 — the profit-and-loss line this head is reported under
    fs_line: Mapped[str|None]=mapped_column(String(40),nullable=True)

class Invoice(Base):
    __tablename__="invoices"
    # v4.6 — a number may be typed by hand; it must not repeat within its
    # financial year for the same kind of document.
    __table_args__=(UniqueConstraint("tenant_id","doc_type","fy","doc_no",name="uq_i_fy"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    doc_no: Mapped[str]=mapped_column(String(40))
    doc_type: Mapped[str]=mapped_column(Enum("TAX","PRO",name="dtype"),default="TAX")
    doc_date: Mapped[date]=mapped_column(Date)
    fy: Mapped[str]=mapped_column(String(9))   # v4.6 — financial year of doc_date, e.g. "2026-27"
    due_date: Mapped[date|None]=mapped_column(Date,nullable=True)
    customer_id: Mapped[int]=mapped_column(ForeignKey("customers.id"))
    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_by: Mapped["User | None"] = relationship(lazy="selectin")
    gstin: Mapped[str|None]=mapped_column(String(15),nullable=True)
    pos_state: Mapped[str]=mapped_column(String(2),ForeignKey("states.code"))
    po_no: Mapped[str|None]=mapped_column(String(60),nullable=True)
    po_date: Mapped[date|None]=mapped_column(Date,nullable=True)
    reverse_chg: Mapped[str]=mapped_column(Enum("Y","N",name="rchg"),default="N")
    converted_from: Mapped[str|None]=mapped_column(String(40),nullable=True)
    converted_to: Mapped[str|None]=mapped_column(String(40),nullable=True)
    converted_to_id: Mapped[int|None]=mapped_column(Integer,nullable=True)
    converted_on: Mapped[date|None]=mapped_column(Date,nullable=True)
    status: Mapped[str]=mapped_column(
        Enum("ACTIVE","CANCELLED",name="istat"),default="ACTIVE"
    )
    cancelled_on: Mapped[date|None]=mapped_column(Date,nullable=True)
    cancelled_by: Mapped[str|None]=mapped_column(String(120),nullable=True)
    cancel_reason: Mapped[str|None]=mapped_column(String(200),nullable=True)
    subject: Mapped[str|None]=mapped_column(String(200),nullable=True)
    renewal_date: Mapped[date|None]=mapped_column(Date,nullable=True)
    reminder_days: Mapped[int|None]=mapped_column(Integer,nullable=True)
    reminder_email: Mapped[str|None]=mapped_column(String(200),nullable=True)
    reminder_sent_at: Mapped[datetime|None]=mapped_column(DateTime,nullable=True)
    instructions: Mapped[str|None]=mapped_column(Text,nullable=True)

    # v4.1 — selected billing/shipping addresses
    bill_addr_id: Mapped[int|None]=mapped_column(
        ForeignKey("party_addresses.id"),nullable=True
    )
    ship_addr_id: Mapped[int|None]=mapped_column(
        ForeignKey("party_addresses.id"),nullable=True
    )

    # v4.1 — manual place of supply / price mode
    pos_manual: Mapped[bool]=mapped_column(Boolean,default=False)
    price_mode: Mapped[str]=mapped_column(
        Enum("MATERIAL","INCL","EXCL",name="pmode2"),default="MATERIAL"
    )

    # v4.6 — overall discount, spread over the lines before tax
    disc_type: Mapped[str|None]=mapped_column(
        Enum("PCT","AMT",name="disctype"),nullable=True)
    disc_value: Mapped[Decimal]=mapped_column(Numeric(14,4),default=0)

    lines: Mapped[list["InvoiceLine"]]=relationship(back_populates="invoice",
        cascade="all, delete-orphan",lazy="selectin")
    customer: Mapped[Customer]=relationship(lazy="selectin")
    created_by: Mapped[User | None] = relationship(
        foreign_keys=[created_by_user_id], lazy="selectin"
    )

class InvoiceLine(Base):
    __tablename__="invoice_lines"
    __table_args__=(UniqueConstraint("invoice_id","line_no",name="uq_il"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    invoice_id: Mapped[int]=mapped_column(ForeignKey("invoices.id",ondelete="CASCADE"))
    line_no: Mapped[int]=mapped_column(SmallInteger)
    material_id: Mapped[int]=mapped_column(ForeignKey("materials.id"))
    qty: Mapped[Decimal]=mapped_column(Numeric(14,3))
    price: Mapped[Decimal]=mapped_column(Numeric(14,2))
    descr2: Mapped[str|None]=mapped_column(String(200),nullable=True)

    # v4.1 — GST rate selected for this invoice line
    sgst_pct: Mapped[Decimal|None]=mapped_column(Numeric(5,2),nullable=True)
    cgst_pct: Mapped[Decimal|None]=mapped_column(Numeric(5,2),nullable=True)
    igst_pct: Mapped[Decimal|None]=mapped_column(Numeric(5,2),nullable=True)
    rate_label: Mapped[str|None]=mapped_column(String(120),nullable=True)
    # v4.1 — price entered inclusive of GST
    price_inclusive: Mapped[bool]=mapped_column(Boolean,default=False)
    # v4.6 — line discount, taken off before tax
    disc_type: Mapped[str|None]=mapped_column(
        Enum("PCT","AMT",name="disctype_l"),nullable=True)
    disc_value: Mapped[Decimal]=mapped_column(Numeric(14,4),default=0)

    invoice: Mapped[Invoice]=relationship(back_populates="lines")
    material: Mapped[Material]=relationship(lazy="selectin")

class DeletedInvoice(Base):
    __tablename__ = "deleted_invoices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    original_invoice_id: Mapped[int] = mapped_column(Integer)
    doc_no: Mapped[str] = mapped_column(String(40))
    doc_type: Mapped[str] = mapped_column(Enum("TAX", "PRO", name="di_dtype"), default="TAX")
    doc_date: Mapped[date] = mapped_column(Date)
    fy: Mapped[str] = mapped_column(String(9))
    customer_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    customer_name: Mapped[str] = mapped_column(String(160))
    customer_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    customer_gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    po_no: Mapped[str | None] = mapped_column(String(60), nullable=True)
    taxable_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    cgst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    sgst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    igst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    deleted_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    deleted_by_name: Mapped[str] = mapped_column(String(120))
    deletion_reason: Mapped[str] = mapped_column(String(255))
    deleted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    snapshot_json: Mapped[str] = mapped_column(Text)

class PurchaseOrder(Base):
    __tablename__="purchase_orders"
    __table_args__=(UniqueConstraint("tenant_id","doc_no",name="uq_po"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    doc_no: Mapped[str]=mapped_column(String(40))
    doc_date: Mapped[date]=mapped_column(Date)
    req_date: Mapped[date|None]=mapped_column(Date,nullable=True)
    vendor_id: Mapped[int]=mapped_column(ForeignKey("vendors.id"))
    gstin: Mapped[str|None]=mapped_column(String(15),nullable=True)
    bill_addr: Mapped[str]=mapped_column(Text)
    ship_same: Mapped[bool]=mapped_column(Boolean,default=True)
    ship_addr: Mapped[str]=mapped_column(Text)
    subject: Mapped[str|None]=mapped_column(String(200),nullable=True)
    payment_terms: Mapped[str|None]=mapped_column(String(120),nullable=True)
    instructions: Mapped[str|None]=mapped_column(Text,nullable=True)
    status: Mapped[str]=mapped_column(Enum("OPEN","INVOICED","CANCELLED",name="postat"),default="OPEN")
    ship_addr_id: Mapped[int|None]=mapped_column(
        ForeignKey("party_addresses.id"),nullable=True
    )
    lines: Mapped[list["PoLine"]]=relationship(back_populates="po",
        cascade="all, delete-orphan",lazy="selectin")
    vendor: Mapped[Vendor]=relationship(lazy="selectin")

class PoLine(Base):
    __tablename__="po_lines"
    __table_args__=(UniqueConstraint("po_id","line_no",name="uq_pl"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    po_id: Mapped[int]=mapped_column(ForeignKey("purchase_orders.id",ondelete="CASCADE"))
    line_no: Mapped[int]=mapped_column(SmallInteger)
    material_id: Mapped[int]=mapped_column(ForeignKey("materials.id"))
    qty: Mapped[Decimal]=mapped_column(Numeric(14,3))
    price: Mapped[Decimal]=mapped_column(Numeric(14,2))
    descr2: Mapped[str|None]=mapped_column(String(200),nullable=True)
    po: Mapped[PurchaseOrder]=relationship(back_populates="lines")
    material: Mapped[Material]=relationship(lazy="selectin")

class VendorInvoice(Base):
    __tablename__="vendor_invoices"
    __table_args__=(UniqueConstraint("tenant_id","vendor_id","doc_no",name="uq_vi"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    doc_no: Mapped[str]=mapped_column(String(40))
    doc_date: Mapped[date]=mapped_column(Date)
    due_date: Mapped[date|None]=mapped_column(Date,nullable=True)
    vendor_id: Mapped[int]=mapped_column(ForeignKey("vendors.id"))
    gstin: Mapped[str|None]=mapped_column(String(15),nullable=True)
    po_id: Mapped[int|None]=mapped_column(ForeignKey("purchase_orders.id"),nullable=True)
    our_no: Mapped[str|None]=mapped_column(String(40),nullable=True)
    lines: Mapped[list["VendorInvoiceLine"]]=relationship(back_populates="vinv",
        cascade="all, delete-orphan",lazy="selectin")
    vendor: Mapped[Vendor]=relationship(lazy="selectin")

class VendorInvoiceLine(Base):
    __tablename__="vendor_invoice_lines"
    __table_args__=(UniqueConstraint("vinv_id","line_no",name="uq_vil"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    vinv_id: Mapped[int]=mapped_column(ForeignKey("vendor_invoices.id",ondelete="CASCADE"))
    line_no: Mapped[int]=mapped_column(SmallInteger)
    material_id: Mapped[int]=mapped_column(ForeignKey("materials.id"))
    qty: Mapped[Decimal]=mapped_column(Numeric(14,3))
    price: Mapped[Decimal]=mapped_column(Numeric(14,2))
    descr2: Mapped[str|None]=mapped_column(String(200),nullable=True)
    vinv: Mapped[VendorInvoice]=relationship(back_populates="lines")
    material: Mapped[Material]=relationship(lazy="selectin")

class Payment(Base):
    __tablename__="payments"
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    pay_type: Mapped[str]=mapped_column(Enum("REC","PAY",name="ptype"))
    pay_date: Mapped[date]=mapped_column(Date)
    invoice_id: Mapped[int|None]=mapped_column(ForeignKey("invoices.id",ondelete="CASCADE"),nullable=True)
    vinv_id: Mapped[int|None]=mapped_column(ForeignKey("vendor_invoices.id",ondelete="CASCADE"),nullable=True)
    vendor_id: Mapped[int|None]=mapped_column(ForeignKey("vendors.id",ondelete="CASCADE"),nullable=True)
    amount: Mapped[Decimal]=mapped_column(Numeric(14,2))
    tds: Mapped[Decimal]=mapped_column(Numeric(14,2),default=0)
    # v5.0 — GST withheld by the payer (GST TDS, CGST Act s.51)
    gst_tds: Mapped[Decimal]=mapped_column(Numeric(14,2),default=0)
    mode: Mapped[str]=mapped_column(Enum("NEFT","RTGS","IMPS","UPI","Cheque","Cash","Adjustment",name="pmode"))
    bank_ref: Mapped[str|None]=mapped_column(String(60),nullable=True)
    bank_acct: Mapped[str|None]=mapped_column(String(80),nullable=True)
    narration: Mapped[str|None]=mapped_column(String(200),nullable=True)
    reverses_id: Mapped[int|None]=mapped_column(
        Integer,nullable=True
    )  # set on a reversal entry
class DocSequence(Base):
    """Next number per document kind per financial year."""
    __tablename__="doc_sequences"

    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"),
        primary_key=True
    )
    kind: Mapped[str] = mapped_column(String(12), primary_key=True)
    fy: Mapped[str] = mapped_column(String(9), primary_key=True)
    next_no: Mapped[int] = mapped_column(Integer, default=1)
# ---------------------------------------------------------- attributes
class Attribute(Base):
    __tablename__="attributes"
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    code: Mapped[str]=mapped_column(String(30),unique=True)
    name: Mapped[str]=mapped_column(String(120))
    attr_type: Mapped[str]=mapped_column(
        Enum("LIST","MULTI","TEXT","NUM","DATE",name="atype"))
    values: Mapped[list["AttributeValue"]]=relationship(
        back_populates="attribute",cascade="all, delete-orphan",lazy="selectin")

class AttributeValue(Base):
    __tablename__="attribute_values"
    __table_args__=(UniqueConstraint("attribute_id","value",name="uq_av"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    attribute_id: Mapped[int]=mapped_column(ForeignKey("attributes.id",ondelete="CASCADE"))
    value: Mapped[str]=mapped_column(String(160))
    attribute: Mapped[Attribute]=relationship(back_populates="values")

class MaterialAttribute(Base):
    __tablename__="material_attributes"
    material_id: Mapped[int]=mapped_column(
        ForeignKey("materials.id",ondelete="CASCADE"),primary_key=True)
    attribute_id: Mapped[int]=mapped_column(
        ForeignKey("attributes.id",ondelete="CASCADE"),primary_key=True)
    value: Mapped[str]=mapped_column(String(400))

# --------------------------------------------------------------- stock
class StockLedger(Base):
    __tablename__="stock_ledger"
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    move_date: Mapped[date]=mapped_column(Date)
    source: Mapped[str]=mapped_column(Enum("GRN","GI","PI",name="slsrc"))
    doc_no: Mapped[str]=mapped_column(String(40))
    material_id: Mapped[int]=mapped_column(ForeignKey("materials.id"))
    stock_type: Mapped[str]=mapped_column(
        Enum("NORMAL","RESERVED","DAMAGED","CONSIGNMENT",name="stype"),default="NORMAL")
    batch: Mapped[str|None]=mapped_column(String(40),nullable=True)
    mfg_date: Mapped[date|None]=mapped_column(Date,nullable=True)
    exp_date: Mapped[date|None]=mapped_column(Date,nullable=True)
    qty: Mapped[Decimal]=mapped_column(Numeric(14,3))
    po_id: Mapped[int|None]=mapped_column(Integer,nullable=True)
    so_id: Mapped[int|None]=mapped_column(Integer,nullable=True)
    party: Mapped[str|None]=mapped_column(String(160),nullable=True)
    material: Mapped[Material]=relationship(lazy="selectin")

class Discrepancy(Base):
    __tablename__="discrepancies"
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    grn_no: Mapped[str]=mapped_column(String(40))
    grn_date: Mapped[date]=mapped_column(Date)
    po_id: Mapped[int]=mapped_column(ForeignKey("purchase_orders.id"))
    material_id: Mapped[int]=mapped_column(ForeignKey("materials.id"))
    ordered_qty: Mapped[Decimal]=mapped_column(Numeric(14,3))
    received_qty: Mapped[Decimal]=mapped_column(Numeric(14,3))
    status: Mapped[str]=mapped_column(Enum("HELD","RELEASED",name="dstat"),default="HELD")
    released_on: Mapped[date|None]=mapped_column(Date,nullable=True)
    released_by: Mapped[str|None]=mapped_column(String(120),nullable=True)
    material: Mapped[Material]=relationship(lazy="selectin")

class PhysicalCount(Base):
    __tablename__="physical_counts"
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    doc_no: Mapped[str]=mapped_column(String(40))
    count_date: Mapped[date]=mapped_column(Date)
    counted_by: Mapped[str|None]=mapped_column(String(120),nullable=True)
    reason: Mapped[str|None]=mapped_column(String(200),nullable=True)
    material_id: Mapped[int]=mapped_column(ForeignKey("materials.id"))
    batch: Mapped[str|None]=mapped_column(String(40),nullable=True)
    stock_type: Mapped[str]=mapped_column(
        Enum("NORMAL","RESERVED","DAMAGED","CONSIGNMENT",name="pcstype"))
    book_qty: Mapped[Decimal]=mapped_column(Numeric(14,3))
    counted_qty: Mapped[Decimal]=mapped_column(Numeric(14,3))
    diff_qty: Mapped[Decimal]=mapped_column(Numeric(14,3))
    material: Mapped[Material]=relationship(lazy="selectin")

# ------------------------------------------------------------ ordering
class SalesOrder(Base):
    __tablename__="sales_orders"
    __table_args__=(UniqueConstraint("tenant_id","doc_no",name="uq_so"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    doc_no: Mapped[str]=mapped_column(String(40))
    doc_date: Mapped[date]=mapped_column(Date)
    req_date: Mapped[date|None]=mapped_column(Date,nullable=True)
    customer_id: Mapped[int]=mapped_column(ForeignKey("customers.id"))
    cust_ref: Mapped[str|None]=mapped_column(String(60),nullable=True)
    lines: Mapped[list["SoLine"]]=relationship(back_populates="so",
        cascade="all, delete-orphan",lazy="selectin")
    customer: Mapped[Customer]=relationship(lazy="selectin")

class SoLine(Base):
    __tablename__="so_lines"
    __table_args__=(UniqueConstraint("so_id","line_no",name="uq_sol"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    so_id: Mapped[int]=mapped_column(ForeignKey("sales_orders.id",ondelete="CASCADE"))
    line_no: Mapped[int]=mapped_column(SmallInteger)
    material_id: Mapped[int]=mapped_column(ForeignKey("materials.id"))
    qty: Mapped[Decimal]=mapped_column(Numeric(14,3))
    price: Mapped[Decimal]=mapped_column(Numeric(14,2))
    so: Mapped[SalesOrder]=relationship(back_populates="lines")
    material: Mapped[Material]=relationship(lazy="selectin")

class Delivery(Base):
    __tablename__="deliveries"
    __table_args__=(UniqueConstraint("tenant_id","doc_no",name="uq_dl"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    doc_no: Mapped[str]=mapped_column(String(40))
    doc_date: Mapped[date]=mapped_column(Date)
    so_id: Mapped[int]=mapped_column(ForeignKey("sales_orders.id"))
    ship_to: Mapped[str|None]=mapped_column(String(400),nullable=True)
    lines: Mapped[list["DeliveryLine"]]=relationship(back_populates="delivery",
        cascade="all, delete-orphan",lazy="selectin")
    so: Mapped[SalesOrder]=relationship(lazy="selectin")

class DeliveryLine(Base):
    __tablename__="delivery_lines"
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    delivery_id: Mapped[int]=mapped_column(ForeignKey("deliveries.id",ondelete="CASCADE"))
    material_id: Mapped[int]=mapped_column(ForeignKey("materials.id"))
    batch: Mapped[str|None]=mapped_column(String(40),nullable=True)
    stock_type: Mapped[str]=mapped_column(
        Enum("NORMAL","RESERVED","DAMAGED","CONSIGNMENT",name="dlstype"),default="NORMAL")
    exp_date: Mapped[date|None]=mapped_column(Date,nullable=True)
    qty: Mapped[Decimal]=mapped_column(Numeric(14,3))
    delivery: Mapped[Delivery]=relationship(back_populates="lines")
    material: Mapped[Material]=relationship(lazy="selectin")

# ------------------------------------------------------- shared masters
class Designation(Base):
    __tablename__="designations"
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    name: Mapped[str]=mapped_column(String(80),unique=True)

class Bank(Base):
    __tablename__="banks"
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    name: Mapped[str]=mapped_column(String(120),unique=True)
    short_code: Mapped[str|None]=mapped_column(String(12),nullable=True)

class HsnCode(Base):
    __tablename__="hsn_codes"
    __table_args__=(UniqueConstraint("tenant_id","code",name="uq_h"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    code: Mapped[str]=mapped_column(String(8))
    descr: Mapped[str]=mapped_column(String(200))
    kind: Mapped[str]=mapped_column(Enum("HSN","SAC",name="hkind"),default="HSN")
    sgst_pct: Mapped[Decimal]=mapped_column(Numeric(5,2))
    cgst_pct: Mapped[Decimal]=mapped_column(Numeric(5,2))
    igst_pct: Mapped[Decimal]=mapped_column(Numeric(5,2))
    cess_pct: Mapped[Decimal]=mapped_column(Numeric(5,2),default=0)
    active: Mapped[bool]=mapped_column(Boolean,default=True)
    # v5.4 — the profit-and-loss line this head is reported under
    fs_line: Mapped[str|None]=mapped_column(String(40),nullable=True)

class PartyContact(Base):
    __tablename__="party_contacts"
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    party_kind: Mapped[str]=mapped_column(Enum("CUSTOMER","VENDOR",name="pkind"))
    party_id: Mapped[int]=mapped_column(Integer)
    first_name: Mapped[str]=mapped_column(String(60))
    middle_name: Mapped[str|None]=mapped_column(String(60),nullable=True)
    last_name: Mapped[str|None]=mapped_column(String(60),nullable=True)
    designation_id: Mapped[int|None]=mapped_column(
        ForeignKey("designations.id"),nullable=True)
    phone: Mapped[str|None]=mapped_column(String(20),nullable=True)
    email: Mapped[str|None]=mapped_column(String(160),nullable=True)
    is_primary: Mapped[bool]=mapped_column(Boolean,default=False)
    designation: Mapped[Designation|None]=relationship(lazy="selectin")

class Gstr3bUpload(Base):
    __tablename__="gstr3b_uploads"
    __table_args__=(UniqueConstraint("tenant_id","period",name="uq_g3"),)
    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id",ondelete="CASCADE"))
    period: Mapped[str]=mapped_column(String(7))
    uploaded_by: Mapped[str|None]=mapped_column(String(120),nullable=True)
    out_taxable: Mapped[Decimal]=mapped_column(Numeric(16,2),default=0)
    out_igst: Mapped[Decimal]=mapped_column(Numeric(16,2),default=0)
    out_cgst: Mapped[Decimal]=mapped_column(Numeric(16,2),default=0)
    out_sgst: Mapped[Decimal]=mapped_column(Numeric(16,2),default=0)
    itc_igst: Mapped[Decimal]=mapped_column(Numeric(16,2),default=0)
    itc_cgst: Mapped[Decimal]=mapped_column(Numeric(16,2),default=0)
    itc_sgst: Mapped[Decimal]=mapped_column(Numeric(16,2),default=0)
# ------------------------------------------------ additional addresses
class PartyAddress(Base):
    __tablename__="party_addresses"
    __table_args__=(UniqueConstraint("tenant_id","party_kind","party_id","label",
                                     name="uq_pa"),)

    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(
        ForeignKey("tenants.id",ondelete="CASCADE")
    )
    party_kind: Mapped[str]=mapped_column(
        Enum("CUSTOMER","VENDOR",name="pakind")
    )
    party_id: Mapped[int]=mapped_column(Integer)
    label: Mapped[str]=mapped_column(String(80))
    addr_type: Mapped[str]=mapped_column(
        Enum("BILLING","SHIPPING","BOTH",name="paatype"),default="BOTH"
    )
    gstin: Mapped[str|None]=mapped_column(String(15),nullable=True)
    addr: Mapped[str]=mapped_column(String(255))
    city: Mapped[str]=mapped_column(String(80))
    state_code: Mapped[str]=mapped_column(
        String(2),ForeignKey("states.code")
    )
    pin: Mapped[str|None]=mapped_column(String(6),nullable=True)
    contact: Mapped[str|None]=mapped_column(String(120),nullable=True)
    phone: Mapped[str|None]=mapped_column(String(20),nullable=True)
    is_default: Mapped[bool]=mapped_column(Boolean,default=False)
    active: Mapped[bool]=mapped_column(Boolean,default=True)
    # v5.4 — the profit-and-loss line this head is reported under
    fs_line: Mapped[str|None]=mapped_column(String(40),nullable=True)


class HsnRate(Base):
    __tablename__="hsn_rates"
    __table_args__=(UniqueConstraint("hsn_id","label",name="uq_hr"),)

    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    hsn_id: Mapped[int]=mapped_column(
        ForeignKey("hsn_codes.id",ondelete="CASCADE")
    )
    label: Mapped[str]=mapped_column(String(120))
    sgst_pct: Mapped[Decimal]=mapped_column(Numeric(5,2))
    cgst_pct: Mapped[Decimal]=mapped_column(Numeric(5,2))
    igst_pct: Mapped[Decimal]=mapped_column(Numeric(5,2))
    cess_pct: Mapped[Decimal]=mapped_column(Numeric(5,2),default=0)
    condition_note: Mapped[str|None]=mapped_column(String(255),nullable=True)
    is_default: Mapped[bool]=mapped_column(Boolean,default=False)
    active: Mapped[bool]=mapped_column(Boolean,default=True)
    # v5.4 — the profit-and-loss line this head is reported under
    fs_line: Mapped[str|None]=mapped_column(String(40),nullable=True)

# ------------------------------------------------ bank and card statements
class StmtAccount(Base):
    __tablename__="stmt_accounts"
    __table_args__=(UniqueConstraint("tenant_id","kind","label",name="uq_sa"),)

    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(
        ForeignKey("tenants.id",ondelete="CASCADE")
    )
    kind: Mapped[str]=mapped_column(Enum("BANK","CARD",name="sakind"))
    label: Mapped[str]=mapped_column(String(120))
    holder: Mapped[str|None]=mapped_column(String(120),nullable=True)
    number_hint: Mapped[str|None]=mapped_column(String(30),nullable=True)
    active: Mapped[bool]=mapped_column(Boolean,default=True)
    # v5.4 — the profit-and-loss line this head is reported under
    fs_line: Mapped[str|None]=mapped_column(String(40),nullable=True)
    created_at: Mapped[datetime]=mapped_column(DateTime,server_default=func.now())


class StmtUpload(Base):
    __tablename__="stmt_uploads"

    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(
        ForeignKey("tenants.id",ondelete="CASCADE")
    )
    account_id: Mapped[int]=mapped_column(
        ForeignKey("stmt_accounts.id",ondelete="CASCADE")
    )
    period: Mapped[str]=mapped_column(String(7))
    filename: Mapped[str]=mapped_column(String(200))
    uploaded_by: Mapped[str|None]=mapped_column(String(120),nullable=True)
    txns_found: Mapped[int]=mapped_column(Integer,default=0)
    txns_new: Mapped[int]=mapped_column(Integer,default=0)
    created_at: Mapped[datetime]=mapped_column(DateTime,server_default=func.now())
    account: Mapped[StmtAccount]=relationship(lazy="selectin")


class StmtTxn(Base):
    __tablename__="stmt_txns"
    __table_args__=(UniqueConstraint("tenant_id","account_id","fingerprint",name="uq_st"),)

    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(
        ForeignKey("tenants.id",ondelete="CASCADE")
    )
    account_id: Mapped[int]=mapped_column(
        ForeignKey("stmt_accounts.id",ondelete="CASCADE")
    )
    upload_id: Mapped[int]=mapped_column(
        ForeignKey("stmt_uploads.id",ondelete="CASCADE")
    )
    txn_date: Mapped[date]=mapped_column(Date)
    descr: Mapped[str]=mapped_column(String(240))
    debit: Mapped[Decimal]=mapped_column(Numeric(14,2),default=0)
    credit: Mapped[Decimal]=mapped_column(Numeric(14,2),default=0)
    fingerprint: Mapped[str]=mapped_column(String(40))
    allocation: Mapped[str]=mapped_column(
        Enum("NA","UNALLOCATED","COMPANY","PERSONAL",name="salloc"),
        default="NA"
    )
    category: Mapped[str|None]=mapped_column(String(60),nullable=True)
    notes: Mapped[str|None]=mapped_column(String(200),nullable=True)
    allocated_by: Mapped[str|None]=mapped_column(String(120),nullable=True)
    allocated_at: Mapped[datetime|None]=mapped_column(DateTime,nullable=True)


# ------------------------------------------------ employees (v4.2)
class Employee(Base):
    """A person on the payroll. Bank debits for salary or reimbursed expenses
    are attached to the employee on the Bank Statements screen."""
    __tablename__="employees"
    __table_args__=(UniqueConstraint("tenant_id","emp_code",name="uq_emp_code"),
                    UniqueConstraint("tenant_id","email",name="uq_emp_email"))

    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(
        ForeignKey("tenants.id",ondelete="CASCADE")
    )
    emp_code: Mapped[str]=mapped_column(String(20))
    first_name: Mapped[str]=mapped_column(String(60))
    last_name: Mapped[str]=mapped_column(String(60))
    email: Mapped[str]=mapped_column(String(160))
    active: Mapped[bool]=mapped_column(Boolean,default=True)
    # v5.4 — the profit-and-loss line this head is reported under
    fs_line: Mapped[str|None]=mapped_column(String(40),nullable=True)
    created_at: Mapped[datetime]=mapped_column(DateTime,server_default=func.now())


class ExpenseHead(Base):
    """An expense head (v4.3): Expense ID and name, e.g. EXP001 Travel.
    Employee expenses paid from the bank are booked to one, and its names
    are the categories offered for company spends on director cards."""
    __tablename__="expense_heads"
    __table_args__=(UniqueConstraint("tenant_id","exp_code",name="uq_exph_code"),
                    UniqueConstraint("tenant_id","name",name="uq_exph_name"))

    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(
        ForeignKey("tenants.id",ondelete="CASCADE")
    )
    exp_code: Mapped[str]=mapped_column(String(20))
    name: Mapped[str]=mapped_column(String(80))
    active: Mapped[bool]=mapped_column(Boolean,default=True)
    # v5.4 — the profit-and-loss line this head is reported under
    fs_line: Mapped[str|None]=mapped_column(String(40),nullable=True)
    created_at: Mapped[datetime]=mapped_column(DateTime,server_default=func.now())


class Director(Base):
    """A director who lends money to the company (v4.8). A bank credit can be
    attached to a director as a loan received, and a bank debit as a loan
    repaid, so the balance owed to each director is always known."""
    __tablename__="directors"
    __table_args__=(UniqueConstraint("tenant_id","name",name="uq_dir_name"),)

    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(
        ForeignKey("tenants.id",ondelete="CASCADE")
    )
    name: Mapped[str]=mapped_column(String(120))
    din: Mapped[str|None]=mapped_column(String(8),nullable=True)
    pan: Mapped[str|None]=mapped_column(String(10),nullable=True)
    active: Mapped[bool]=mapped_column(Boolean,default=True)
    # v5.4 — the profit-and-loss line this head is reported under
    fs_line: Mapped[str|None]=mapped_column(String(40),nullable=True)
    created_at: Mapped[datetime]=mapped_column(DateTime,server_default=func.now())


class StmtTxnLink(Base):
    """What a bank transaction is for (v4.2).

    A credit can carry one or more customer invoices it settles, money an
    employee paid back, or a loan received from a director; a debit can carry
    vendor invoices it pays, an employee's salary or expense, or a loan
    repaid to a director. The amounts attached to one transaction never
    exceed the transaction itself.

    v4.8 — an invoice attachment can also carry TDS: the part of the invoice
    that was not paid because tax was deducted at source. Amount plus TDS
    across all attachments never exceeds the invoice.
    """
    __tablename__="stmt_txn_links"

    id: Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=True)
    tenant_id: Mapped[int]=mapped_column(
        ForeignKey("tenants.id",ondelete="CASCADE")
    )
    txn_id: Mapped[int]=mapped_column(
        ForeignKey("stmt_txns.id",ondelete="CASCADE")
    )
    link_type: Mapped[str]=mapped_column(
        Enum("CUST_INV","VEND_INV","EMPLOYEE","DIRECTOR_LOAN","GOVT","VEND_ADV",name="sltype")
    )
    invoice_id: Mapped[int|None]=mapped_column(
        ForeignKey("invoices.id",ondelete="CASCADE"),nullable=True
    )
    vinv_id: Mapped[int|None]=mapped_column(
        ForeignKey("vendor_invoices.id",ondelete="CASCADE"),nullable=True
    )
    vendor_id: Mapped[int|None]=mapped_column(
        ForeignKey("vendors.id"),nullable=True
    )
    employee_id: Mapped[int|None]=mapped_column(
        ForeignKey("employees.id"),nullable=True
    )
    purpose: Mapped[str|None]=mapped_column(
        Enum("SALARY","EXPENSE","REFUND",name="slpurpose"),nullable=True
    )
    # v4.8 — a loan received from (credit) or repaid to (debit) a director
    director_id: Mapped[int|None]=mapped_column(
        ForeignKey("directors.id"),nullable=True
    )
    # v4.3 — the expense head an employee expense is booked to
    expense_id: Mapped[int|None]=mapped_column(
        ForeignKey("expense_heads.id"),nullable=True
    )
    amount: Mapped[Decimal]=mapped_column(Numeric(14,2))
    # v4.8 — TDS deducted on an invoice attachment (not money that moved)
    tds: Mapped[Decimal]=mapped_column(Numeric(14,2),default=0)
    # v5.0 — GST withheld on an invoice attachment: GST TDS under CGST Act
    # s.51 (government and notified deductors keep 2% of the taxable value
    # and pay it to the government in the supplier's name)
    gst_tds: Mapped[Decimal]=mapped_column(Numeric(14,2),default=0)
    # v5.0 — a payment to the government (statutory compliance): which
    # liability it pays, the month it is for, and the challan reference
    govt_kind: Mapped[str|None]=mapped_column(
        Enum("GST","TDS","PF","ESI","OTHER","ITAX",name="slgovt"),nullable=True
    )
    govt_period: Mapped[str|None]=mapped_column(String(7),nullable=True)
    challan_ref: Mapped[str|None]=mapped_column(String(40),nullable=True)
    govt_descr: Mapped[str|None]=mapped_column(String(120),nullable=True)
    # v4.9 — the receipt this attachment posted on Customer Payments, so the
    # invoice shows as paid. Removed with the attachment.
    payment_id: Mapped[int|None]=mapped_column(
        ForeignKey("payments.id",ondelete="SET NULL"),nullable=True
    )
    notes: Mapped[str|None]=mapped_column(String(200),nullable=True)
    linked_by: Mapped[str|None]=mapped_column(String(120),nullable=True)
    linked_at: Mapped[datetime]=mapped_column(DateTime,server_default=func.now())
# ------------------------------------------------ documents (v4.4, v4.6)
class DocFile(Base):
    """A document attached to a customer invoice, vendor invoice, purchase order, or statement transaction."""
    __tablename__="doc_files"

    id: Mapped[int]=mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True
    )
    tenant_id: Mapped[int]=mapped_column(
        ForeignKey("tenants.id",ondelete="CASCADE")
    )
    invoice_id: Mapped[int|None]=mapped_column(
        ForeignKey("invoices.id",ondelete="CASCADE"),
        nullable=True
    )
    vinv_id: Mapped[int|None]=mapped_column(
        ForeignKey("vendor_invoices.id",ondelete="CASCADE"),
        nullable=True
    )
    po_id: Mapped[int|None]=mapped_column(
        ForeignKey("purchase_orders.id",ondelete="CASCADE"),
        nullable=True
    )
    stmt_txn_id: Mapped[int|None]=mapped_column(
        ForeignKey("stmt_txns.id",ondelete="CASCADE"),
        nullable=True
    )
    filename: Mapped[str]=mapped_column(String(200))
    content_type: Mapped[str]=mapped_column(String(100))
    size_bytes: Mapped[int]=mapped_column(Integer)
    content: Mapped[bytes]=mapped_column(LargeBinary)
    notes: Mapped[str|None]=mapped_column(
        String(200),
        nullable=True
    )
    uploaded_by: Mapped[str|None]=mapped_column(
        String(120),
        nullable=True
    )
    created_at: Mapped[datetime]=mapped_column(
        DateTime,
        server_default=func.now()
    )

class EmailLog(Base):
    __tablename__ = "email_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    doc_kind: Mapped[str] = mapped_column(String(8))
    doc_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    doc_no: Mapped[str | None] = mapped_column(String(40), nullable=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    sent_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    from_addr: Mapped[str | None] = mapped_column(String(200), nullable=True)
    to_addrs: Mapped[str] = mapped_column(Text)
    cc_addrs: Mapped[str | None] = mapped_column(Text, nullable=True)
    bcc_addrs: Mapped[str | None] = mapped_column(Text, nullable=True)
    subject: Mapped[str] = mapped_column(String(250))
    attachments: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(8), default="SENT")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class Signatory(Base):
    __tablename__ = "signatories"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    designation: Mapped[str] = mapped_column(String(80), default="Director")
    image: Mapped[str] = mapped_column(Text)
    on_invoices: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    uploaded_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


# ------------------------------------------------ financial statements (v5.4)
class FinYear(Base):
    """A financial year whose statements are kept here (v5.4): the audited
    figures of an earlier year typed in from the signed accounts, and the
    assumptions used to project the year in progress."""
    __tablename__ = "fin_years"
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    fy: Mapped[str] = mapped_column(String(9), primary_key=True)
    basis: Mapped[str] = mapped_column(
        Enum("AUDITED", "PROVISIONAL", name="finbasis"), default="AUDITED")
    notes: Mapped[str | None] = mapped_column(String(400), nullable=True)
    assumptions: Mapped[str | None] = mapped_column(Text, nullable=True)   # JSON
    updated_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class FinValue(Base):
    """One line of an entered year: balance sheet, profit and loss or cash
    flow, in rupees. The line code says which statement it belongs to."""
    __tablename__ = "fin_values"
    __table_args__ = (UniqueConstraint("tenant_id", "fy", "line_code", name="uq_finval"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    fy: Mapped[str] = mapped_column(String(9))
    line_code: Mapped[str] = mapped_column(String(40))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)


class FinJournal(Base):
    """A manual journal for the year being built from the books: what the
    documents cannot know — an accrual, a provision, interest income."""
    __tablename__ = "fin_journals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    jdate: Mapped[date] = mapped_column(Date)
    dr_line: Mapped[str] = mapped_column(String(40))
    cr_line: Mapped[str] = mapped_column(String(40))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
