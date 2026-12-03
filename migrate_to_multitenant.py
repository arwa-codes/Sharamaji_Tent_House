"""Non-destructive, transactional migration from single-tenant to multi-tenant PostgreSQL schema.

Protects all existing Sharmaji Tent House records:
- Assigns every existing record to dedicated workspace T101 ('Sharma Ji Tent House').
- Preserves all existing IDs, values, and relationships.
- Verifies pre- and post-migration counts, IDs, and financial totals before committing.
- Generates MULTITENANT_MIGRATION_REPORT.md.
"""

import json
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List

from sqlalchemy import inspect, text

from app.config import (
    ALL_STAFF_PERMISSIONS,
    DATABASE_URL,
    SHARMAJI_OWNER_EMAIL,
    SHARMAJI_OWNER_NAME,
    SHARMAJI_OWNER_PASSWORD,
    SHARMAJI_OWNER_PHONE,
    SUPER_ADMIN_EMAIL,
    SUPER_ADMIN_NAME,
    SUPER_ADMIN_PASSWORD,
)
from app.database import engine
from app.models import AuthSession, AuthToken, Tenant, User
from app.security import hash_password

BUSINESS_TABLES = [
    ("customers", "customer_id"),
    ("inventory", "item_id"),
    ("equipment_units", "unit_id"),
    ("bookings", "booking_id"),
    ("booking_items", "booking_item_id"),
    ("payments", "payment_id"),
    ("returns", "return_id"),
]


def _snapshot_table(conn, table_name: str, pk_col: str) -> Dict[str, Any]:
    rows = conn.execute(text(f"SELECT {pk_col} FROM {table_name} ORDER BY {pk_col}")).fetchall()
    ids = [str(r[0]) for r in rows]
    extra: Dict[str, Any] = {}
    if table_name == "bookings":
        sums = conn.execute(
            text(
                "SELECT COALESCE(SUM(total_amount),0), COALESCE(SUM(deposit_paid),0), "
                "COALESCE(SUM(remaining_amount),0), COALESCE(SUM(discount),0) FROM bookings"
            )
        ).fetchone()
        extra["sums"] = [str(Decimal(str(x)).quantize(Decimal("0.01"))) for x in sums]
    elif table_name == "payments":
        sums = conn.execute(
            text("SELECT COALESCE(SUM(payment_amount),0) FROM payments")
        ).fetchone()
        extra["sums"] = [str(Decimal(str(sums[0])).quantize(Decimal("0.01")))]
    return {"count": len(ids), "ids": ids, **extra}


