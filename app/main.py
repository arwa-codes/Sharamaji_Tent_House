"""TentFlow Multi-Tenant SaaS FastAPI Application."""

import hmac
import secrets
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import auth_service, services
from app.config import (
    ALL_STAFF_PERMISSIONS,
    APP_ENV,
    SESSION_EXPIRE_HOURS,
    VALID_BOOKING_STATUSES,
    VALID_CATEGORIES,
    VALID_UNIT_STATUSES,
)
from app.database import get_db, init_db
from app.deps import (
    COOKIE_NAME,
    CSRF_COOKIE_NAME,
    AuthContext,
    get_current_auth,
    get_optional_auth,
    require_any_permission,
    require_owner,
    require_permission,
    require_super_admin,
    require_tenant_user,
)
from app.schemas import (
    BookingCreate,
    BookingItemInput,
    BusinessSettingsUpdate,
    CloseBookingInput,
    CustomerCreate,
    CustomerUpdate,
    DiscountApply,
    EmailRequest,
    EquipmentUnitCreate,
    EquipmentUnitStatusUpdate,
    InventoryCreate,
    InventoryUpdate,
    LoginRequest,
    PaymentCreate,
    RegisterRequest,
    ResetPasswordConfirmRequest,
    ReturnCreate,
    StaffCreateRequest,
    StaffUpdateRequest,
    TenantStatusUpdate,
    VerifyEmailRequest,
)

APP_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="TentFlow · Universal Tent House Management SaaS",
    description="Multi-tenant Tent House Management SaaS platform for bookings, inventory, equipment units, availability, payments, returns, and analytics.",
    version="3.0.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(APP_DIR / "static")), name="static")

_CSRF_EXEMPT_PATHS = {
    "/api/auth/login",
    "/api/auth/register",
    "/api/auth/verify-email",
    "/api/auth/resend-verification",
    "/api/auth/forgot-password",
    "/api/auth/reset-password",
}


@app.middleware("http")
async def security_and_csrf_middleware(request: Request, call_next):
    # 1. Enforce HTTPS behind reverse proxy in production
    if APP_ENV == "production":
        proto = request.headers.get("x-forwarded-proto", "").lower()
        if proto == "http" and request.url.path != "/api/health":
            https_url = str(request.url).replace("http://", "https://", 1)
            return RedirectResponse(url=https_url, status_code=301)

    # 2. Enforce CSRF double-submit & Origin check for cookie-authenticated mutations
    if (
        request.method in {"POST", "PUT", "PATCH", "DELETE"}
        and request.url.path not in _CSRF_EXEMPT_PATHS
        and COOKIE_NAME in request.cookies
        and not request.headers.get("authorization", "").startswith("Bearer ")
    ):
        host = request.headers.get("host", "").split(":")[0].lower()
        origin = request.headers.get("origin") or request.headers.get("referer")
        if origin and host:
            origin_host = (urlparse(origin).hostname or "").lower()
            if origin_host and origin_host != host:
                return JSONResponse(
                    status_code=403,
                    content={"error": "CSRF origin validation failed."},
                )
        csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME, "")
        csrf_header = request.headers.get("x-csrf-token", "")
        if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
            return JSONResponse(
                status_code=403,
                content={"error": "Missing or invalid CSRF token."},
            )

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if APP_ENV == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.exception_handler(services.DomainError)
async def domain_error_handler(_request: Request, exc: services.DomainError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.message, "details": exc.details},
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError):
    errors = []
    for err in exc.errors():
        loc = " -> ".join(str(x) for x in err.get("loc", []) if x != "body")
        msg = err.get("msg", "Invalid input")
        errors.append(f"{loc}: {msg}" if loc else msg)
    return JSONResponse(
        status_code=422,
        content={"error": "; ".join(errors), "details": {"validation_errors": errors}},
    )


# --- Template Helpers ---


def _render_workspace(
    request: Request,
    ctx: AuthContext,
    active_page: str,
    page_title: str,
):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "active_page": active_page,
            "page_title": page_title,
            "valid_categories": VALID_CATEGORIES,
            "valid_unit_statuses": VALID_UNIT_STATUSES,
            "valid_booking_statuses": VALID_BOOKING_STATUSES,
            "all_permissions": ALL_STAFF_PERMISSIONS,
            "current_user": auth_service.serialize_user(ctx.user, ctx.tenant),
        },
    )


