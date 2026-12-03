"""FastAPI authentication, RBAC, and strict tenant-isolation dependencies."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.auth_service import parse_permissions
from app.config import ALL_STAFF_PERMISSIONS
from app.database import get_db
from app.models import AuthSession, Tenant, User
from app.security import decode_access_token
from app.services import DomainError

COOKIE_NAME = "tentflow_session"
CSRF_COOKIE_NAME = "tentflow_csrf"


@dataclass
class AuthContext:
    user: User
    tenant: Optional[Tenant]
    tenant_id: Optional[str]
    role: str
    permissions: List[str]
    session_id: str


def _extract_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[len("Bearer "):].strip()
    cookie_token = request.cookies.get(COOKIE_NAME)
    if cookie_token:
        return cookie_token.strip()
    return None


def get_optional_auth(
    request: Request, db: Session = Depends(get_db)
) -> Optional[AuthContext]:
    raw_token = _extract_token(request)
    if not raw_token:
        return None
    payload = decode_access_token(raw_token)
    if not payload:
        return None

    session_id = payload.get("jti")
    user_id = payload.get("sub")
    if not session_id or not user_id:
        return None

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    sess = db.get(AuthSession, session_id)
    if not sess or sess.revoked_at is not None or sess.expires_at < now:
        return None

    user = db.get(User, user_id)
    if not user or not user.is_active or not user.email_verified:
        return None

    tenant = None
    if user.role != "PLATFORM_SUPER_ADMIN":
        if not user.tenant_id:
            return None
        tenant = db.get(Tenant, user.tenant_id)
        if not tenant or tenant.status != "Active":
            return None
        # Ensure JWT tenant claim matches DB user's actual tenant
        if payload.get("tid") != user.tenant_id:
            return None

    perms = (
        ALL_STAFF_PERMISSIONS
        if user.role == "OWNER"
        else ([] if user.role == "PLATFORM_SUPER_ADMIN" else parse_permissions(user.permissions))
    )
    return AuthContext(
        user=user,
        tenant=tenant,
        tenant_id=user.tenant_id,
        role=user.role,
        permissions=perms,
        session_id=session_id,
    )


def get_current_auth(
    ctx: Optional[AuthContext] = Depends(get_optional_auth),
) -> AuthContext:
    if not ctx:
        raise DomainError("Authentication required.", status_code=401)
    return ctx


def require_tenant_user(
    ctx: AuthContext = Depends(get_current_auth),
) -> AuthContext:
    if ctx.role not in ("OWNER", "STAFF") or not ctx.tenant_id or not ctx.tenant:
        raise DomainError(
            "Workspace access required. Platform super admins cannot access private tenant business records.",
            status_code=403,
        )
    return ctx


def require_owner(
    ctx: AuthContext = Depends(require_tenant_user),
) -> AuthContext:
    if ctx.role != "OWNER":
        raise DomainError("Only workspace owners can perform this action.", status_code=403)
    return ctx


def require_permission(perm: str):
    def _checker(ctx: AuthContext = Depends(require_tenant_user)) -> AuthContext:
        if ctx.role == "OWNER":
            return ctx
        if perm not in ctx.permissions:
            raise DomainError(
                f"Access denied: missing '{perm}' permission.", status_code=403
            )
        return ctx

    return _checker


def require_any_permission(*perms: str):
    def _checker(ctx: AuthContext = Depends(require_tenant_user)) -> AuthContext:
        if ctx.role == "OWNER":
            return ctx
        if not any(p in ctx.permissions for p in perms):
            raise DomainError(
                f"Access denied: requires one of {', '.join(perms)}.", status_code=403
            )
        return ctx

    return _checker


def require_super_admin(
    ctx: AuthContext = Depends(get_current_auth),
) -> AuthContext:
    if ctx.role != "PLATFORM_SUPER_ADMIN" or ctx.tenant_id is not None:
        raise DomainError("Platform Super Admin access required.", status_code=403)
    return ctx
