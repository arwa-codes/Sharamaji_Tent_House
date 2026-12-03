"""SQLAlchemy multi-tenant ORM models for Tent House SaaS Platform."""

from datetime import date, datetime, timezone
from decimal import Decimal
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# --- Multi-Tenant Workspace & Authentication Models ---


class Tenant(Base):
    __tablename__ = "tenants"

    tenant_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    business_name: Mapped[str] = mapped_column(String(150), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False, unique=True, index=True)
    owner_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    contact_email: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="Active", index=True)
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    users: Mapped[list["User"]] = relationship(
        "User", back_populates="tenant", cascade="all, delete-orphan"
    )


class User(Base):
    __tablename__ = "users"

    user_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("tenants.tenant_id", ondelete="CASCADE"), nullable=True, index=True
    )
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    phone: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    permissions: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    email_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    tenant: Mapped["Tenant | None"] = relationship("Tenant", back_populates="users")
    auth_tokens: Mapped[list["AuthToken"]] = relationship(
        "AuthToken", back_populates="user", cascade="all, delete-orphan"
    )
    auth_sessions: Mapped[list["AuthSession"]] = relationship(
        "AuthSession", back_populates="user", cascade="all, delete-orphan"
    )


class AuthToken(Base):
    __tablename__ = "auth_tokens"

    token_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    purpose: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    user: Mapped["User"] = relationship("User", back_populates="auth_tokens")


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    user: Mapped["User"] = relationship("User", back_populates="auth_sessions")


# --- Tenant-Scoped Business Entities ---


class Customer(Base):
    __tablename__ = "customers"

    tenant_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("tenants.tenant_id", ondelete="CASCADE"), primary_key=True
    )
    customer_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False)
    address: Mapped[str] = mapped_column(Text, nullable=False, default="")

    __table_args__ = (
        UniqueConstraint("tenant_id", "phone", name="uq_customers_tenant_phone"),
        Index("ix_customers_tenant_id", "tenant_id"),
    )

    bookings: Mapped[list["Booking"]] = relationship(
        "Booking", back_populates="customer", passive_deletes=True
    )


class InventoryItem(Base):
    __tablename__ = "inventory"

    tenant_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("tenants.tenant_id", ondelete="CASCADE"), primary_key=True
    )
    item_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    total_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rent_per_day: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    __table_args__ = (
        CheckConstraint("total_quantity >= 0", name="ck_inventory_qty_nonneg"),
        CheckConstraint("rent_per_day > 0", name="ck_inventory_rent_pos"),
        Index("ix_inventory_tenant_id", "tenant_id"),
    )

    equipment_units: Mapped[list["EquipmentUnit"]] = relationship(
        "EquipmentUnit", back_populates="item", passive_deletes=True
    )
    booking_items: Mapped[list["BookingItem"]] = relationship(
        "BookingItem", back_populates="item", passive_deletes=True
    )
    returns: Mapped[list["ReturnRecord"]] = relationship(
        "ReturnRecord", back_populates="item", passive_deletes=True
    )


class EquipmentUnit(Base):
    __tablename__ = "equipment_units"

    tenant_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    unit_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(32), nullable=False)
    unit_name: Mapped[str] = mapped_column(String(150), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="Available", index=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["inventory.tenant_id", "inventory.item_id"],
            ondelete="RESTRICT",
            name="fk_units_tenant_item",
        ),
        Index("ix_equipment_units_tenant_item", "tenant_id", "item_id"),
    )

    item: Mapped["InventoryItem"] = relationship(
        "InventoryItem", back_populates="equipment_units"
    )


