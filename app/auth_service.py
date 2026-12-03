"""Authentication, workspace registration, email verification, password reset, and RBAC services."""

import json
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import (
    ALL_STAFF_PERMISSIONS,
    APP_ENV,
    LOCKOUT_MINUTES,
    MAX_FAILED_LOGINS,
    SESSION_EXPIRE_HOURS,
    SMTP_FROM,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_USER,
)
from app.models import AuthSession, AuthToken, Booking, Customer, Tenant, User
from app.security import (
    create_access_token,
    generate_raw_token,
    hash_password,
    hash_token,
    make_slug,
    verify_password,
)
from app.services import DomainError, generate_next_id


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _send_email_if_configured(to_email: str, subject: str, body: str) -> bool:
    if not SMTP_HOST:
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = SMTP_FROM
    msg["To"] = to_email
    msg.set_content(body)
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
            server.starttls()
            if SMTP_USER and SMTP_PASSWORD:
                server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(msg)
        return True
    except Exception:
        return False


def parse_permissions(raw: str) -> List[str]:
    try:
        data = json.loads(raw or "[]")
        return [str(p) for p in data if str(p) in ALL_STAFF_PERMISSIONS]
    except Exception:
        return []


def serialize_user(user: User, tenant: Optional[Tenant] = None) -> Dict[str, Any]:
    perms = ALL_STAFF_PERMISSIONS if user.role == "OWNER" else parse_permissions(user.permissions)
    return {
        "user_id": user.user_id,
        "tenant_id": user.tenant_id,
        "full_name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "role": user.role,
        "permissions": perms,
        "is_active": user.is_active,
        "email_verified": user.email_verified,
        "tenant": (
            {
                "tenant_id": tenant.tenant_id,
                "business_name": tenant.business_name,
                "slug": tenant.slug,
                "contact_email": tenant.contact_email,
                "contact_phone": tenant.contact_phone,
                "address": tenant.address,
                "status": tenant.status,
                "onboarding_completed": tenant.onboarding_completed,
            }
            if tenant
            else None
        ),
    }


def _create_auth_token(db: Session, user_id: str, purpose: str, hours: int = 24) -> str:
    # Invalidate previous unused tokens for the same purpose
    old_tokens = (
        db.query(AuthToken)
        .filter(AuthToken.user_id == user_id, AuthToken.purpose == purpose, AuthToken.used_at.is_(None))
        .all()
    )
    now = _utcnow()
    for ot in old_tokens:
        ot.used_at = now

    existing_ids = [r[0] for r in db.execute(select(AuthToken.token_id)).all()]
    token_id = generate_next_id("TOK", existing_ids)
    raw = generate_raw_token(32)
    db.add(
        AuthToken(
            token_id=token_id,
            user_id=user_id,
            token_hash=hash_token(raw),
            purpose=purpose,
            expires_at=now + timedelta(hours=hours),
        )
    )
    return raw


def register_business(
    db: Session,
    owner_name: str,
    business_name: str,
    email: str,
    phone: str,
    password: str,
    address: str = "",
    base_url: str = "",
) -> Dict[str, Any]:
    norm_email = email.strip().lower()
    if db.query(User).filter(func.lower(User.email) == norm_email).first():
        raise DomainError("An account with this email address already exists.", status_code=409)

    existing_tids = [r[0] for r in db.execute(select(Tenant.tenant_id)).all()]
    tenant_id = generate_next_id("T", existing_tids)

    base_slug = make_slug(business_name)
    slug = base_slug
    counter = 2
    while db.query(Tenant).filter(Tenant.slug == slug).first():
        slug = f"{base_slug}-{counter}"
        counter += 1

    existing_uids = [r[0] for r in db.execute(select(User.user_id)).all()]
    user_id = generate_next_id("USR", existing_uids)

    tenant = Tenant(
        tenant_id=tenant_id,
        business_name=business_name.strip(),
        slug=slug,
        owner_id=user_id,
        contact_email=norm_email,
        contact_phone=phone.strip(),
        address=address.strip(),
        status="Active",
        onboarding_completed=False,
    )
    db.add(tenant)
    db.flush()

    user = User(
        user_id=user_id,
        tenant_id=tenant_id,
        full_name=owner_name.strip(),
        email=norm_email,
        phone=phone.strip(),
        password_hash=hash_password(password),
        role="OWNER",
        permissions=json.dumps(ALL_STAFF_PERMISSIONS),
        is_active=True,
        email_verified=False,
    )
    db.add(user)
    db.flush()

    raw_token = _create_auth_token(db, user_id, "email_verify", hours=24)

    verify_path = f"/verify-email?token={raw_token}"
    full_link = f"{base_url.rstrip('/')}{verify_path}" if base_url else verify_path
    sent_via_smtp = _send_email_if_configured(
        norm_email,
        "Verify your TentFlow workspace email",
        f"Welcome to TentFlow, {user.full_name}!\n\nVerify your email to activate '{tenant.business_name}':\n{full_link}\n",
    )

    if APP_ENV == "production" and not sent_via_smtp:
        db.rollback()
        raise DomainError(
            "Email delivery service (SMTP) is not configured for production registration.",
            status_code=503,
        )

    db.commit()

    resp: Dict[str, Any] = {
        "requires_email_verification": True,
        "message": f"Workspace '{tenant.business_name}' created! Please verify your email before logging in.",
        "email": norm_email,
        "tenant_id": tenant_id,
        "user_id": user_id,
        "email_sent": sent_via_smtp,
    }
    if APP_ENV != "production" and not sent_via_smtp:
        resp["verification_url"] = verify_path
        resp["verification_token"] = raw_token
    return resp


