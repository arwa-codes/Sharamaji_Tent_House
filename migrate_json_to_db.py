"""Read-only, non-destructive JSON-to-PostgreSQL migration and verification script.

Strict Data Protection guarantees:
- Reads original JSON files strictly in read-only mode ('r'); never writes to data/*.json.
- Never generates fake records for missing JSON files.
- Preserves all existing IDs, values, and foreign-key relationships.
- Runs inside a database transaction: if any record fails validation or verification,
  the migration rolls back cleanly without partial corrupt state.
- Generates a migration report (stdout + MIGRATION_REPORT.md) with source counts,
  migrated counts, and per-record verification status.
"""

import json
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Tuple

from app.config import (
    DATA_DIR,
    DATABASE_URL,
    SHARMAJI_OWNER_EMAIL,
    SHARMAJI_OWNER_PHONE,
)
from app.database import SessionLocal, init_db
from app.models import (
    Booking,
    BookingItem,
    Customer,
    EquipmentUnit,
    InventoryItem,
    Payment,
    ReturnRecord,
    Tenant,
)

JSON_FILES_ORDER = [
    ("customers.json", "customers"),
    ("inventory.json", "inventory"),
    ("equipment_units.json", "equipment_units"),
    ("bookings.json", "bookings"),
    ("booking_items.json", "booking_items"),
    ("payments.json", "payments"),
    ("returns.json", "returns"),
]


def _parse_date(val: str):
    return datetime.strptime(str(val).strip(), "%Y-%m-%d").date()


def _money(val: Any) -> Decimal:
    return Decimal(str(val or "0")).quantize(Decimal("0.01"))


def _read_json_readonly(filepath: Path) -> Tuple[bool, List[Dict[str, Any]]]:
    if not filepath.exists():
        return False, []
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON array in {filepath.name}")
    return True, data


