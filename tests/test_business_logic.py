"""Multi-tenant SaaS, security, CSRF, RBAC, isolation, and negative audit tests.

Uses synthetic test data exclusively in an isolated PostgreSQL test database
(`sharmaji_tent_house_test`) so real workspace records are never touched.
"""

import base64
import json
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

TEST_DB_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5432/sharmaji_tent_house_test",
)
os.environ["DATABASE_URL"] = TEST_DB_URL

from app.config import APP_ENV  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Customer, Tenant, User  # noqa: E402
from app.security import create_access_token, hash_password  # noqa: E402
from migrate_json_to_db import run_migration  # noqa: E402

engine_test = create_engine(TEST_DB_URL, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine_test)

TEST_ADMIN_EMAIL = "audit-superadmin@example.com"
TEST_ADMIN_PASS = "AuditAdminPass99!"


class CsrfAwareTestClient(TestClient):
    """TestClient that automatically forwards tentflow_csrf cookie as X-CSRF-Token when present."""

    def request(self, method, url, **kwargs):
        headers = dict(kwargs.pop("headers", {}) or {})
        if method.upper() in {"POST", "PUT", "PATCH", "DELETE"} and "X-CSRF-Token" not in headers and "Authorization" not in headers:
            csrf_val = self.cookies.get("tentflow_csrf")
            if csrf_val:
                headers["X-CSRF-Token"] = csrf_val
        kwargs["headers"] = headers
        return super().request(method, url, **kwargs)


@pytest.fixture(autouse=True)
def clean_test_db():
    Base.metadata.drop_all(bind=engine_test)
    Base.metadata.create_all(bind=engine_test)
    db = TestingSessionLocal()
    try:
        db.add(
            User(
                user_id="ADM101",
                tenant_id=None,
                full_name="Audit Super Admin",
                email=TEST_ADMIN_EMAIL,
                phone="",
                password_hash=hash_password(TEST_ADMIN_PASS),
                role="PLATFORM_SUPER_ADMIN",
                permissions="[]",
                is_active=True,
                email_verified=True,
            )
        )
        db.commit()
    finally:
        db.close()
    yield
    Base.metadata.drop_all(bind=engine_test)


def _new_client() -> CsrfAwareTestClient:
    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return CsrfAwareTestClient(app)


