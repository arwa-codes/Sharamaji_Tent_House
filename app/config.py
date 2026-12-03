"""Application configuration loaded strictly from environment variables."""

import os
import secrets
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def normalize_database_url(url: str) -> str:
    """Ensure SQLAlchemy uses the installed psycopg v3 driver for PostgreSQL URLs."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://") and "+psycopg" not in url.split("://", 1)[0]:
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


APP_ENV = os.getenv("APP_ENV", "development").strip().lower()

RAW_DATABASE_URL = os.getenv("DATABASE_URL", "")
if not RAW_DATABASE_URL:
    if APP_ENV == "production":
        raise RuntimeError("DATABASE_URL environment variable must be set in production.")
    RAW_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/sharmaji_tent_house"

DATABASE_URL = normalize_database_url(RAW_DATABASE_URL)

DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))

# Auth & Security Configuration (never use hardcoded static production secrets)
_raw_jwt_secret = os.getenv("JWT_SECRET_KEY", "").strip()
if APP_ENV == "production":
    if len(_raw_jwt_secret) < 32:
        raise RuntimeError(
            "JWT_SECRET_KEY must be set to at least 32 random characters in production."
        )
    JWT_SECRET_KEY = _raw_jwt_secret
else:
    JWT_SECRET_KEY = _raw_jwt_secret or secrets.token_urlsafe(48)

SESSION_EXPIRE_HOURS = int(os.getenv("SESSION_EXPIRE_HOURS", "24"))
MAX_FAILED_LOGINS = int(os.getenv("MAX_FAILED_LOGINS", "5"))
LOCKOUT_MINUTES = int(os.getenv("LOCKOUT_MINUTES", "15"))

# Optional SMTP Configuration for Email Verification & Password Reset
SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "").strip()
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "").strip()
SMTP_FROM = os.getenv("SMTP_FROM", "noreply@tentflow.local").strip()

# Initial Migration / Bootstrap Credentials (explicitly read from env; never defaulted to passwords in code)
SHARMAJI_OWNER_NAME = os.getenv("SHARMAJI_OWNER_NAME", "Rakesh Sharma")
SHARMAJI_OWNER_EMAIL = os.getenv("SHARMAJI_OWNER_EMAIL", "")
SHARMAJI_OWNER_PHONE = os.getenv("SHARMAJI_OWNER_PHONE", "")
SHARMAJI_OWNER_PASSWORD = os.getenv("SHARMAJI_OWNER_PASSWORD", "")

SUPER_ADMIN_NAME = os.getenv("SUPER_ADMIN_NAME", "Platform Administrator")
SUPER_ADMIN_EMAIL = os.getenv("SUPER_ADMIN_EMAIL", "")
SUPER_ADMIN_PASSWORD = os.getenv("SUPER_ADMIN_PASSWORD", "")

VALID_CATEGORIES = ["Tent", "Chair", "Table", "Lighting", "Catering", "Decoration", "Others"]
VALID_UNIT_STATUSES = ["Available", "Maintenance", "Broken"]
VALID_BOOKING_STATUSES = ["Confirmed", "Cancelled", "Closed"]

VALID_ROLES = ["OWNER", "STAFF", "PLATFORM_SUPER_ADMIN"]
ALL_STAFF_PERMISSIONS = [
    "dashboard",
    "customers",
    "inventory",
    "equipment",
    "bookings",
    "calendar",
    "payments",
    "returns",
    "reports",
]
DEFAULT_STAFF_PERMISSIONS = [
    "dashboard",
    "customers",
    "inventory",
    "equipment",
    "bookings",
    "calendar",
    "payments",
    "returns",
]