def _guard_workspace_page(
    request: Request,
    ctx: Optional[AuthContext],
    active_page: str,
    page_title: str,
    required_perm: Optional[str] = None,
    owner_only: bool = False,
):
    if not ctx:
        return RedirectResponse(url="/login", status_code=302)
    if ctx.role == "PLATFORM_SUPER_ADMIN":
        return RedirectResponse(url="/admin", status_code=302)
    if not ctx.tenant:
        return RedirectResponse(url="/login", status_code=302)
    if active_page != "onboarding" and not ctx.tenant.onboarding_completed and ctx.role == "OWNER":
        return RedirectResponse(url="/onboarding", status_code=302)
    if owner_only and ctx.role != "OWNER":
        return RedirectResponse(url="/dashboard", status_code=302)
    if required_perm and ctx.role != "OWNER" and required_perm not in ctx.permissions:
        return RedirectResponse(url="/dashboard", status_code=302)
    return _render_workspace(request, ctx, active_page, page_title)


# --- Public & Auth HTML Routes ---


@app.get("/", response_class=HTMLResponse)
async def page_root(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    if ctx:
        if ctx.role == "PLATFORM_SUPER_ADMIN":
            return RedirectResponse(url="/admin", status_code=302)
        return RedirectResponse(url="/dashboard", status_code=302)
    return templates.TemplateResponse(request=request, name="landing.html", context={})


@app.get("/login", response_class=HTMLResponse)
async def page_login(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    if ctx:
        return RedirectResponse(
            url="/admin" if ctx.role == "PLATFORM_SUPER_ADMIN" else "/dashboard",
            status_code=302,
        )
    return templates.TemplateResponse(
        request=request, name="auth.html", context={"auth_mode": "login"}
    )


@app.get("/register", response_class=HTMLResponse)
async def page_register(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    if ctx:
        return RedirectResponse(url="/dashboard", status_code=302)
    return templates.TemplateResponse(
        request=request, name="auth.html", context={"auth_mode": "register"}
    )


@app.get("/verify-email", response_class=HTMLResponse)
async def page_verify_email(request: Request, token: str = Query(default="")):
    return templates.TemplateResponse(
        request=request,
        name="auth.html",
        context={"auth_mode": "verify-email", "token": token},
    )


@app.get("/forgot-password", response_class=HTMLResponse)
async def page_forgot_password(request: Request):
    return templates.TemplateResponse(
        request=request, name="auth.html", context={"auth_mode": "forgot-password"}
    )


@app.get("/reset-password", response_class=HTMLResponse)
async def page_reset_password(request: Request, token: str = Query(default="")):
    return templates.TemplateResponse(
        request=request,
        name="auth.html",
        context={"auth_mode": "reset-password", "token": token},
    )


# --- Workspace & Admin HTML Routes ---


@app.get("/onboarding", response_class=HTMLResponse)
async def page_onboarding(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    return _guard_workspace_page(
        request, ctx, "onboarding", "Workspace Onboarding", owner_only=True
    )


@app.get("/dashboard", response_class=HTMLResponse)
async def page_dashboard(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    return _guard_workspace_page(
        request, ctx, "dashboard", "Dashboard", required_perm="dashboard"
    )


@app.get("/customers", response_class=HTMLResponse)
async def page_customers(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    return _guard_workspace_page(
        request, ctx, "customers", "Customers", required_perm="customers"
    )


@app.get("/inventory", response_class=HTMLResponse)
async def page_inventory(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    return _guard_workspace_page(
        request, ctx, "inventory", "Inventory", required_perm="inventory"
    )


@app.get("/equipment", response_class=HTMLResponse)
async def page_equipment(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    return _guard_workspace_page(
        request, ctx, "equipment", "Equipment Units", required_perm="equipment"
    )


@app.get("/bookings", response_class=HTMLResponse)
async def page_bookings(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    return _guard_workspace_page(
        request, ctx, "bookings", "Bookings", required_perm="bookings"
    )


@app.get("/calendar", response_class=HTMLResponse)
async def page_calendar(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    return _guard_workspace_page(
        request, ctx, "calendar", "Calendar & Availability", required_perm="calendar"
    )


@app.get("/payments-returns", response_class=HTMLResponse)
async def page_payments_returns(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    return _guard_workspace_page(
        request, ctx, "payments-returns", "Payments & Returns", required_perm="payments"
    )


@app.get("/reports", response_class=HTMLResponse)
async def page_reports(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    return _guard_workspace_page(
        request, ctx, "reports", "Reports & Analytics", required_perm="reports"
    )


@app.get("/settings", response_class=HTMLResponse)
async def page_settings(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    return _guard_workspace_page(
        request, ctx, "settings", "Business Settings", owner_only=True
    )


@app.get("/staff", response_class=HTMLResponse)
async def page_staff(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    return _guard_workspace_page(
        request, ctx, "staff", "Staff Management", owner_only=True
    )


@app.get("/admin", response_class=HTMLResponse)
async def page_admin(
    request: Request, ctx: Optional[AuthContext] = Depends(get_optional_auth)
):
    if not ctx:
        return RedirectResponse(url="/login", status_code=302)
    if ctx.role != "PLATFORM_SUPER_ADMIN":
        return RedirectResponse(url="/dashboard", status_code=302)
    return _render_workspace(request, ctx, "admin", "Platform Super Admin")


# --- Authentication API ---


@app.post("/api/auth/register", status_code=201)
def api_register(
    payload: RegisterRequest, request: Request, db: Session = Depends(get_db)
):
    base_url = str(request.base_url).rstrip("/")
    return auth_service.register_business(
        db=db,
        owner_name=payload.owner_name,
        business_name=payload.business_name,
        email=payload.email,
        phone=payload.phone,
        password=payload.password,
        address=payload.address,
        base_url=base_url,
    )


@app.post("/api/auth/verify-email")
def api_verify_email(payload: VerifyEmailRequest, db: Session = Depends(get_db)):
    return auth_service.verify_email_token(db, payload.token)


@app.get("/api/auth/verify-email")
def api_verify_email_get(token: str = Query(...), db: Session = Depends(get_db)):
    return auth_service.verify_email_token(db, token)


@app.post("/api/auth/resend-verification")
def api_resend_verification(
    payload: EmailRequest, request: Request, db: Session = Depends(get_db)
):
    return auth_service.resend_verification(
        db, payload.email, base_url=str(request.base_url).rstrip("/")
    )


@app.post("/api/auth/login")
def api_login(
    payload: LoginRequest, response: Response, db: Session = Depends(get_db)
):
    result = auth_service.login_user(db, payload.email, payload.password)
    csrf_token = secrets.token_urlsafe(24)
    response.set_cookie(
        key=COOKIE_NAME,
        value=result["access_token"],
        httponly=True,
        samesite="lax",
        secure=(APP_ENV == "production"),
        max_age=SESSION_EXPIRE_HOURS * 3600,
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        samesite="lax",
        secure=(APP_ENV == "production"),
        max_age=SESSION_EXPIRE_HOURS * 3600,
        path="/",
    )
    return result


@app.post("/api/auth/logout")
def api_logout(
    response: Response,
    ctx: Optional[AuthContext] = Depends(get_optional_auth),
    db: Session = Depends(get_db),
):
    if ctx:
        auth_service.logout_session(db, ctx.session_id)
    response.delete_cookie(key=COOKIE_NAME, path="/")
    response.delete_cookie(key=CSRF_COOKIE_NAME, path="/")
    return {"logged_out": True}


@app.post("/api/auth/forgot-password")
def api_forgot_password(
    payload: EmailRequest, request: Request, db: Session = Depends(get_db)
):
    return auth_service.request_password_reset(
        db, payload.email, base_url=str(request.base_url).rstrip("/")
    )


@app.post("/api/auth/reset-password")
def api_reset_password(
    payload: ResetPasswordConfirmRequest, db: Session = Depends(get_db)
):
    return auth_service.confirm_password_reset(db, payload.token, payload.new_password)


@app.get("/api/auth/me")
def api_me(ctx: AuthContext = Depends(get_current_auth)):
    return {"user": auth_service.serialize_user(ctx.user, ctx.tenant)}


# --- Health API ---


@app.get("/api/health")
def api_health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected"}


# --- Workspace Settings & Staff API (OWNER only) ---


@app.get("/api/workspace/settings")
def api_get_settings(ctx: AuthContext = Depends(require_owner)):
    t = ctx.tenant
    return {
        "tenant": {
            "tenant_id": t.tenant_id,
            "business_name": t.business_name,
            "slug": t.slug,
            "contact_email": t.contact_email,
            "contact_phone": t.contact_phone,
            "address": t.address,
            "status": t.status,
            "onboarding_completed": t.onboarding_completed,
        }
    }


@app.put("/api/workspace/settings")
def api_update_settings(
    payload: BusinessSettingsUpdate,
    ctx: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
):
    t = auth_service.update_business_settings(
        db=db,
        tenant_id=ctx.tenant_id,
        business_name=payload.business_name,
        contact_email=payload.contact_email,
        contact_phone=payload.contact_phone,
        address=payload.address,
        onboarding_completed=payload.onboarding_completed,
    )
    return {
        "tenant": {
            "tenant_id": t.tenant_id,
            "business_name": t.business_name,
            "slug": t.slug,
            "contact_email": t.contact_email,
            "contact_phone": t.contact_phone,
            "address": t.address,
            "status": t.status,
            "onboarding_completed": t.onboarding_completed,
        }
    }


@app.get("/api/workspace/staff")
def api_list_staff(
    ctx: AuthContext = Depends(require_owner), db: Session = Depends(get_db)
):
    return {"staff": auth_service.list_staff(db, ctx.tenant_id)}


@app.post("/api/workspace/staff", status_code=201)
def api_create_staff(
    payload: StaffCreateRequest,
    ctx: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
):
    user = auth_service.create_staff_user(
        db=db,
        tenant_id=ctx.tenant_id,
        full_name=payload.full_name,
        email=payload.email,
        phone=payload.phone,
        password=payload.password,
        permissions=payload.permissions,
    )
    return {"user": user}


@app.patch("/api/workspace/staff/{user_id}")
def api_update_staff(
    user_id: str,
    payload: StaffUpdateRequest,
    ctx: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
):
    user = auth_service.update_staff_user(
        db=db,
        tenant_id=ctx.tenant_id,
        target_user_id=user_id,
        full_name=payload.full_name,
        phone=payload.phone,
        permissions=payload.permissions,
        is_active=payload.is_active,
    )
    return {"user": user}


# --- Platform Super Admin API (Platform-level ONLY, never mixes tenant data) ---


@app.get("/api/admin/overview")
def api_admin_overview(
    ctx: AuthContext = Depends(require_super_admin), db: Session = Depends(get_db)
):
    return auth_service.get_platform_overview(db)


@app.patch("/api/admin/tenants/{tenant_id}/status")
def api_admin_tenant_status(
    tenant_id: str,
    payload: TenantStatusUpdate,
    ctx: AuthContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    return {"tenant": auth_service.set_tenant_status(db, tenant_id, payload.status)}


# --- Tenant-Scoped Dashboard & Business APIs ---


@app.get("/api/dashboard")
def api_dashboard(
    ctx: AuthContext = Depends(require_tenant_user), db: Session = Depends(get_db)
):
    return services.get_dashboard_and_reports(db, ctx.tenant_id)


@app.get("/api/customers")
def api_list_customers(
    q: str = Query(default=""),
    ctx: AuthContext = Depends(require_permission("customers")),
    db: Session = Depends(get_db),
):
    return {"customers": services.list_customers(db, ctx.tenant_id, query=q)}


@app.post("/api/customers", status_code=201)
def api_create_customer(
    payload: CustomerCreate,
    ctx: AuthContext = Depends(require_permission("customers")),
    db: Session = Depends(get_db),
):
    cust = services.create_customer(
        db, ctx.tenant_id, payload.name, payload.phone, payload.address
    )
    return {
        "customer": {
            "customer_id": cust.customer_id,
            "name": cust.name,
            "phone": cust.phone,
            "address": cust.address,
        }
    }


@app.put("/api/customers/{customer_id}")
def api_update_customer(
    customer_id: str,
    payload: CustomerUpdate,
    ctx: AuthContext = Depends(require_permission("customers")),
    db: Session = Depends(get_db),
):
    cust = services.update_customer(
        db, ctx.tenant_id, customer_id, payload.name, payload.phone, payload.address
    )
    return {
        "customer": {
            "customer_id": cust.customer_id,
            "name": cust.name,
            "phone": cust.phone,
            "address": cust.address,
        }
    }


@app.delete("/api/customers/{customer_id}")
def api_delete_customer(
    customer_id: str,
    ctx: AuthContext = Depends(require_permission("customers")),
    db: Session = Depends(get_db),
):
    services.delete_customer(db, ctx.tenant_id, customer_id)
    return {"deleted": True, "customer_id": customer_id}


@app.get("/api/customers/{customer_id}/history")
def api_customer_history(
    customer_id: str,
    ctx: AuthContext = Depends(require_permission("customers")),
    db: Session = Depends(get_db),
):
    return services.get_customer_history(db, ctx.tenant_id, customer_id)


@app.get("/api/inventory")
def api_list_inventory(
    q: str = Query(default=""),
    category: str = Query(default=""),
    ctx: AuthContext = Depends(require_permission("inventory")),
    db: Session = Depends(get_db),
):
    return {"items": services.list_inventory(db, ctx.tenant_id, query=q, category=category)}


@app.post("/api/inventory", status_code=201)
def api_create_inventory(
    payload: InventoryCreate,
    ctx: AuthContext = Depends(require_permission("inventory")),
    db: Session = Depends(get_db),
):
    item = services.create_inventory_item(
        db,
        ctx.tenant_id,
        payload.name,
        payload.category,
        payload.total_quantity,
        payload.rent_per_day,
    )
    return {
        "item": {
            "item_id": item.item_id,
            "name": item.name,
            "category": item.category,
            "total_quantity": item.total_quantity,
            "rent_per_day": float(item.rent_per_day),
        }
    }


@app.put("/api/inventory/{item_id}")
def api_update_inventory(
    item_id: str,
    payload: InventoryUpdate,
    ctx: AuthContext = Depends(require_permission("inventory")),
    db: Session = Depends(get_db),
):
    item = services.update_inventory_item(
        db,
        ctx.tenant_id,
        item_id,
        payload.name,
        payload.category,
        payload.total_quantity,
        payload.rent_per_day,
    )
    return {
        "item": {
            "item_id": item.item_id,
            "name": item.name,
            "category": item.category,
            "total_quantity": item.total_quantity,
            "rent_per_day": float(item.rent_per_day),
        }
    }


@app.delete("/api/inventory/{item_id}")
def api_delete_inventory(
    item_id: str,
    ctx: AuthContext = Depends(require_permission("inventory")),
    db: Session = Depends(get_db),
):
    services.delete_inventory_item(db, ctx.tenant_id, item_id)
    return {"deleted": True, "item_id": item_id}


@app.get("/api/equipment")
def api_list_equipment(
    q: str = Query(default=""),
    status: str = Query(default=""),
    item_id: str = Query(default=""),
    ctx: AuthContext = Depends(require_permission("equipment")),
    db: Session = Depends(get_db),
):
    return {
        "units": services.list_equipment_units(
            db, ctx.tenant_id, query=q, status=status, item_id=item_id
        )
    }


@app.post("/api/equipment", status_code=201)
def api_create_equipment(
    payload: EquipmentUnitCreate,
    ctx: AuthContext = Depends(require_permission("equipment")),
    db: Session = Depends(get_db),
):
    unit = services.create_equipment_unit(
        db, ctx.tenant_id, payload.item_id, payload.unit_name, payload.status
    )
    return {
        "unit": {
            "unit_id": unit.unit_id,
            "item_id": unit.item_id,
            "unit_name": unit.unit_name,
            "status": unit.status,
        }
    }


@app.patch("/api/equipment/{unit_id}/status")
def api_update_equipment_status(
    unit_id: str,
    payload: EquipmentUnitStatusUpdate,
    ctx: AuthContext = Depends(require_permission("equipment")),
    db: Session = Depends(get_db),
):
    unit = services.update_equipment_unit_status(db, ctx.tenant_id, unit_id, payload.status)
    return {
        "unit": {
            "unit_id": unit.unit_id,
            "item_id": unit.item_id,
            "unit_name": unit.unit_name,
            "status": unit.status,
        }
    }


@app.delete("/api/equipment/{unit_id}")
def api_delete_equipment(
    unit_id: str,
    ctx: AuthContext = Depends(require_permission("equipment")),
    db: Session = Depends(get_db),
):
    services.delete_equipment_unit(db, ctx.tenant_id, unit_id)
    return {"deleted": True, "unit_id": unit_id}


@app.get("/api/bookings")
def api_list_bookings(
    q: str = Query(default=""),
    status: str = Query(default=""),
    ctx: AuthContext = Depends(require_permission("bookings")),
    db: Session = Depends(get_db),
):
    return {"bookings": services.list_bookings(db, ctx.tenant_id, query=q, status=status)}


@app.post("/api/bookings", status_code=201)
def api_create_booking(
    payload: BookingCreate,
    ctx: AuthContext = Depends(require_permission("bookings")),
    db: Session = Depends(get_db),
):
    booking = services.create_booking(
        db=db,
        tenant_id=ctx.tenant_id,
        customer_id=payload.customer_id,
        event_type=payload.event_type,
        event_location=payload.event_location,
        delivery_date=payload.delivery_date,
        return_date=payload.return_date,
        items=[item.model_dump() for item in payload.items],
        discount=payload.discount,
        deposit_paid=payload.deposit_paid,
    )
    return {"booking": booking}


@app.get("/api/bookings/{booking_id}")
def api_get_booking(
    booking_id: str,
    ctx: AuthContext = Depends(require_permission("bookings")),
    db: Session = Depends(get_db),
):
    return {"booking": services.get_booking_detail(db, ctx.tenant_id, booking_id)}


@app.post("/api/bookings/{booking_id}/items")
def api_add_booking_item(
    booking_id: str,
    payload: BookingItemInput,
    ctx: AuthContext = Depends(require_permission("bookings")),
    db: Session = Depends(get_db),
):
    booking = services.add_item_to_booking(
        db, ctx.tenant_id, booking_id, payload.item_id, payload.quantity
    )
    return {"booking": booking}


@app.delete("/api/bookings/{booking_id}/items/{booking_item_id}")
def api_remove_booking_item(
    booking_id: str,
    booking_item_id: str,
    ctx: AuthContext = Depends(require_permission("bookings")),
    db: Session = Depends(get_db),
):
    booking = services.remove_item_from_booking(
        db, ctx.tenant_id, booking_id, booking_item_id
    )
    return {"booking": booking}


@app.post("/api/bookings/{booking_id}/cancel")
def api_cancel_booking(
    booking_id: str,
    ctx: AuthContext = Depends(require_permission("bookings")),
    db: Session = Depends(get_db),
):
    return {"booking": services.cancel_booking(db, ctx.tenant_id, booking_id)}


@app.post("/api/bookings/{booking_id}/payments")
def api_record_payment(
    booking_id: str,
    payload: PaymentCreate,
    ctx: AuthContext = Depends(require_permission("payments")),
    db: Session = Depends(get_db),
):
    return {
        "booking": services.record_payment(
            db, ctx.tenant_id, booking_id, payload.payment_amount, payload.full_payment
        )
    }


@app.post("/api/bookings/{booking_id}/discount")
def api_apply_discount(
    booking_id: str,
    payload: DiscountApply,
    ctx: AuthContext = Depends(require_permission("payments")),
    db: Session = Depends(get_db),
):
    return {
        "booking": services.apply_discount(
            db, ctx.tenant_id, booking_id, payload.additional_discount
        )
    }


@app.post("/api/bookings/{booking_id}/returns")
def api_record_return(
    booking_id: str,
    payload: ReturnCreate,
    ctx: AuthContext = Depends(require_permission("returns")),
    db: Session = Depends(get_db),
):
    return {
        "booking": services.record_return(
            db,
            ctx.tenant_id,
            booking_id,
            [item.model_dump() for item in payload.items],
        )
    }


@app.post("/api/bookings/{booking_id}/close")
def api_close_booking(
    booking_id: str,
    payload: CloseBookingInput,
    ctx: AuthContext = Depends(require_permission("returns")),
    db: Session = Depends(get_db),
):
    return {
        "booking": services.close_booking(
            db, ctx.tenant_id, booking_id, confirm_with_balance=payload.confirm_with_balance
        )
    }


@app.get("/api/availability/item/{item_id}")
def api_item_availability(
    item_id: str,
    start_date: date = Query(...),
    end_date: date = Query(...),
    ctx: AuthContext = Depends(require_any_permission("bookings", "calendar")),
    db: Session = Depends(get_db),
):
    return services.get_item_availability_detail(
        db, ctx.tenant_id, item_id, start_date, end_date
    )


@app.get("/api/availability/report")
def api_availability_report(
    start_date: date = Query(...),
    end_date: date = Query(...),
    only_available: bool = Query(default=False),
    ctx: AuthContext = Depends(require_permission("calendar")),
    db: Session = Depends(get_db),
):
    return {
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "items": services.get_availability_report(
            db, ctx.tenant_id, start_date, end_date, only_available=only_available
        ),
    }


@app.get("/api/calendar")
def api_calendar(
    year: int = Query(default=date.today().year),
    month: int = Query(default=date.today().month),
    item_id: Optional[str] = Query(default=None),
    ctx: AuthContext = Depends(require_permission("calendar")),
    db: Session = Depends(get_db),
):
    return services.get_calendar_month(
        db, ctx.tenant_id, year, month, item_id=item_id or None
    )
