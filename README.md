# TentFlow · Universal Multi-Tenant Tent House Management SaaS

A production-ready, multi-tenant **Tent House Management SaaS** built with **FastAPI, SQLAlchemy, PostgreSQL, and Cherry Cola Dark Mode UI**, preserving 100% of the original **Sharmaji Tent House** business logic (`main.py` CLI fallback retained).

## Multi-Tenant SaaS Architecture

- **Tenant Isolation (`tenant_id`):** Every workspace (`tenants` table: `T101`, `T102`, ...) owns isolated records across `customers`, `inventory`, `equipment_units`, `bookings`, `booking_items`, `payments`, and `returns` enforced by composite `(tenant_id, <id>)` primary keys, composite foreign keys, and session-derived backend query scoping.
- **Authentication & Security:**
  - Business registration with automatic workspace provisioning (`OWNER` role).
  - Strict email verification required before first login (`auth_tokens`).
  - Salted `scrypt` password hashing, signed `HttpOnly` JWT sessions (`auth_sessions`) with immediate revocation on logout/password reset, and brute-force login lockout (`MAX_FAILED_LOGINS`).
- **Role-Based Access Control (RBAC):**
  - `OWNER`: Full workspace access, Business Settings, and Staff Management.
  - `STAFF`: Individual logins scoped to their assigned workspace and granular permissions.
  - `PLATFORM_SUPER_ADMIN`: Separate `/admin` console showing platform health and workspace metadata/status without mixing or exposing private tenant records.

## Preserved Business Logic

- Customer management, 10-digit phone validation (unique per tenant), active-booking deletion guard.
- Inventory & equipment unit tracking (`Available`, `Maintenance`, `Broken`).
- Day-by-day availability calculations, anti-overbooking conflict detection, deposits, discounts, partial/full payments, returns, late/extra charges, missing-item closure blocks, and revenue reports.

## Local Setup & Migration

1. **Configure `.env`** (copy from `.env.example` and set `DATABASE_URL`, `JWT_SECRET_KEY`, and initial seed credentials).
2. **Install Dependencies:** `pip install -r requirements.txt`
3. **Migrate Existing Single-Tenant Data Safely (if upgrading from single-tenant DB):**
   ```bash
   python migrate_to_multitenant.py
   ```
   Assigns all existing Sharmaji Tent House records to dedicated workspace `T101` and writes `MULTITENANT_MIGRATION_REPORT.md`.
4. **Start the SaaS Platform:**
   ```bash
   uvicorn app.main:app --reload --port 8000
   ```
5. **Run Multi-Tenant Isolation & RBAC Tests:**
   ```bash
   pytest -v
   ```
6. **CLI Fallback:**
   ```bash
   python main.py
   ```

## Render Deployment

- Configured via `render.yaml` (`tentflow-db` PostgreSQL + `tentflow` FastAPI web service, `JWT_SECRET_KEY` auto-generated, `/api/health` check).
- Never commit `.env`, `venv/`, `*.sql`, or `data/*.json` to GitHub.