def run_multitenant_migration(report_path: Path | None = None) -> Dict[str, Any]:
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())

    with engine.begin() as conn:
        # Ensure new auth/tenant tables exist
        for tbl in [Tenant.__table__, User.__table__, AuthToken.__table__, AuthSession.__table__]:
            tbl.create(bind=conn, checkfirst=True)

        # Ensure T101 Sharma Ji Tent House workspace exists
        t101 = conn.execute(
            text("SELECT tenant_id FROM tenants WHERE tenant_id = 'T101'")
        ).fetchone()
        if not t101:
            conn.execute(
                text(
                    "INSERT INTO tenants (tenant_id, business_name, slug, owner_id, contact_email, contact_phone, address, status, onboarding_completed, created_at) "
                    "VALUES (:tid, :bname, :slug, :oid, :email, :phone, :addr, 'Active', true, NOW())"
                ),
                {
                    "tid": "T101",
                    "bname": "Sharma Ji Tent House",
                    "slug": "sharma-ji-tent-house",
                    "oid": "USR101",
                    "email": SHARMAJI_OWNER_EMAIL.lower(),
                    "phone": SHARMAJI_OWNER_PHONE,
                    "addr": "Kota, Rajasthan",
                },
            )

        # Ensure USR101 Owner for T101 exists
        usr101 = conn.execute(
            text("SELECT user_id FROM users WHERE user_id = 'USR101'")
        ).fetchone()
        if not usr101:
            if not SHARMAJI_OWNER_EMAIL or not SHARMAJI_OWNER_PASSWORD:
                raise RuntimeError(
                    "SHARMAJI_OWNER_EMAIL and SHARMAJI_OWNER_PASSWORD must be set in .env before creating USR101."
                )
            conn.execute(
                text(
                    "INSERT INTO users (user_id, tenant_id, full_name, email, phone, password_hash, role, permissions, is_active, email_verified, failed_login_attempts, created_at) "
                    "VALUES ('USR101', 'T101', :fname, :email, :phone, :phash, 'OWNER', :perms, true, true, 0, NOW())"
                ),
                {
                    "fname": SHARMAJI_OWNER_NAME,
                    "email": SHARMAJI_OWNER_EMAIL.lower(),
                    "phone": SHARMAJI_OWNER_PHONE,
                    "phash": hash_password(SHARMAJI_OWNER_PASSWORD),
                    "perms": json.dumps(ALL_STAFF_PERMISSIONS),
                },
            )

        # Ensure ADM101 Platform Super Admin exists (tenant_id = NULL)
        adm101 = conn.execute(
            text("SELECT user_id FROM users WHERE user_id = 'ADM101'")
        ).fetchone()
        if not adm101:
            if not SUPER_ADMIN_EMAIL or not SUPER_ADMIN_PASSWORD:
                raise RuntimeError(
                    "SUPER_ADMIN_EMAIL and SUPER_ADMIN_PASSWORD must be set in .env before creating ADM101."
                )
            conn.execute(
                text(
                    "INSERT INTO users (user_id, tenant_id, full_name, email, phone, password_hash, role, permissions, is_active, email_verified, failed_login_attempts, created_at) "
                    "VALUES ('ADM101', NULL, :fname, :email, '', :phash, 'PLATFORM_SUPER_ADMIN', '[]', true, true, 0, NOW())"
                ),
                {
                    "fname": SUPER_ADMIN_NAME,
                    "email": SUPER_ADMIN_EMAIL.lower(),
                    "phash": hash_password(SUPER_ADMIN_PASSWORD),
                },
            )

        # Check whether business tables already have tenant_id
        cust_cols = {c["name"] for c in inspector.get_columns("customers")} if "customers" in existing_tables else set()
        already_migrated = "tenant_id" in cust_cols

        pre_snapshots: Dict[str, Dict[str, Any]] = {}
        for tbl_name, pk_col in BUSINESS_TABLES:
            pre_snapshots[tbl_name] = _snapshot_table(conn, tbl_name, pk_col)

        if not already_migrated:
            # 1. Drop old single-column foreign keys & constraints
            ddl_drops = [
                "ALTER TABLE equipment_units DROP CONSTRAINT IF EXISTS equipment_units_item_id_fkey",
                "ALTER TABLE bookings DROP CONSTRAINT IF EXISTS bookings_customer_id_fkey",
                "ALTER TABLE booking_items DROP CONSTRAINT IF EXISTS booking_items_item_id_fkey",
                "ALTER TABLE booking_items DROP CONSTRAINT IF EXISTS booking_items_booking_id_fkey",
                "ALTER TABLE payments DROP CONSTRAINT IF EXISTS payments_booking_id_fkey",
                "ALTER TABLE returns DROP CONSTRAINT IF EXISTS returns_booking_id_fkey",
                "ALTER TABLE returns DROP CONSTRAINT IF EXISTS returns_item_id_fkey",
                "DROP INDEX IF EXISTS ix_customers_phone",
                "ALTER TABLE returns DROP CONSTRAINT IF EXISTS returns_pkey",
                "ALTER TABLE payments DROP CONSTRAINT IF EXISTS payments_pkey",
                "ALTER TABLE booking_items DROP CONSTRAINT IF EXISTS booking_items_pkey",
                "ALTER TABLE bookings DROP CONSTRAINT IF EXISTS bookings_pkey",
                "ALTER TABLE equipment_units DROP CONSTRAINT IF EXISTS equipment_units_pkey",
                "ALTER TABLE inventory DROP CONSTRAINT IF EXISTS inventory_pkey",
                "ALTER TABLE customers DROP CONSTRAINT IF EXISTS customers_pkey",
            ]
            for stmt in ddl_drops:
                conn.execute(text(stmt))

            # 2. Add tenant_id, backfill existing records to 'T101', enforce NOT NULL
            for tbl_name, _ in BUSINESS_TABLES:
                conn.execute(text(f"ALTER TABLE {tbl_name} ADD COLUMN IF NOT EXISTS tenant_id VARCHAR(32)"))
                conn.execute(text(f"UPDATE {tbl_name} SET tenant_id = 'T101' WHERE tenant_id IS NULL"))
                conn.execute(text(f"ALTER TABLE {tbl_name} ALTER COLUMN tenant_id SET NOT NULL"))

            # 3. Add composite primary keys, tenant-scoped unique constraints, composite FKs, and indexes
            ddl_adds = [
                "ALTER TABLE customers ADD CONSTRAINT customers_pkey PRIMARY KEY (tenant_id, customer_id)",
                "ALTER TABLE customers ADD CONSTRAINT uq_customers_tenant_phone UNIQUE (tenant_id, phone)",
                "ALTER TABLE customers ADD CONSTRAINT fk_customers_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE",
                "CREATE INDEX IF NOT EXISTS ix_customers_tenant_id ON customers (tenant_id)",

                "ALTER TABLE inventory ADD CONSTRAINT inventory_pkey PRIMARY KEY (tenant_id, item_id)",
                "ALTER TABLE inventory ADD CONSTRAINT fk_inventory_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE",
                "CREATE INDEX IF NOT EXISTS ix_inventory_tenant_id ON inventory (tenant_id)",

                "ALTER TABLE equipment_units ADD CONSTRAINT equipment_units_pkey PRIMARY KEY (tenant_id, unit_id)",
                "ALTER TABLE equipment_units ADD CONSTRAINT fk_units_tenant_item FOREIGN KEY (tenant_id, item_id) REFERENCES inventory(tenant_id, item_id) ON DELETE RESTRICT",
                "CREATE INDEX IF NOT EXISTS ix_equipment_units_tenant_item ON equipment_units (tenant_id, item_id)",

                "ALTER TABLE bookings ADD CONSTRAINT bookings_pkey PRIMARY KEY (tenant_id, booking_id)",
                "ALTER TABLE bookings ADD CONSTRAINT fk_bookings_tenant_customer FOREIGN KEY (tenant_id, customer_id) REFERENCES customers(tenant_id, customer_id) ON DELETE RESTRICT",
                "CREATE INDEX IF NOT EXISTS ix_bookings_tenant_dates ON bookings (tenant_id, delivery_date, return_date)",
                "CREATE INDEX IF NOT EXISTS ix_bookings_tenant_customer ON bookings (tenant_id, customer_id)",

                "ALTER TABLE booking_items ADD CONSTRAINT booking_items_pkey PRIMARY KEY (tenant_id, booking_item_id)",
                "ALTER TABLE booking_items ADD CONSTRAINT fk_bi_tenant_booking FOREIGN KEY (tenant_id, booking_id) REFERENCES bookings(tenant_id, booking_id) ON DELETE CASCADE",
                "ALTER TABLE booking_items ADD CONSTRAINT fk_bi_tenant_item FOREIGN KEY (tenant_id, item_id) REFERENCES inventory(tenant_id, item_id) ON DELETE RESTRICT",
                "CREATE INDEX IF NOT EXISTS ix_bi_tenant_booking ON booking_items (tenant_id, booking_id)",
                "CREATE INDEX IF NOT EXISTS ix_bi_tenant_item ON booking_items (tenant_id, item_id)",

                "ALTER TABLE payments ADD CONSTRAINT payments_pkey PRIMARY KEY (tenant_id, payment_id)",
                "ALTER TABLE payments ADD CONSTRAINT fk_payments_tenant_booking FOREIGN KEY (tenant_id, booking_id) REFERENCES bookings(tenant_id, booking_id) ON DELETE CASCADE",
                "CREATE INDEX IF NOT EXISTS ix_payments_tenant_booking ON payments (tenant_id, booking_id)",

                "ALTER TABLE returns ADD CONSTRAINT returns_pkey PRIMARY KEY (tenant_id, return_id)",
                "ALTER TABLE returns ADD CONSTRAINT fk_returns_tenant_booking FOREIGN KEY (tenant_id, booking_id) REFERENCES bookings(tenant_id, booking_id) ON DELETE CASCADE",
                "ALTER TABLE returns ADD CONSTRAINT fk_returns_tenant_item FOREIGN KEY (tenant_id, item_id) REFERENCES inventory(tenant_id, item_id) ON DELETE RESTRICT",
                "CREATE INDEX IF NOT EXISTS ix_returns_tenant_booking ON returns (tenant_id, booking_id)",
                "CREATE INDEX IF NOT EXISTS ix_returns_tenant_item ON returns (tenant_id, item_id)",
            ]
            for stmt in ddl_adds:
                conn.execute(text(stmt))

        # 4. Post-migration verification before transaction commits
        report_rows: List[Dict[str, Any]] = []
        all_verified = True
        for tbl_name, pk_col in BUSINESS_TABLES:
            post = _snapshot_table(conn, tbl_name, pk_col)
            t101_count = conn.execute(
                text(f"SELECT COUNT(*) FROM {tbl_name} WHERE tenant_id = 'T101'")
            ).scalar()
            pre = pre_snapshots[tbl_name]
            match = (
                post["count"] == pre["count"]
                and post["ids"] == pre["ids"]
                and post.get("sums") == pre.get("sums")
                and (already_migrated or t101_count == pre["count"])
            )
            if not match:
                all_verified = False
            report_rows.append(
                {
                    "table": tbl_name,
                    "pre_count": pre["count"],
                    "post_count": post["count"],
                    "t101_count": int(t101_count or 0),
                    "ids": post["ids"],
                    "status": "VERIFIED (100% match)" if match else "FAILED",
                }
            )

        if not all_verified:
            raise RuntimeError("Post-migration verification failed; rolled back transaction.")

    result = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "already_migrated": already_migrated,
        "workspace_id": "T101",
        "workspace_name": "Sharma Ji Tent House",
        "all_verified": all_verified,
        "tables": report_rows,
    }

    if report_path:
        _write_report(result, report_path)

    return result