class Booking(Base):
    __tablename__ = "bookings"

    tenant_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    booking_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(32), nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    event_location: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    booking_date: Mapped[date] = mapped_column(Date, nullable=False)
    delivery_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    return_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    deposit_paid: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    remaining_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    discount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="Confirmed", index=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "customer_id"],
            ["customers.tenant_id", "customers.customer_id"],
            ondelete="RESTRICT",
            name="fk_bookings_tenant_customer",
        ),
        Index("ix_bookings_tenant_dates", "tenant_id", "delivery_date", "return_date"),
        Index("ix_bookings_tenant_customer", "tenant_id", "customer_id"),
    )

    customer: Mapped["Customer"] = relationship("Customer", back_populates="bookings")
    items: Mapped[list["BookingItem"]] = relationship(
        "BookingItem",
        back_populates="booking",
        cascade="all, delete-orphan",
        overlaps="booking_items",
    )
    payments: Mapped[list["Payment"]] = relationship(
        "Payment", back_populates="booking", cascade="all, delete-orphan"
    )
    returns: Mapped[list["ReturnRecord"]] = relationship(
        "ReturnRecord",
        back_populates="booking",
        cascade="all, delete-orphan",
        overlaps="returns",
    )


class BookingItem(Base):
    __tablename__ = "booking_items"

    tenant_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    booking_item_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    booking_id: Mapped[str] = mapped_column(String(32), nullable=False)
    item_id: Mapped[str] = mapped_column(String(32), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    price_per_day: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    total_days: Mapped[int] = mapped_column(Integer, nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "booking_id"],
            ["bookings.tenant_id", "bookings.booking_id"],
            ondelete="CASCADE",
            name="fk_bi_tenant_booking",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["inventory.tenant_id", "inventory.item_id"],
            ondelete="RESTRICT",
            name="fk_bi_tenant_item",
        ),
        CheckConstraint("quantity > 0", name="ck_booking_item_qty_pos"),
        CheckConstraint("total_days >= 1", name="ck_booking_item_days_pos"),
        Index("ix_bi_tenant_booking", "tenant_id", "booking_id"),
        Index("ix_bi_tenant_item", "tenant_id", "item_id"),
    )

    booking: Mapped["Booking"] = relationship(
        "Booking", back_populates="items", overlaps="booking_items,item"
    )
    item: Mapped["InventoryItem"] = relationship(
        "InventoryItem", back_populates="booking_items", overlaps="booking,items"
    )


class Payment(Base):
    __tablename__ = "payments"

    tenant_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    payment_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    booking_id: Mapped[str] = mapped_column(String(32), nullable=False)
    payment_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "booking_id"],
            ["bookings.tenant_id", "bookings.booking_id"],
            ondelete="CASCADE",
            name="fk_payments_tenant_booking",
        ),
        CheckConstraint("payment_amount > 0", name="ck_payment_amount_pos"),
        Index("ix_payments_tenant_booking", "tenant_id", "booking_id"),
    )

    booking: Mapped["Booking"] = relationship("Booking", back_populates="payments")


class ReturnRecord(Base):
    __tablename__ = "returns"

    tenant_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    return_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    booking_id: Mapped[str] = mapped_column(String(32), nullable=False)
    item_id: Mapped[str] = mapped_column(String(32), nullable=False)
    returned_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    damaged_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    late_charges: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    extra_charges: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "booking_id"],
            ["bookings.tenant_id", "bookings.booking_id"],
            ondelete="CASCADE",
            name="fk_returns_tenant_booking",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["inventory.tenant_id", "inventory.item_id"],
            ondelete="RESTRICT",
            name="fk_returns_tenant_item",
        ),
        CheckConstraint("returned_quantity >= 0", name="ck_ret_qty_nonneg"),
        CheckConstraint("damaged_quantity >= 0", name="ck_dmg_qty_nonneg"),
        CheckConstraint("missing_quantity >= 0", name="ck_mis_qty_nonneg"),
        CheckConstraint("late_charges >= 0", name="ck_late_charges_nonneg"),
        CheckConstraint("extra_charges >= 0", name="ck_extra_charges_nonneg"),
        Index("ix_returns_tenant_booking", "tenant_id", "booking_id"),
        Index("ix_returns_tenant_item", "tenant_id", "item_id"),
    )

    booking: Mapped["Booking"] = relationship(
        "Booking", back_populates="returns", overlaps="item,returns"
    )
    item: Mapped["InventoryItem"] = relationship(
        "InventoryItem", back_populates="returns", overlaps="booking,returns"
    )