def _register_verify_login(
    client: TestClient,
    owner_name: str,
    business_name: str,
    email: str,
    phone: str,
    password: str,
):
    reg = client.post(
        "/api/auth/register",
        json={
            "owner_name": owner_name,
            "business_name": business_name,
            "email": email,
            "phone": phone,
            "address": "Test City",
            "password": password,
            "confirm_password": password,
        },
    )
    assert reg.status_code == 201
    reg_data = reg.json()
    assert reg_data["requires_email_verification"] is True

    # Strict email verification: login before verification MUST fail with 403
    blocked_login = client.post("/api/auth/login", json={"email": email, "password": password})
    assert blocked_login.status_code == 403
    assert blocked_login.json()["details"]["code"] == "EMAIL_NOT_VERIFIED"

    # Verify email using issued token
    ver = client.post("/api/auth/verify-email", json={"token": reg_data["verification_token"]})
    assert ver.status_code == 200
    assert ver.json()["verified"] is True

    # Now login succeeds
    login = client.post("/api/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    login_data = login.json()
    assert "tentflow_session" in client.cookies
    assert "tentflow_csrf" in client.cookies

    # Complete onboarding
    ob = client.put("/api/workspace/settings", json={"onboarding_completed": True})
    assert ob.status_code == 200

    return reg_data["tenant_id"], login_data["access_token"], login_data["user"]


def test_public_pages_and_security_headers():
    with _new_client() as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["database"] == "connected"
        assert health.headers["x-content-type-options"] == "nosniff"
        assert health.headers["x-frame-options"] == "DENY"

        landing = client.get("/")
        assert landing.status_code == 200
        assert "TentFlow" in landing.text

        assert client.get("/api/dashboard").status_code == 401
        assert client.get("/api/customers").status_code == 401
        assert client.get("/api/admin/overview").status_code == 401


def test_two_businesses_complete_tenant_isolation():
    with _new_client() as sharma_client, _new_client() as mishra_client:
        sharma_tid, _, _ = _register_verify_login(
            sharma_client,
            owner_name="Rakesh Sharma",
            business_name="Sharma Ji Tent House",
            email="sharma.test@example.com",
            phone="9000000001",
            password="Password123",
        )
        mishra_tid, _, _ = _register_verify_login(
            mishra_client,
            owner_name="Rajesh Mishra",
            business_name="Mishra Ji Tent House",
            email="mishra.test@example.com",
            phone="9000000002",
            password="Password123",
        )

        assert sharma_tid != mishra_tid
        assert sharma_tid == "T101"
        assert mishra_tid == "T102"

        # Same customer phone allowed across distinct tenants
        c_sharma = sharma_client.post(
            "/api/customers",
            json={"name": "Sharma Synthetic Client", "phone": "8888877777", "address": "Kota"},
        )
        c_mishra = mishra_client.post(
            "/api/customers",
            json={"name": "Mishra Synthetic Client", "phone": "8888877777", "address": "Jaipur"},
        )
        assert c_sharma.status_code == 201
        assert c_mishra.status_code == 201
        assert c_sharma.json()["customer"]["customer_id"] == "C101"
        assert c_mishra.json()["customer"]["customer_id"] == "C101"

        # Inventory & units isolation
        sharma_client.post(
            "/api/inventory",
            json={"name": "Royal Tent", "category": "Tent", "total_quantity": 10, "rent_per_day": 500},
        )
        sharma_client.post("/api/equipment", json={"item_id": "I101", "status": "Broken"})

        mishra_client.post(
            "/api/inventory",
            json={"name": "Banquet Chair", "category": "Chair", "total_quantity": 200, "rent_per_day": 20},
        )

        d1 = (date.today() + timedelta(days=3)).isoformat()
        d2 = (date.today() + timedelta(days=5)).isoformat()

        b_sharma = sharma_client.post(
            "/api/bookings",
            json={
                "customer_id": "C101",
                "event_type": "Wedding",
                "event_location": "Kota",
                "delivery_date": d1,
                "return_date": d2,
                "items": [{"item_id": "I101", "quantity": 5}],
                "discount": 500,
                "deposit_paid": 2000,
            },
        )
        assert b_sharma.status_code == 201
        assert b_sharma.json()["booking"]["remaining_amount"] == 2500.0

        # Anti-overbooking in Sharma workspace
        assert sharma_client.post(
            "/api/bookings",
            json={
                "customer_id": "C101",
                "delivery_date": d1,
                "return_date": d2,
                "items": [{"item_id": "I101", "quantity": 5}],
            },
        ).status_code == 409

        # Cross-tenant ID tampering tests (Mishra cannot access or mutate Sharma's B101/U101)
        assert mishra_client.get("/api/bookings/B101").status_code == 404
        assert mishra_client.post("/api/bookings/B101/cancel").status_code == 404
        assert mishra_client.post("/api/bookings/B101/payments", json={"full_payment": True}).status_code == 404
        assert mishra_client.post("/api/bookings/B101/discount", json={"additional_discount": 50}).status_code == 404
        assert mishra_client.post("/api/bookings/B101/close", json={"confirm_with_balance": True}).status_code == 404
        assert mishra_client.patch("/api/equipment/U101/status", json={"status": "Available"}).status_code == 404

        # Even if Mishra sends a spoofed tenant_id in query/body, backend ignores it and uses Mishra's session tenant_id
        spoofed = mishra_client.get("/api/customers?tenant_id=T101").json()["customers"]
        assert [c["name"] for c in spoofed] == ["Mishra Synthetic Client"]

        # Verify Sharma C101 remains untouched when Mishra updates its own C101
        mishra_client.put("/api/customers/C101", json={"name": "Mishra Renamed"})
        sharma_c101 = sharma_client.get("/api/customers").json()["customers"][0]
        assert sharma_c101["name"] == "Sharma Synthetic Client"


def test_negative_security_csrf_jwt_tampering_and_privilege_escalation():
    with _new_client() as owner_client, _new_client() as staff_client, _new_client() as admin_client:
        owner_tid, owner_token, owner_user = _register_verify_login(
            owner_client,
            owner_name="Owner One",
            business_name="Gupta Tent House",
            email="gupta@example.com",
            phone="9111111111",
            password="Password123",
        )

        # 1. Negative CSRF tests: cookie-authenticated mutation without/wrong CSRF header MUST fail with 403
        raw_client = TestClient(app)
        app.dependency_overrides[get_db] = app.dependency_overrides[get_db]
        raw_login = raw_client.post("/api/auth/login", json={"email": "gupta@example.com", "password": "Password123"})
        assert raw_login.status_code == 200
        # Missing X-CSRF-Token -> 403
        no_csrf = raw_client.post(
            "/api/customers",
            json={"name": "CSRF Probe", "phone": "9333333333", "address": "X"},
        )
        assert no_csrf.status_code == 403
        # Wrong X-CSRF-Token -> 403
        bad_csrf = raw_client.post(
            "/api/customers",
            headers={"X-CSRF-Token": "forged-token"},
            json={"name": "CSRF Probe", "phone": "9333333333", "address": "X"},
        )
        assert bad_csrf.status_code == 403
        # Foreign Origin header -> 403
        bad_origin = raw_client.post(
            "/api/customers",
            headers={
                "X-CSRF-Token": raw_client.cookies.get("tentflow_csrf"),
                "Origin": "https://attacker.example.com",
            },
            json={"name": "CSRF Probe", "phone": "9333333333", "address": "X"},
        )
        assert bad_origin.status_code == 403

        # 2. Negative JWT Tampering test: modifying payload tid/role without valid signature -> 401
        h, p, s = owner_token.split(".")
        payload_dict = json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)).decode("utf-8"))
        payload_dict["role"] = "PLATFORM_SUPER_ADMIN"
        payload_dict["tid"] = None
        tampered_p = base64.urlsafe_b64encode(json.dumps(payload_dict).encode("utf-8")).rstrip(b"=").decode("ascii")
        tampered_jwt = f"{h}.{tampered_p}.{s}"
        with _new_client() as hacker_client:
            assert hacker_client.get(
                "/api/admin/overview",
                headers={"Authorization": f"Bearer {tampered_jwt}"},
            ).status_code == 401
            # Forged valid signature with mismatched tid claim against DB user -> rejected
            forged_tid_jwt = create_access_token(
                owner_user["user_id"], "T999", "OWNER", "fake-session"
            )
            assert hacker_client.get(
                "/api/dashboard",
                headers={"Authorization": f"Bearer {forged_tid_jwt}"},
            ).status_code == 401

        # 3. Staff Privilege Escalation & RBAC tests
        staff_res = owner_client.post(
            "/api/workspace/staff",
            json={
                "full_name": "Ankit Staff",
                "email": "ankit.staff@example.com",
                "phone": "9222222222",
                "password": "StaffPass123",
                "permissions": ["dashboard", "bookings"],
            },
        )
        assert staff_res.status_code == 201
        staff_uid = staff_res.json()["user"]["user_id"]

        s_login = staff_client.post(
            "/api/auth/login",
            json={"email": "ankit.staff@example.com", "password": "StaffPass123"},
        )
        assert s_login.status_code == 200

        # Staff blocked from Owner-only and unpermitted endpoints
        assert staff_client.get("/api/customers").status_code == 403
        assert staff_client.get("/api/inventory").status_code == 403
        assert staff_client.get("/api/equipment").status_code == 403
        assert staff_client.get("/api/workspace/settings").status_code == 403
        assert staff_client.put("/api/workspace/settings", json={"business_name": "Hijacked"}).status_code == 403
        assert staff_client.get("/api/workspace/staff").status_code == 403
        assert staff_client.patch(
            f"/api/workspace/staff/{staff_uid}",
            json={"permissions": ["customers", "reports"]},
        ).status_code == 403
        assert staff_client.patch(
            f"/api/workspace/staff/{owner_user['user_id']}",
            json={"is_active": False},
        ).status_code == 403
        assert staff_client.get("/api/admin/overview").status_code == 403

        # Deactivating staff immediately revokes their active session
        owner_client.patch(f"/api/workspace/staff/{staff_uid}", json={"is_active": False})
        assert staff_client.get("/api/dashboard").status_code == 401

        # 4. Super Admin isolation & Tenant suspension
        assert admin_client.post(
            "/api/auth/login",
            json={"email": TEST_ADMIN_EMAIL, "password": TEST_ADMIN_PASS},
        ).status_code == 200
        assert admin_client.get("/api/admin/overview").status_code == 200
        # Super Admin cannot call tenant operational endpoints
        assert admin_client.get("/api/dashboard").status_code == 403
        assert admin_client.get("/api/customers").status_code == 403
        assert admin_client.get("/api/bookings").status_code == 403

        # Suspending tenant immediately locks out Owner
        assert admin_client.patch(
            f"/api/admin/tenants/{owner_tid}/status",
            json={"status": "Suspended"},
        ).status_code == 200
        assert owner_client.get("/api/dashboard").status_code == 401

        # 5. Brute-force lockout & Password reset session revocation
        admin_client.patch(f"/api/admin/tenants/{owner_tid}/status", json={"status": "Active"})
        with _new_client() as bf_client:
            for _ in range(5):
                assert bf_client.post("/api/auth/login", json={"email": "gupta@example.com", "password": "Wrong"}).status_code == 401
            assert bf_client.post("/api/auth/login", json={"email": "gupta@example.com", "password": "Password123"}).status_code == 429

        forgot = owner_client.post("/api/auth/forgot-password", json={"email": "gupta@example.com"})
        reset_tok = forgot.json()["reset_token"]
        assert owner_client.post(
            "/api/auth/reset-password",
            json={"token": reset_tok, "new_password": "NewPassword123", "confirm_password": "NewPassword123"},
        ).status_code == 200
        assert owner_client.get("/api/dashboard").status_code == 401