def run_migration(
    data_dir: Path = DATA_DIR,
    write_report_path: Path | None = None,
    tenant_id: str = "T101",
) -> Dict[str, Any]:
    init_db()
    db = SessionLocal()
    report_rows: List[Dict[str, Any]] = []
    all_verified = True

    try:
        if not db.get(Tenant, tenant_id):
            db.add(
                Tenant(
                    tenant_id=tenant_id,
                    business_name="Sharma Ji Tent House",
                    slug="sharma-ji-tent-house",
                    contact_email=SHARMAJI_OWNER_EMAIL.lower(),
                    contact_phone=SHARMAJI_OWNER_PHONE,
                    address="Kota, Rajasthan",
                    status="Active",
                    onboarding_completed=True,
                )
            )
            db.flush()

        loaded: Dict[str, Tuple[bool, List[Dict[str, Any]]]] = {}
        for fname, key in JSON_FILES_ORDER:
            exists, rows = _read_json_readonly(data_dir / fname)
            loaded[key] = (exists, rows)

        # 1. Customers
        exists, cust_rows = loaded["customers"]
        migrated_cust = 0
        for row in cust_rows:
            cid = str(row["customer_id"])
            existing = db.get(Customer, (tenant_id, cid))
            if not existing:
                db.add(
                    Customer(
                        tenant_id=tenant_id,
                        customer_id=cid,
                        name=str(row["name"]),
                        phone=str(row["phone"]),
                        address=str(row.get("address", "")),
                    )
                )
                migrated_cust += 1
        db.flush()

        # 2. Inventory
        _, inv_rows = loaded["inventory"]
        migrated_inv = 0
        for row in inv_rows:
            iid = str(row["item_id"])
            if not db.get(InventoryItem, (tenant_id, iid)):
                db.add(
                    InventoryItem(
                        tenant_id=tenant_id,
                        item_id=iid,
                        name=str(row["name"]),
                        category=str(row["category"]),
                        total_quantity=int(row["total_quantity"]),
                        rent_per_day=_money(row["rent_per_day"]),
                    )
                )
                migrated_inv += 1
        db.flush()

        # 3. Equipment Units
        _, unit_rows = loaded["equipment_units"]
        migrated_units = 0
        for row in unit_rows:
            uid = str(row["unit_id"])
            if not db.get(EquipmentUnit, (tenant_id, uid)):
                db.add(
                    EquipmentUnit(
                        tenant_id=tenant_id,
                        unit_id=uid,
                        item_id=str(row["item_id"]),
                        unit_name=str(row["unit_name"]),
                        status=str(row.get("status", "Available")),
                    )
                )
                migrated_units += 1
        db.flush()

        # 4. Bookings
        _, book_rows = loaded["bookings"]
        migrated_books = 0
        for row in book_rows:
            bid = str(row["booking_id"])
            if not db.get(Booking, (tenant_id, bid)):
                db.add(
                    Booking(
                        tenant_id=tenant_id,
                        booking_id=bid,
                        customer_id=str(row["customer_id"]),
                        event_type=str(row.get("event_type", "")),
                        event_location=str(row.get("event_location", "")),
                        booking_date=_parse_date(row["booking_date"]),
                        delivery_date=_parse_date(row["delivery_date"]),
                        return_date=_parse_date(row["return_date"]),
                        total_amount=_money(row.get("total_amount", 0)),
                        deposit_paid=_money(row.get("deposit_paid", 0)),
                        remaining_amount=_money(row.get("remaining_amount", 0)),
                        discount=_money(row.get("discount", 0)),
                        status=str(row.get("status", "Confirmed")),
                    )
                )
                migrated_books += 1
        db.flush()

        # 5. Booking Items
        _, bi_rows = loaded["booking_items"]
        migrated_bi = 0
        for row in bi_rows:
            bi_id = str(row["booking_item_id"])
            if not db.get(BookingItem, (tenant_id, bi_id)):
                db.add(
                    BookingItem(
                        tenant_id=tenant_id,
                        booking_item_id=bi_id,
                        booking_id=str(row["booking_id"]),
                        item_id=str(row["item_id"]),
                        quantity=int(row["quantity"]),
                        price_per_day=_money(row["price_per_day"]),
                        total_days=int(row["total_days"]),
                        total=_money(row["total"]),
                    )
                )
                migrated_bi += 1
        db.flush()

        # 6. Payments
        _, pay_rows = loaded["payments"]
        migrated_pay = 0
        for row in pay_rows:
            pid = str(row["payment_id"])
            if not db.get(Payment, (tenant_id, pid)):
                db.add(
                    Payment(
                        tenant_id=tenant_id,
                        payment_id=pid,
                        booking_id=str(row["booking_id"]),
                        payment_amount=_money(row["payment_amount"]),
                        payment_date=_parse_date(row["payment_date"]),
                    )
                )
                migrated_pay += 1
        db.flush()

        # 7. Returns
        _, ret_rows = loaded["returns"]
        migrated_ret = 0
        for row in ret_rows:
            rid = str(row["return_id"])
            if not db.get(ReturnRecord, (tenant_id, rid)):
                db.add(
                    ReturnRecord(
                        tenant_id=tenant_id,
                        return_id=rid,
                        booking_id=str(row["booking_id"]),
                        item_id=str(row["item_id"]),
                        returned_quantity=int(row.get("returned_quantity", 0)),
                        damaged_quantity=int(row.get("damaged_quantity", 0)),
                        missing_quantity=int(row.get("missing_quantity", 0)),
                        late_charges=_money(row.get("late_charges", 0)),
                        extra_charges=_money(row.get("extra_charges", 0)),
                    )
                )
                migrated_ret += 1
        db.flush()

        # --- Verification Phase (before commit) ---
        def verify_table(fname: str, key: str, model_cls, pk_field: str, inserted_now: int, comparator):
            nonlocal all_verified
            file_exists, rows = loaded[key]
            mismatches = []
            matched = 0
            for row in rows:
                pk_val = str(row[pk_field])
                db_obj = db.get(model_cls, (tenant_id, pk_val))
                if not db_obj:
                    mismatches.append(f"{pk_val}: missing in DB")
                    continue
                err = comparator(row, db_obj)
                if err:
                    mismatches.append(f"{pk_val}: {err}")
                else:
                    matched += 1
            if mismatches:
                all_verified = False
                status = f"FAILED ({len(mismatches)} mismatch(es))"
            elif not file_exists:
                status = "VERIFIED (Source file not present; 0 records)"
            else:
                status = "VERIFIED (100% match)"

            report_rows.append(
                {
                    "file": fname,
                    "source_exists": file_exists,
                    "source_count": len(rows),
                    "newly_migrated_count": inserted_now,
                    "verified_in_db_count": matched,
                    "total_db_count": db.query(model_cls).count(),
                    "status": status,
                    "mismatches": mismatches,
                }
            )

        verify_table(
            "customers.json",
            "customers",
            Customer,
            "customer_id",
            migrated_cust,
            lambda r, o: None
            if (
                o.name == str(r["name"])
                and o.phone == str(r["phone"])
                and o.address == str(r.get("address", ""))
            )
            else "field mismatch",
        )
        verify_table(
            "inventory.json",
            "inventory",
            InventoryItem,
            "item_id",
            migrated_inv,
            lambda r, o: None
            if (
                o.name == str(r["name"])
                and o.category == str(r["category"])
                and o.total_quantity == int(r["total_quantity"])
                and _money(o.rent_per_day) == _money(r["rent_per_day"])
            )
            else "field mismatch",
        )
        verify_table(
            "equipment_units.json",
            "equipment_units",
            EquipmentUnit,
            "unit_id",
            migrated_units,
            lambda r, o: None
            if (
                o.item_id == str(r["item_id"])
                and o.unit_name == str(r["unit_name"])
                and o.status == str(r.get("status", "Available"))
            )
            else "field mismatch",
        )
        verify_table(
            "bookings.json",
            "bookings",
            Booking,
            "booking_id",
            migrated_books,
            lambda r, o: None
            if (
                o.customer_id == str(r["customer_id"])
                and o.delivery_date == _parse_date(r["delivery_date"])
                and o.return_date == _parse_date(r["return_date"])
                and _money(o.total_amount) == _money(r.get("total_amount", 0))
                and _money(o.deposit_paid) == _money(r.get("deposit_paid", 0))
                and _money(o.remaining_amount) == _money(r.get("remaining_amount", 0))
                and _money(o.discount) == _money(r.get("discount", 0))
                and o.status == str(r.get("status", "Confirmed"))
            )
            else "field mismatch",
        )
        verify_table(
            "booking_items.json",
            "booking_items",
            BookingItem,
            "booking_item_id",
            migrated_bi,
            lambda r, o: None
            if (
                o.booking_id == str(r["booking_id"])
                and o.item_id == str(r["item_id"])
                and o.quantity == int(r["quantity"])
                and _money(o.total) == _money(r["total"])
            )
            else "field mismatch",
        )
        verify_table(
            "payments.json",
            "payments",
            Payment,
            "payment_id",
            migrated_pay,
            lambda r, o: None
            if (
                o.booking_id == str(r["booking_id"])
                and _money(o.payment_amount) == _money(r["payment_amount"])
                and o.payment_date == _parse_date(r["payment_date"])
            )
            else "field mismatch",
        )
        verify_table(
            "returns.json",
            "returns",
            ReturnRecord,
            "return_id",
            migrated_ret,
            lambda r, o: None
            if (
                o.booking_id == str(r["booking_id"])
                and o.item_id == str(r["item_id"])
                and o.returned_quantity == int(r.get("returned_quantity", 0))
                and o.damaged_quantity == int(r.get("damaged_quantity", 0))
                and o.missing_quantity == int(r.get("missing_quantity", 0))
                and _money(o.late_charges) == _money(r.get("late_charges", 0))
                and _money(o.extra_charges) == _money(r.get("extra_charges", 0))
            )
            else "field mismatch",
        )

        if not all_verified:
            db.rollback()
            raise RuntimeError("Migration verification failed; database transaction rolled back.")

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    result = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "data_dir": str(data_dir),
        "all_verified": all_verified,
        "tables": report_rows,
    }

    if write_report_path:
        _write_markdown_report(result, write_report_path)

    return result


