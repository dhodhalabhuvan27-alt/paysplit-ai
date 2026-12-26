import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Numeric, String, Text
from sqlalchemy import Enum as SqlEnum
from sqlalchemy.orm import relationship

from .database import Base


class AuditFlagType(str, enum.Enum):
    MATH_MISMATCH = "MATH_MISMATCH"
    DUPLICATE_BILL = "DUPLICATE_BILL"
    FX_MARKUP_HIGH = "FX_MARKUP_HIGH"
    MISSING_FIELD = "MISSING_FIELD"


class AuditSeverity(str, enum.Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class Invoice(Base):
    __tablename__ = "invoices"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    vendor_name = Column(Text, nullable=True)
    invoice_date = Column(Date, nullable=True)
    currency = Column(String(3), nullable=False, default="USD")
    subtotal = Column(Numeric(12, 2), nullable=False, default=0.00)
    tax = Column(Numeric(12, 2), nullable=False, default=0.00)
    total = Column(Numeric(12, 2), nullable=False, default=0.00)
    content_hash = Column(String(64), unique=True, index=True, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    # Relationships
    line_items = relationship(
        "LineItem", back_populates="invoice", cascade="all, delete-orphan"
    )
    audit_flags = relationship(
        "AuditFlag", back_populates="invoice", cascade="all, delete-orphan"
    )
    splits = relationship(
        "Split", back_populates="invoice", cascade="all, delete-orphan"
    )


class LineItem(Base):
    __tablename__ = "line_items"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    invoice_id = Column(
        String(36), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    description = Column(Text, nullable=False)
    quantity = Column(Numeric(10, 2), nullable=False, default=1.00)
    unit_price = Column(Numeric(12, 2), nullable=False, default=0.00)
    line_total = Column(Numeric(12, 2), nullable=False, default=0.00)

    invoice = relationship("Invoice", back_populates="line_items")


class AuditFlag(Base):
    __tablename__ = "audit_flags"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    invoice_id = Column(
        String(36), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    flag_type = Column(
        SqlEnum(AuditFlagType, name="audit_flag_type_enum", native_enum=False),
        nullable=False
    )
    severity = Column(
        SqlEnum(AuditSeverity, name="audit_severity_enum", native_enum=False),
        nullable=False
    )
    details = Column(Text, nullable=False)
    resolved = Column(Boolean, default=False, nullable=False)

    invoice = relationship("Invoice", back_populates="audit_flags")


class Split(Base):
    __tablename__ = "splits"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    invoice_id = Column(
        String(36), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    participant_email = Column(Text, nullable=False)
    original_amount = Column(Numeric(12, 2), nullable=False)
    target_currency = Column(String(3), nullable=False)
    fx_rate_used = Column(Numeric(12, 6), nullable=False)
    converted_amount = Column(Numeric(12, 2), nullable=False)
    paypal_status = Column(Text, default="PENDING", nullable=False)

    invoice = relationship("Invoice", back_populates="splits")