def verify_email_token(db: Session, raw_token: str) -> Dict[str, Any]:
    now = _utcnow()
    tok = (
        db.query(AuthToken)
        .filter(
            AuthToken.token_hash == hash_token(raw_token.strip()),
            AuthToken.purpose == "email_verify",
        )
        .first()
    )
    if not tok or tok.used_at is not None or tok.expires_at < now:
        raise DomainError("Verification link is invalid or has expired.", status_code=400)

    user = db.get(User, tok.user_id)
    if not user:
        raise DomainError("User account not found.", status_code=404)

    user.email_verified = True
    tok.used_at = now
    db.commit()
    return {"verified": True, "email": user.email, "message": "Email verified! You can now log in."}


def resend_verification(db: Session, email: str, base_url: str = "") -> Dict[str, Any]:
    norm_email = email.strip().lower()
    user = db.query(User).filter(func.lower(User.email) == norm_email).first()
    if not user:
        return {"message": "If an unverified account exists for that email, a verification link has been sent."}
    if user.email_verified:
        return {"message": "This email is already verified. You can log in directly."}

    raw_token = _create_auth_token(db, user.user_id, "email_verify", hours=24)
    verify_path = f"/verify-email?token={raw_token}"
    full_link = f"{base_url.rstrip('/')}{verify_path}" if base_url else verify_path
    sent_via_smtp = _send_email_if_configured(
        norm_email,
        "Verify your TentFlow email",
        f"Click to verify your email:\n{full_link}\n",
    )
    if APP_ENV == "production" and not sent_via_smtp:
        db.rollback()
        raise DomainError(
            "Email delivery service (SMTP) is not configured in production.",
            status_code=503,
        )
    db.commit()
    resp: Dict[str, Any] = {"message": "Verification link generated."}
    if APP_ENV != "production" and not sent_via_smtp:
        resp["verification_url"] = verify_path
        resp["verification_token"] = raw_token
    return resp