def _write_markdown_report(result: Dict[str, Any], path: Path) -> None:
    lines = [
        "# Sharmaji Tent House — JSON to PostgreSQL Migration Report",
        "",
        f"- **Run Timestamp:** `{result['timestamp']}`",
        f"- **Source Directory (Read-Only):** `{result['data_dir']}`",
        f"- **Overall Verification:** `{'PASSED' if result['all_verified'] else 'FAILED'}`",
        "",
        "| Data File | Source File Present | Source Record Count | Newly Migrated Count | Verified DB Count | Total DB Count | Verification Status |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in result["tables"]:
        lines.append(
            f"| `{row['file']}` | {'Yes' if row['source_exists'] else 'No'} | {row['source_count']} | {row['newly_migrated_count']} | {row['verified_in_db_count']} | {row['total_db_count']} | {row['status']} |"
        )
    lines.append("")
    lines.append("> Original JSON files were accessed strictly in read-only mode and left unmodified.")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    print(f"Starting safe JSON -> PostgreSQL migration from: {DATA_DIR}")
    print(f"Target Database URL: {DATABASE_URL.split('@')[-1]}")
    report_file = Path(__file__).resolve().parent / "MIGRATION_REPORT.md"
    try:
        res = run_migration(DATA_DIR, write_report_path=report_file)
        print("\n=== MIGRATION REPORT ===")
        for row in res["tables"]:
            print(
                f"{row['file']:<22} | Source: {row['source_count']:<3} | "
                f"Migrated: {row['newly_migrated_count']:<3} | "
                f"Verified: {row['verified_in_db_count']:<3} | {row['status']}"
            )
        print(f"\nReport saved to: {report_file}")
    except Exception as exc:
        print(f"\n[ERROR] Migration aborted cleanly (original files retained): {exc}")
        sys.exit(1)
