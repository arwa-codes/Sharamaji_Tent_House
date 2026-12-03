"""Pydantic schemas for multi-tenant auth, workspace settings, staff, and business operations."""

from datetime import date
from decimal import Decimal
from typing import List, Optional
from pydantic import BaseModel, Field, field_validator, model_validator

from app.config import VALID_CATEGORIES, VALID_UNIT_STATUSES


# --- Authentication & Workspace Schemas ---


class RegisterRequest(BaseModel):
    owner_name: str = Field(..., min_length=2, max_length=150)
    business_name: str = Field(..., min_length=2, max_length=150)
    email: str = Field(..., min_length=5, max_length=255)
    phone: str = Field(..., min_length=10, max_length=10)
    address: str = Field(default="", max_length=500)
    password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("owner_name", "business_name")
    @classmethod
    def non_empty(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Must be at least 2 characters.")
        return v

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError("Please enter a valid email address.")
        return v

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        v = v.strip()
        if not v.isdigit() or len(v) != 10:
            raise ValueError("Phone number must be exactly 10 digits.")
        return v

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if not any(ch.isalpha() for ch in v) or not any(ch.isdigit() for ch in v):
            raise ValueError("Password must include at least one letter and one number.")
        return v

    @model_validator(mode="after")
    def passwords_match(self):
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match.")
        return self


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class EmailRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)


class VerifyEmailRequest(BaseModel):
    token: str = Field(..., min_length=10)


class ResetPasswordConfirmRequest(BaseModel):
    token: str = Field(..., min_length=10)
    new_password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_pw(cls, v: str) -> str:
        if not any(ch.isalpha() for ch in v) or not any(ch.isdigit() for ch in v):
            raise ValueError("Password must include at least one letter and one number.")
        return v

    @model_validator(mode="after")
    def passwords_match(self):
        if self.new_password != self.confirm_password:
            raise ValueError("Passwords do not match.")
        return self


class BusinessSettingsUpdate(BaseModel):
    business_name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    contact_email: Optional[str] = Field(default=None, min_length=5, max_length=255)
    contact_phone: Optional[str] = Field(default=None, min_length=10, max_length=10)
    address: Optional[str] = Field(default=None, max_length=500)
    onboarding_completed: Optional[bool] = None


class StaffCreateRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=150)
    email: str = Field(..., min_length=5, max_length=255)
    phone: str = Field(default="", max_length=20)
    password: str = Field(..., min_length=8, max_length=128)
    permissions: List[str] = Field(default_factory=list)

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError("Please enter a valid email address.")
        return v

    @field_validator("password")
    @classmethod
    def validate_pw(cls, v: str) -> str:
        if not any(ch.isalpha() for ch in v) or not any(ch.isdigit() for ch in v):
            raise ValueError("Password must include at least one letter and one number.")
        return v


class StaffUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    phone: Optional[str] = Field(default=None, max_length=20)
    permissions: Optional[List[str]] = None
    is_active: Optional[bool] = None


class TenantStatusUpdate(BaseModel):
    status: str


# --- Business Domain Schemas ---


class CustomerCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    phone: str = Field(..., min_length=10, max_length=10)
    address: str = Field(default="", max_length=500)

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Customer name cannot be empty.")
        return v

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        v = v.strip()
        if not v.isdigit() or len(v) != 10:
            raise ValueError("Phone number must be exactly 10 digits.")
        return v


class CustomerUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    phone: Optional[str] = Field(default=None, min_length=10, max_length=10)
    address: Optional[str] = Field(default=None, max_length=500)

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not v.isdigit() or len(v) != 10:
            raise ValueError("Phone number must be exactly 10 digits.")
        return v


class InventoryCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    category: str
    total_quantity: int = Field(..., ge=0)
    rent_per_day: Decimal = Field(..., gt=0)

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Item name cannot be empty.")
        return v

    @field_validator("category")
    @classmethod
    def validate_category(cls, v: str) -> str:
        match = next((c for c in VALID_CATEGORIES if c.lower() == v.strip().lower()), None)
        if not match:
            raise ValueError(f"Invalid category. Choose from: {', '.join(VALID_CATEGORIES)}")
        return match


class InventoryUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    category: Optional[str] = None
    total_quantity: Optional[int] = Field(default=None, ge=0)
    rent_per_day: Optional[Decimal] = Field(default=None, gt=0)

    @field_validator("category")
    @classmethod
    def validate_category(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        match = next((c for c in VALID_CATEGORIES if c.lower() == v.strip().lower()), None)
        if not match:
            raise ValueError(f"Invalid category. Choose from: {', '.join(VALID_CATEGORIES)}")
        return match


class EquipmentUnitCreate(BaseModel):
    item_id: str = Field(..., min_length=1, max_length=32)
    unit_name: Optional[str] = Field(default=None, max_length=150)
    status: str = Field(default="Available")

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: str) -> str:
        match = next((s for s in VALID_UNIT_STATUSES if s.lower() == v.strip().lower()), None)
        if not match:
            raise ValueError(f"Invalid status. Choose from: {', '.join(VALID_UNIT_STATUSES)}")
        return match


class EquipmentUnitStatusUpdate(BaseModel):
    status: str

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: str) -> str:
        match = next((s for s in VALID_UNIT_STATUSES if s.lower() == v.strip().lower()), None)
        if not match:
            raise ValueError(f"Invalid status. Choose from: {', '.join(VALID_UNIT_STATUSES)}")
        return match


class BookingItemInput(BaseModel):
    item_id: str
    quantity: int = Field(..., gt=0)


class BookingCreate(BaseModel):
    customer_id: str
    event_type: str = Field(default="", max_length=100)
    event_location: str = Field(default="", max_length=255)
    delivery_date: date
    return_date: date
    items: List[BookingItemInput] = Field(..., min_length=1)
    discount: Decimal = Field(default=Decimal("0.00"), ge=0)
    deposit_paid: Decimal = Field(default=Decimal("0.00"), ge=0)


class PaymentCreate(BaseModel):
    full_payment: bool = False
    payment_amount: Optional[Decimal] = Field(default=None, gt=0)


class DiscountApply(BaseModel):
    additional_discount: Decimal = Field(..., gt=0)


class ReturnItemInput(BaseModel):
    item_id: str
    returned_quantity: int = Field(default=0, ge=0)
    damaged_quantity: int = Field(default=0, ge=0)
    missing_quantity: int = Field(default=0, ge=0)
    late_charges: Decimal = Field(default=Decimal("0.00"), ge=0)
    extra_charges: Decimal = Field(default=Decimal("0.00"), ge=0)
    unit_ids_to_update: List[str] = Field(default_factory=list)
    damaged_unit_status: Optional[str] = Field(default="Broken")


class ReturnCreate(BaseModel):
    items: List[ReturnItemInput] = Field(..., min_length=1)


class CloseBookingInput(BaseModel):
    confirm_with_balance: bool = False