def login_user(db: Session, email: str, password: str) -> Dict[str, Any]:
    norm_email = email.strip().lower()
    now = _utcnow()
    user = db.query(User).filter(func.lower(User.email) == norm_email).first()
    if not user:
        raise DomainError("Invalid email or password.", status_code=401)

    if user.locked_until and user.locked_until > now:
        mins_left = max(1, int((user.locked_until - now).total_seconds() // 60) + 1)
        raise DomainError(
            f"Account temporarily locked due to repeated failed attempts. Try again in {mins_left} minute(s).",
            status_code=429,
        )

    if not verify_password(password, user.password_hash):
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= MAX_FAILED_LOGINS:
            user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
            user.failed_login_attempts = 0
        db.commit()
        raise DomainError("Invalid email or password.", status_code=401)

    if not user.is_active:
        raise DomainError("Your account has been deactivated by your workspace owner.", status_code=403)

    if not user.email_verified:
        raise DomainError(
            "Email verification required before first login. Please verify your email address.",
            status_code=403,
            details={"code": "EMAIL_NOT_VERIFIED", "email": user.email},
        )

    tenant = None
    if user.role != "PLATFORM_SUPER_ADMIN":
        if not user.tenant_id:
            raise DomainError("User is not assigned to any business workspace.", status_code=403)
        tenant = db.get(Tenant, user.tenant_id)
        if not tenant or tenant.status != "Active":
            raise DomainError("This business workspace is currently suspended.", status_code=403)

    user.failed_login_attempts = 0
    user.locked_until = None

    session_id = generate_raw_token(24)
    db.add(
        AuthSession(
            session_id=session_id,
            user_id=user.user_id,
            expires_at=now + timedelta(hours=SESSION_EXPIRE_HOURS),
        )
    )
    db.commit()

    token = create_access_token(user.user_id, user.tenant_id, user.role, session_id)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": serialize_user(user, tenant),
    }


def logout_session(db: Session, session_id: Optional[str]) -> None:
    if not session_id:
        return
    sess = db.get(AuthSession, session_id)
    if sess and sess.revoked_at is None:
        sess.revoked_at = _utcnow()
        db.commit()


def request_password_reset(db: Session, email: str, base_url: str = "") -> Dict[str, Any]:
    norm_email = email.strip().lower()
    user = db.query(User).filter(func.lower(User.email) == norm_email).first()
    if not user:
        return {"message": "If an account exists for that email, password reset instructions have been issued."}

    raw_token = _create_auth_token(db, user.user_id, "password_reset", hours=2)

    reset_path = f"/reset-password?token={raw_token}"
    full_link = f"{base_url.rstrip('/')}{reset_path}" if base_url else reset_path
    sent_via_smtp = _send_email_if_configured(
        norm_email,
        "Reset your TentFlow password",
        f"Use this link within 2 hours to reset your password:\n{full_link}\n",
    )
    if APP_ENV == "production" and not sent_via_smtp:
        db.rollback()
        raise DomainError(
            "Email delivery service (SMTP) is not configured in production.",
            status_code=503,
        )
    db.commit()
    resp: Dict[str, Any] = {
        "message": "If an account exists for that email, password reset instructions have been issued."
    }
    if APP_ENV != "production" and not sent_via_smtp:
        resp["reset_url"] = reset_path
        resp["reset_token"] = raw_token
    return resp


def confirm_password_reset(db: Session, raw_token: str, new_password: str) -> Dict[str, Any]:
    now = _utcnow()
    tok = (
        db.query(AuthToken)
        .filter(
            AuthToken.token_hash == hash_token(raw_token.strip()),
            AuthToken.purpose == "password_reset",
        )
        .first()
    )
    if not tok or tok.used_at is not None or tok.expires_at < now:
        raise DomainError("Password reset link is invalid or has expired.", status_code=400)

    user = db.get(User, tok.user_id)
    if not user:
        raise DomainError("User account not found.", status_code=404)

    user.password_hash = hash_password(new_password)
    user.failed_login_attempts = 0
    user.locked_until = None
    user.email_verified = True
    tok.used_at = now

    # Revoke all existing sessions for security
    sessions = db.query(AuthSession).filter(AuthSession.user_id == user.user_id, AuthSession.revoked_at.is_(None)).all()
    for s in sessions:
        s.revoked_at = now

    db.commit()
    return {"reset": True, "message": "Password reset successfully. Please log in with your new password."}


# --- Business Settings & Staff Management (OWNER only) ---


def update_business_settings(
    db: Session,
    tenant_id: str,
    business_name: Optional[str] = None,
    contact_email: Optional[str] = None,
    contact_phone: Optional[str] = None,
    address: Optional[str] = None,
    onboarding_completed: Optional[bool] = None,
) -> Tenant:
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise DomainError("Workspace not found.", status_code=404)
    if business_name is not None:
        if not business_name.strip():
            raise DomainError("Business name cannot be empty.")
        tenant.business_name = business_name.strip()
    if contact_email is not None:
        tenant.contact_email = contact_email.strip().lower()
    if contact_phone is not None:
        tenant.contact_phone = contact_phone.strip()
    if address is not None:
        tenant.address = address.strip()
    if onboarding_completed is not None:
        tenant.onboarding_completed = onboarding_completed
    db.commit()
    db.refresh(tenant)
    return tenant


def list_staff(db: Session, tenant_id: str) -> List[Dict[str, Any]]:
    users = (
        db.query(User)
        .filter(User.tenant_id == tenant_id)
        .order_by(User.user_id.asc())
        .all()
    )
    return [serialize_user(u) for u in users]


def create_staff_user(
    db: Session,
    tenant_id: str,
    full_name: str,
    email: str,
    phone: str,
    password: str,
    permissions: List[str],
) -> Dict[str, Any]:
    norm_email = email.strip().lower()
    if db.query(User).filter(func.lower(User.email) == norm_email).first():
        raise DomainError("A user with this email already exists.", status_code=409)

    clean_perms = [p for p in permissions if p in ALL_STAFF_PERMISSIONS]
    if not clean_perms:
        clean_perms = ["dashboard", "bookings"]

    existing_uids = [r[0] for r in db.execute(select(User.user_id)).all()]
    user_id = generate_next_id("USR", existing_uids)

    staff = User(
        user_id=user_id,
        tenant_id=tenant_id,
        full_name=full_name.strip(),
        email=norm_email,
        phone=phone.strip(),
        password_hash=hash_password(password),
        role="STAFF",
        permissions=json.dumps(clean_perms),
        is_active=True,
        email_verified=True,
    )
    db.add(staff)
    db.commit()
    db.refresh(staff)
    return serialize_user(staff)


def update_staff_user(
    db: Session,
    tenant_id: str,
    target_user_id: str,
    full_name: Optional[str] = None,
    phone: Optional[str] = None,
    permissions: Optional[List[str]] = None,
    is_active: Optional[bool] = None,
) -> Dict[str, Any]:
    target = (
        db.query(User)
        .filter(User.user_id == target_user_id, User.tenant_id == tenant_id)
        .first()
    )
    if not target:
        raise DomainError("Staff member not found in your workspace.", status_code=404)
    if target.role == "OWNER" and is_active is False:
        raise DomainError("Cannot deactivate the workspace owner account.", status_code=400)

    if full_name is not None and full_name.strip():
        target.full_name = full_name.strip()
    if phone is not None:
        target.phone = phone.strip()
    if permissions is not None and target.role == "STAFF":
        clean_perms = [p for p in permissions if p in ALL_STAFF_PERMISSIONS]
        target.permissions = json.dumps(clean_perms)
    if is_active is not None:
        target.is_active = is_active
        if not is_active:
            now = _utcnow()
            for s in db.query(AuthSession).filter(AuthSession.user_id == target.user_id, AuthSession.revoked_at.is_(None)).all():
                s.revoked_at = now
    db.commit()
    db.refresh(target)
    return serialize_user(target)


# --- Platform Super Admin Services (Platform-level metadata ONLY) ---


def get_platform_overview(db: Session) -> Dict[str, Any]:
    tenants = db.query(Tenant).order_by(Tenant.created_at.desc()).all()
    now = _utcnow()
    active_sessions = (
        db.query(AuthSession)
        .filter(AuthSession.revoked_at.is_(None), AuthSession.expires_at > now)
        .count()
    )
    total_users = db.query(User).count()

    # Aggregate counts only — never expose private customer names, phones, or financial details
    tenant_rows = []
    for t in tenants:
        u_count = db.query(User).filter(User.tenant_id == t.tenant_id).count()
        b_count = db.query(Booking).filter(Booking.tenant_id == t.tenant_id).count()
        c_count = db.query(Customer).filter(Customer.tenant_id == t.tenant_id).count()
        tenant_rows.append(
            {
                "tenant_id": t.tenant_id,
                "business_name": t.business_name,
                "slug": t.slug,
                "contact_email": t.contact_email,
                "contact_phone": t.contact_phone,
                "status": t.status,
                "onboarding_completed": t.onboarding_completed,
                "created_at": t.created_at.isoformat(),
                "user_count": u_count,
                "customer_count": c_count,
                "booking_count": b_count,
            }
        )

    return {
        "platform_stats": {
            "total_businesses": len(tenants),
            "active_businesses": sum(1 for t in tenants if t.status == "Active"),
            "suspended_businesses": sum(1 for t in tenants if t.status != "Active"),
            "total_platform_users": total_users,
            "active_sessions": active_sessions,
        },
        "businesses": tenant_rows,
    }


def set_tenant_status(db: Session, tenant_id: str, status: str) -> Dict[str, Any]:
    if status not in ("Active", "Suspended"):
        raise DomainError("Status must be 'Active' or 'Suspended'.")
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise DomainError("Business workspace not found.", status_code=404)
    tenant.status = status
    db.commit()
    return {
        "tenant_id": tenant.tenant_id,
        "business_name": tenant.business_name,
        "status": tenant.status,
    }