def _write_report(result: Dict[str, Any], path: Path) -> None:
    lines = [
        "# Multi-Tenant Migration Verification Report",
        "",
        f"- **Timestamp:** `{result['timestamp']}`",
        f"- **Target Workspace:** `{result['workspace_id']}` ({result['workspace_name']})",
        f"- **Overall Status:** `{'PASSED' if result['all_verified'] else 'FAILED'}`",
        "",
        "| Table | Pre-Migration Count | Post-Migration Count | Assigned to `T101` | Preserved IDs | Verification |",
        "| --- | ---: | ---: | ---: | --- | --- |",
    ]
    for r in result["tables"]:
        ids_str = ", ".join(r["ids"]) if r["ids"] else "—"
        lines.append(
            f"| `{r['table']}` | {r['pre_count']} | {r['post_count']} | {r['t101_count']} | {ids_str} | {r['status']} |"
        )
    lines.append("")
    lines.append(
        "> All existing Sharmaji Tent House records were preserved intact inside dedicated workspace `T101` (`Sharma Ji Tent House`)."
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    print(f"Running multi-tenant migration on: {DATABASE_URL.split('@')[-1]}")
    report_file = Path(__file__).resolve().parent / "MULTITENANT_MIGRATION_REPORT.md"
    try:
        res = run_multitenant_migration(report_path=report_file)
        for row in res["tables"]:
            print(
                f"{row['table']:<16} | Pre: {row['pre_count']:<3} | Post: {row['post_count']:<3} | "
                f"T101: {row['t101_count']:<3} | {row['status']}"
            )
        print(f"\nReport saved to: {report_file}")
    except Exception as exc:
        print(f"\n[ERROR] Migration rolled back cleanly: {exc}")
        sys.exit(1)