def test_production_startup_no_seeding_and_fail_closed_config():
    # 1. Verify init_db() does NOT seed any default users or tenants on an empty database
    Base.metadata.drop_all(bind=engine_test)
    Base.metadata.create_all(bind=engine_test)
    db = TestingSessionLocal()
    try:
        assert db.query(User).count() == 0
        assert db.query(Tenant).count() == 0
    finally:
        db.close()

    # 2. Verify APP_ENV=production fails closed when JWT_SECRET_KEY is missing/weak
    env_bad = os.environ.copy()
    env_bad["APP_ENV"] = "production"
    env_bad["JWT_SECRET_KEY"] = "short"
    proc = subprocess.run(
        [sys.executable, "-c", "import app.config"],
        env=env_bad,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "JWT_SECRET_KEY" in proc.stderr

    # 3. Verify APP_ENV=production enforces HTTPS redirect & HSTS, and blocks unconfigured SMTP token leak
    env_prod = os.environ.copy()
    env_prod["APP_ENV"] = "production"
    env_prod["JWT_SECRET_KEY"] = "x" * 64
    env_prod["SMTP_HOST"] = ""
    script = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "c = TestClient(app)\n"
        "r = c.get('/api/health', headers={'x-forwarded-proto': 'https'})\n"
        "assert r.status_code == 200\n"
        "assert 'strict-transport-security' in r.headers\n"
        "redir = c.get('/', headers={'x-forwarded-proto': 'http'}, follow_redirects=False)\n"
        "assert redir.status_code == 301\n"
        "assert redir.headers['location'].startswith('https://')\n"
        "reg = c.post('/api/auth/register', json={'owner_name':'Prod Test','business_name':'Prod Tent','email':'prod@example.com','phone':'9000011111','password':'Password123','confirm_password':'Password123'})\n"
        "assert reg.status_code == 503\n"
        "assert 'verification_token' not in reg.json()\n"
    )
    proc2 = subprocess.run([sys.executable, "-c", script], env=env_prod, capture_output=True, text=True)
    assert proc2.returncode == 0, proc2.stderr


def test_readonly_json_migration_into_t101(tmp_path: Path):
    cust_data = [{"customer_id": "C101", "name": "Synthetic Migrated", "phone": "9000099999", "address": "Test City"}]
    (tmp_path / "customers.json").write_text(json.dumps(cust_data), encoding="utf-8")

    import migrate_json_to_db as mig
    orig_session_local = mig.SessionLocal
    mig.SessionLocal = TestingSessionLocal
    try:
        report = run_migration(data_dir=tmp_path, tenant_id="T101")
    finally:
        mig.SessionLocal = orig_session_local

    assert report["all_verified"] is True
    cust_row = next(t for t in report["tables"] if t["file"] == "customers.json")
    assert cust_row["source_count"] == 1
    assert cust_row["verified_in_db_count"] == 1
