"""Tenant-scoped core business logic preserving all rules from main.py on PostgreSQL."""

import calendar as py_calendar
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import VALID_UNIT_STATUSES
from app.models import (
    Booking,
    BookingItem,
    Customer,
    EquipmentUnit,
    InventoryItem,
    Payment,
    ReturnRecord,
)


class DomainError(Exception):
    """Business validation or rule error with optional structured details."""

    def __init__(self, message: str, status_code: int = 400, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details or {}


def generate_next_id(prefix: str, existing_ids: List[str]) -> str:
    """Auto-generate the next ID matching main.py (e.g., C101, C102, BI101)."""
    nums = []
    for val in existing_ids:
        s = str(val or "")
        if s.startswith(prefix):
            try:
                nums.append(int(s[len(prefix):]))
            except ValueError:
                continue
    next_num = max(nums) + 1 if nums else 101
    return f"{prefix}{next_num}"


def _money(val: Any) -> Decimal:
    return Decimal(str(val or "0.00")).quantize(Decimal("0.01"))


# --- Availability & Conflict Logic (Tenant-Scoped, Exact Parity with main.py) ---


def calculate_item_availability(
    db: Session,
    tenant_id: str,
    item_id: str,
    start_date: date,
    end_date: date,
    exclude_booking_id: Optional[str] = None,
) -> int:
    """Calculate minimum available quantity of an item within a tenant across [start_date, end_date]."""
    item = db.get(InventoryItem, (tenant_id, item_id))
    if not item:
        return 0

    unavailable_count = (
        db.query(EquipmentUnit)
        .filter(
            EquipmentUnit.tenant_id == tenant_id,
            EquipmentUnit.item_id == item_id,
            EquipmentUnit.status.in_(["Maintenance", "Broken"]),
        )
        .count()
    )
    total_stock = max(0, item.total_quantity - unavailable_count)

    if start_date > end_date:
        return 0

    overlapping_bookings = (
        db.query(Booking)
        .filter(
            Booking.tenant_id == tenant_id,
            Booking.status != "Cancelled",
            Booking.delivery_date <= end_date,
            Booking.return_date >= start_date,
        )
        .all()
    )
    if exclude_booking_id:
        overlapping_bookings = [
            b for b in overlapping_bookings if b.booking_id != exclude_booking_id
        ]

    if not overlapping_bookings:
        return total_stock

    overlapping_ids = [b.booking_id for b in overlapping_bookings]
    booking_items = (
        db.query(BookingItem)
        .filter(
            BookingItem.tenant_id == tenant_id,
            BookingItem.item_id == item_id,
            BookingItem.booking_id.in_(overlapping_ids),
        )
        .all()
    )

    items_by_booking: Dict[str, int] = {}
    for bi in booking_items:
        items_by_booking[bi.booking_id] = items_by_booking.get(bi.booking_id, 0) + int(bi.quantity)

    curr_date = start_date
    max_booked = 0
    while curr_date <= end_date:
        booked_today = 0
        for b in overlapping_bookings:
            if b.booking_id in items_by_booking and b.delivery_date <= curr_date <= b.return_date:
                booked_today += items_by_booking[b.booking_id]
        if booked_today > max_booked:
            max_booked = booked_today
        curr_date += timedelta(days=1)

    return max(0, total_stock - max_booked)


def get_conflicting_bookings(
    db: Session,
    tenant_id: str,
    item_id: str,
    start_date: date,
    end_date: date,
    exclude_booking_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return active overlapping bookings within tenant_id consuming item_id in [start_date, end_date]."""
    bookings = (
        db.query(Booking)
        .options(selectinload(Booking.customer), selectinload(Booking.items))
        .filter(
            Booking.tenant_id == tenant_id,
            Booking.status != "Cancelled",
            Booking.delivery_date <= end_date,
            Booking.return_date >= start_date,
        )
        .order_by(Booking.delivery_date.asc())
        .all()
    )
    conflicts = []
    for b in bookings:
        if exclude_booking_id and b.booking_id == exclude_booking_id:
            continue
        qty = sum(int(bi.quantity) for bi in b.items if bi.item_id == item_id)
        if qty > 0:
            conflicts.append(
                {
                    "booking_id": b.booking_id,
                    "customer_id": b.customer_id,
                    "customer_name": b.customer.name if b.customer else "Unknown",
                    "delivery_date": b.delivery_date.isoformat(),
                    "return_date": b.return_date.isoformat(),
                    "quantity_booked": qty,
                    "status": b.status,
                }
            )
    return conflicts


def get_item_availability_detail(
    db: Session, tenant_id: str, item_id: str, start_date: date, end_date: date
) -> Dict[str, Any]:
    item = db.get(InventoryItem, (tenant_id, item_id))
    if not item:
        raise DomainError(f"Item '{item_id}' not found.", status_code=404)
    if end_date < start_date:
        raise DomainError("End date cannot be before start date.")

    unavailable_count = (
        db.query(EquipmentUnit)
        .filter(
            EquipmentUnit.tenant_id == tenant_id,
            EquipmentUnit.item_id == item_id,
            EquipmentUnit.status.in_(["Maintenance", "Broken"]),
        )
        .count()
    )
    effective_stock = max(0, item.total_quantity - unavailable_count)
    available = calculate_item_availability(db, tenant_id, item_id, start_date, end_date)
    booked = max(0, effective_stock - available)
    conflicts = (
        get_conflicting_bookings(db, tenant_id, item_id, start_date, end_date)
        if booked > 0
        else []
    )
    return {
        "item_id": item.item_id,
        "item_name": item.name,
        "category": item.category,
        "rent_per_day": float(item.rent_per_day),
        "total_quantity": item.total_quantity,
        "unavailable_units": unavailable_count,
        "effective_stock": effective_stock,
        "available_quantity": available,
        "peak_booked_quantity": booked,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "conflicts": conflicts,
    }


def get_availability_report(
    db: Session,
    tenant_id: str,
    start_date: date,
    end_date: date,
    only_available: bool = False,
) -> List[Dict[str, Any]]:
    if end_date < start_date:
        raise DomainError("End date cannot be before start date.")
    items = (
        db.query(InventoryItem)
        .filter(InventoryItem.tenant_id == tenant_id)
        .order_by(InventoryItem.item_id.asc())
        .all()
    )
    report = []
    for item in items:
        detail = get_item_availability_detail(db, tenant_id, item.item_id, start_date, end_date)
        if only_available and detail["available_quantity"] <= 0:
            continue
        report.append(detail)
    return report


# --- Customer Services (Tenant-Scoped) ---


def list_customers(db: Session, tenant_id: str, query: str = "") -> List[Dict[str, Any]]:
    customers = (
        db.query(Customer)
        .options(selectinload(Customer.bookings))
        .filter(Customer.tenant_id == tenant_id)
        .order_by(Customer.customer_id.asc())
        .all()
    )
    q = query.strip().lower()
    results = []
    for c in customers:
        if q and q not in c.customer_id.lower() and q not in c.name.lower() and q not in c.phone.lower():
            continue
        active_bookings = [b for b in c.bookings if b.status != "Cancelled"]
        pending_balance = sum((_money(b.remaining_amount) for b in active_bookings), Decimal("0.00"))
        results.append(
            {
                "customer_id": c.customer_id,
                "name": c.name,
                "phone": c.phone,
                "address": c.address,
                "total_bookings": len(c.bookings),
                "active_bookings": len(active_bookings),
                "pending_balance": float(pending_balance),
            }
        )
    return results


def create_customer(
    db: Session, tenant_id: str, name: str, phone: str, address: str = ""
) -> Customer:
    duplicate = (
        db.query(Customer)
        .filter(Customer.tenant_id == tenant_id, Customer.phone == phone)
        .first()
    )
    if duplicate:
        raise DomainError(
            f"A customer with this phone number already exists: {duplicate.name} (ID: {duplicate.customer_id})",
            status_code=409,
        )
    existing_ids = [
        r[0]
        for r in db.execute(
            select(Customer.customer_id).where(Customer.tenant_id == tenant_id)
        ).all()
    ]
    cust_id = generate_next_id("C", existing_ids)
    customer = Customer(
        tenant_id=tenant_id,
        customer_id=cust_id,
        name=name.strip(),
        phone=phone.strip(),
        address=address.strip(),
    )
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return customer


def update_customer(
    db: Session,
    tenant_id: str,
    customer_id: str,
    name: Optional[str],
    phone: Optional[str],
    address: Optional[str],
) -> Customer:
    customer = db.get(Customer, (tenant_id, customer_id))
    if not customer:
        raise DomainError(f"Customer '{customer_id}' not found.", status_code=404)
    if phone is not None and phone != customer.phone:
        dup = (
            db.query(Customer)
            .filter(
                Customer.tenant_id == tenant_id,
                Customer.phone == phone,
                Customer.customer_id != customer_id,
            )
            .first()
        )
        if dup:
            raise DomainError(
                f"Another customer already uses phone {phone}: {dup.name} ({dup.customer_id})",
                status_code=409,
            )
        customer.phone = phone.strip()
    if name is not None:
        if not name.strip():
            raise DomainError("Customer name cannot be empty.")
        customer.name = name.strip()
    if address is not None:
        customer.address = address.strip()
    db.commit()
    db.refresh(customer)
    return customer


def delete_customer(db: Session, tenant_id: str, customer_id: str) -> None:
    customer = db.get(Customer, (tenant_id, customer_id))
    if not customer:
        raise DomainError(f"Customer '{customer_id}' not found.", status_code=404)
    linked = (
        db.query(Booking)
        .filter(
            Booking.tenant_id == tenant_id,
            Booking.customer_id == customer_id,
            Booking.status != "Cancelled",
        )
        .count()
    )
    if linked > 0:
        raise DomainError(
            f"Cannot delete customer '{customer.name}' because they have {linked} active booking(s).",
            status_code=409,
        )
    db.delete(customer)
    db.commit()


def get_customer_history(db: Session, tenant_id: str, customer_id: str) -> Dict[str, Any]:
    customer = db.get(Customer, (tenant_id, customer_id))
    if not customer:
        raise DomainError(f"Customer '{customer_id}' not found.", status_code=404)
    bookings = (
        db.query(Booking)
        .options(selectinload(Booking.payments))
        .filter(Booking.tenant_id == tenant_id, Booking.customer_id == customer_id)
        .order_by(Booking.delivery_date.desc())
        .all()
    )
    return {
        "customer": {
            "customer_id": customer.customer_id,
            "name": customer.name,
            "phone": customer.phone,
            "address": customer.address,
        },
        "bookings": [
            {
                "booking_id": b.booking_id,
                "event_type": b.event_type,
                "event_location": b.event_location,
                "booking_date": b.booking_date.isoformat(),
                "delivery_date": b.delivery_date.isoformat(),
                "return_date": b.return_date.isoformat(),
                "total_amount": float(b.total_amount),
                "discount": float(b.discount),
                "deposit_paid": float(b.deposit_paid),
                "remaining_amount": float(b.remaining_amount),
                "status": b.status,
                "payments": [
                    {
                        "payment_id": p.payment_id,
                        "payment_amount": float(p.payment_amount),
                        "payment_date": p.payment_date.isoformat(),
                    }
                    for p in sorted(b.payments, key=lambda x: x.payment_date)
                ],
            }
            for b in bookings
        ],
    }


# --- Inventory Services (Tenant-Scoped) ---


def list_inventory(
    db: Session, tenant_id: str, query: str = "", category: str = ""
) -> List[Dict[str, Any]]:
    items = (
        db.query(InventoryItem)
        .options(selectinload(InventoryItem.equipment_units))
        .filter(InventoryItem.tenant_id == tenant_id)
        .order_by(InventoryItem.item_id.asc())
        .all()
    )
    today = date.today()
    q = query.strip().lower()
    cat = category.strip().lower()
    results = []
    for item in items:
        if q and q not in item.item_id.lower() and q not in item.name.lower() and q not in item.category.lower():
            continue
        if cat and item.category.lower() != cat:
            continue
        unavailable_units = sum(
            1 for u in item.equipment_units if u.status in ("Maintenance", "Broken")
        )
        effective_stock = max(0, item.total_quantity - unavailable_units)
        available_today = calculate_item_availability(db, tenant_id, item.item_id, today, today)
        results.append(
            {
                "item_id": item.item_id,
                "name": item.name,
                "category": item.category,
                "total_quantity": item.total_quantity,
                "rent_per_day": float(item.rent_per_day),
                "unit_count": len(item.equipment_units),
                "unavailable_units": unavailable_units,
                "effective_stock": effective_stock,
                "available_today": available_today,
            }
        )
    return results


def create_inventory_item(
    db: Session,
    tenant_id: str,
    name: str,
    category: str,
    total_quantity: int,
    rent_per_day: Decimal,
) -> InventoryItem:
    existing_ids = [
        r[0]
        for r in db.execute(
            select(InventoryItem.item_id).where(InventoryItem.tenant_id == tenant_id)
        ).all()
    ]
    item_id = generate_next_id("I", existing_ids)
    item = InventoryItem(
        tenant_id=tenant_id,
        item_id=item_id,
        name=name.strip(),
        category=category,
        total_quantity=total_quantity,
        rent_per_day=_money(rent_per_day),
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def update_inventory_item(
    db: Session,
    tenant_id: str,
    item_id: str,
    name: Optional[str],
    category: Optional[str],
    total_quantity: Optional[int],
    rent_per_day: Optional[Decimal],
) -> InventoryItem:
    item = db.get(InventoryItem, (tenant_id, item_id))
    if not item:
        raise DomainError(f"Item '{item_id}' not found.", status_code=404)
    if name is not None:
        if not name.strip():
            raise DomainError("Item name cannot be empty.")
        item.name = name.strip()
    if category is not None:
        item.category = category
    if total_quantity is not None:
        if total_quantity < 0:
            raise DomainError("Quantity cannot be negative.")
        item.total_quantity = total_quantity
    if rent_per_day is not None:
        if rent_per_day <= 0:
            raise DomainError("Rent per day must be a positive number.")
        item.rent_per_day = _money(rent_per_day)
    db.commit()
    db.refresh(item)
    return item


def delete_inventory_item(db: Session, tenant_id: str, item_id: str) -> None:
    item = db.get(InventoryItem, (tenant_id, item_id))
    if not item:
        raise DomainError(f"Item '{item_id}' not found.", status_code=404)
    linked_units = (
        db.query(EquipmentUnit)
        .filter(EquipmentUnit.tenant_id == tenant_id, EquipmentUnit.item_id == item_id)
        .count()
    )
    if linked_units > 0:
        raise DomainError(
            f"Cannot delete '{item.name}' because it has {linked_units} linked equipment unit(s).",
            status_code=409,
        )
    linked_bookings = (
        db.query(BookingItem)
        .join(
            Booking,
            (BookingItem.tenant_id == Booking.tenant_id)
            & (BookingItem.booking_id == Booking.booking_id),
        )
        .filter(
            BookingItem.tenant_id == tenant_id,
            BookingItem.item_id == item_id,
            Booking.status != "Cancelled",
        )
        .count()
    )
    if linked_bookings > 0:
        raise DomainError(
            f"Cannot delete '{item.name}' because it is linked to {linked_bookings} active booking item(s).",
            status_code=409,
        )
    db.delete(item)
    db.commit()


# --- Equipment Unit Services (Tenant-Scoped) ---


def list_equipment_units(
    db: Session, tenant_id: str, query: str = "", status: str = "", item_id: str = ""
) -> List[Dict[str, Any]]:
    units = (
        db.query(EquipmentUnit)
        .options(selectinload(EquipmentUnit.item))
        .filter(EquipmentUnit.tenant_id == tenant_id)
        .order_by(EquipmentUnit.unit_id.asc())
        .all()
    )
    q = query.strip().lower()
    st = status.strip().lower()
    iid = item_id.strip().upper()
    results = []
    for u in units:
        if q and q not in u.unit_id.lower() and q not in u.unit_name.lower() and q not in u.item_id.lower():
            continue
        if st and u.status.lower() != st:
            continue
        if iid and u.item_id.upper() != iid:
            continue
        results.append(
            {
                "unit_id": u.unit_id,
                "item_id": u.item_id,
                "item_name": u.item.name if u.item else "Unknown",
                "unit_name": u.unit_name,
                "status": u.status,
            }
        )
    return results


def create_equipment_unit(
    db: Session, tenant_id: str, item_id: str, unit_name: Optional[str], status: str
) -> EquipmentUnit:
    normalized_item_id = item_id.strip().upper()
    item = db.get(InventoryItem, (tenant_id, normalized_item_id))
    if not item:
        raise DomainError(f"Item ID '{normalized_item_id}' does not exist in inventory.", status_code=404)
    existing_ids = [
        r[0]
        for r in db.execute(
            select(EquipmentUnit.unit_id).where(EquipmentUnit.tenant_id == tenant_id)
        ).all()
    ]
    unit_id = generate_next_id("U", existing_ids)
    unit = EquipmentUnit(
        tenant_id=tenant_id,
        unit_id=unit_id,
        item_id=normalized_item_id,
        unit_name=(unit_name or "").strip() or item.name,
        status=status,
    )
    db.add(unit)
    db.commit()
    db.refresh(unit)
    return unit


def update_equipment_unit_status(
    db: Session, tenant_id: str, unit_id: str, new_status: str
) -> EquipmentUnit:
    unit = db.get(EquipmentUnit, (tenant_id, unit_id))
    if not unit:
        raise DomainError(f"Equipment unit '{unit_id}' not found.", status_code=404)
    if new_status not in VALID_UNIT_STATUSES:
        raise DomainError(f"Invalid status '{new_status}'.")
    unit.status = new_status
    db.commit()
    db.refresh(unit)
    return unit


def delete_equipment_unit(db: Session, tenant_id: str, unit_id: str) -> None:
    unit = db.get(EquipmentUnit, (tenant_id, unit_id))
    if not unit:
        raise DomainError(f"Equipment unit '{unit_id}' not found.", status_code=404)
    db.delete(unit)
    db.commit()


# --- Booking Services (Tenant-Scoped) ---


def _serialize_booking(booking: Booking) -> Dict[str, Any]:
    payments_sorted = sorted(booking.payments, key=lambda p: (p.payment_date, p.payment_id))
    total_subsequent_paid = sum((_money(p.payment_amount) for p in payments_sorted), Decimal("0.00"))
    returns_by_item: Dict[str, Dict[str, int]] = {}
    for r in booking.returns:
        agg = returns_by_item.setdefault(
            r.item_id, {"returned": 0, "damaged": 0, "missing": 0}
        )
        agg["returned"] += int(r.returned_quantity)
        agg["damaged"] += int(r.damaged_quantity)
        agg["missing"] += int(r.missing_quantity)

    items_out = []
    for bi in sorted(booking.items, key=lambda x: x.booking_item_id):
        agg = returns_by_item.get(bi.item_id, {"returned": 0, "damaged": 0, "missing": 0})
        accounted = agg["returned"] + agg["damaged"] + agg["missing"]
        items_out.append(
            {
                "booking_item_id": bi.booking_item_id,
                "item_id": bi.item_id,
                "item_name": bi.item.name if bi.item else "Unknown Item",
                "category": bi.item.category if bi.item else "",
                "quantity": bi.quantity,
                "price_per_day": float(bi.price_per_day),
                "total_days": bi.total_days,
                "total": float(bi.total),
                "returned_quantity": agg["returned"],
                "damaged_quantity": agg["damaged"],
                "missing_quantity": agg["missing"],
                "remaining_to_return": max(0, bi.quantity - accounted),
            }
        )

    total_late = sum((_money(r.late_charges) for r in booking.returns), Decimal("0.00"))
    total_extra = sum((_money(r.extra_charges) for r in booking.returns), Decimal("0.00"))

    return {
        "booking_id": booking.booking_id,
        "customer_id": booking.customer_id,
        "customer_name": booking.customer.name if booking.customer else "Unknown",
        "customer_phone": booking.customer.phone if booking.customer else "",
        "customer_address": booking.customer.address if booking.customer else "",
        "event_type": booking.event_type,
        "event_location": booking.event_location,
        "booking_date": booking.booking_date.isoformat(),
        "delivery_date": booking.delivery_date.isoformat(),
        "return_date": booking.return_date.isoformat(),
        "total_days": max(1, (booking.return_date - booking.delivery_date).days),
        "total_amount": float(booking.total_amount),
        "discount": float(booking.discount),
        "deposit_paid": float(booking.deposit_paid),
        "subsequent_paid": float(total_subsequent_paid),
        "total_paid": float(_money(booking.deposit_paid) + total_subsequent_paid),
        "late_charges": float(total_late),
        "extra_charges": float(total_extra),
        "remaining_amount": float(booking.remaining_amount),
        "status": booking.status,
        "items": items_out,
        "payments": [
            {
                "payment_id": p.payment_id,
                "payment_amount": float(p.payment_amount),
                "payment_date": p.payment_date.isoformat(),
            }
            for p in payments_sorted
        ],
        "returns": [
            {
                "return_id": r.return_id,
                "item_id": r.item_id,
                "item_name": r.item.name if r.item else r.item_id,
                "returned_quantity": r.returned_quantity,
                "damaged_quantity": r.damaged_quantity,
                "missing_quantity": r.missing_quantity,
                "late_charges": float(r.late_charges),
                "extra_charges": float(r.extra_charges),
            }
            for r in sorted(booking.returns, key=lambda x: x.return_id)
        ],
    }


def list_bookings(
    db: Session, tenant_id: str, query: str = "", status: str = ""
) -> List[Dict[str, Any]]:
    bookings = (
        db.query(Booking)
        .options(
            selectinload(Booking.customer),
            selectinload(Booking.items).selectinload(BookingItem.item),
            selectinload(Booking.payments),
            selectinload(Booking.returns).selectinload(ReturnRecord.item),
        )
        .filter(Booking.tenant_id == tenant_id)
        .order_by(Booking.booking_id.desc())
        .all()
    )
    q = query.strip().lower()
    st = status.strip().lower()
    results = []
    for b in bookings:
        cust_name = b.customer.name if b.customer else "Unknown"
        if (
            q
            and q not in b.booking_id.lower()
            and q not in cust_name.lower()
            and q not in b.event_type.lower()
            and q not in b.event_location.lower()
            and q not in b.delivery_date.isoformat()
        ):
            continue
        if st and b.status.lower() != st:
            continue
        results.append(_serialize_booking(b))
    return results


def get_booking_detail(db: Session, tenant_id: str, booking_id: str) -> Dict[str, Any]:
    booking = (
        db.query(Booking)
        .options(
            selectinload(Booking.customer),
            selectinload(Booking.items).selectinload(BookingItem.item),
            selectinload(Booking.payments),
            selectinload(Booking.returns).selectinload(ReturnRecord.item),
        )
        .filter(Booking.tenant_id == tenant_id, Booking.booking_id == booking_id)
        .first()
    )
    if not booking:
        raise DomainError(f"Booking '{booking_id}' not found.", status_code=404)
    return _serialize_booking(booking)


def create_booking(
    db: Session,
    tenant_id: str,
    customer_id: str,
    event_type: str,
    event_location: str,
    delivery_date: date,
    return_date: date,
    items: List[Dict[str, Any]],
    discount: Decimal = Decimal("0.00"),
    deposit_paid: Decimal = Decimal("0.00"),
) -> Dict[str, Any]:
    customer = db.get(Customer, (tenant_id, customer_id))
    if not customer:
        raise DomainError(f"Customer ID '{customer_id}' not found.", status_code=404)

    if return_date < delivery_date:
        raise DomainError("Return date cannot be before delivery date.")

    total_days = max(1, (return_date - delivery_date).days)

    aggregated: Dict[str, int] = {}
    for entry in items:
        item_id = entry["item_id"]
        qty = int(entry["quantity"])
        if qty <= 0:
            raise DomainError("Quantity must be positive.")
        aggregated[item_id] = aggregated.get(item_id, 0) + qty

    if not aggregated:
        raise DomainError("At least one item must be added to the booking.")

    total_amount = Decimal("0.00")
    inv_map: Dict[str, InventoryItem] = {}
    for item_id, qty in aggregated.items():
        inv_item = db.get(InventoryItem, (tenant_id, item_id))
        if not inv_item:
            raise DomainError(f"Item ID '{item_id}' not found.", status_code=404)
        available = calculate_item_availability(db, tenant_id, item_id, delivery_date, return_date)
        if qty > available:
            conflicts = get_conflicting_bookings(db, tenant_id, item_id, delivery_date, return_date)
            raise DomainError(
                f"Cannot book {qty} units of '{inv_item.name}'. Only {available} units are available during {delivery_date} to {return_date}.",
                status_code=409,
                details={"item_id": item_id, "available": available, "conflicts": conflicts},
            )
        inv_map[item_id] = inv_item
        total_amount += _money(inv_item.rent_per_day) * qty * total_days

    discount = _money(discount)
    deposit_paid = _money(deposit_paid)
    if discount < 0 or deposit_paid < 0:
        raise DomainError("Discount and deposit cannot be negative.")
    if discount + deposit_paid > total_amount:
        raise DomainError("Discount + Deposit cannot exceed subtotal amount.")

    remaining = total_amount - discount - deposit_paid

    existing_booking_ids = [
        r[0]
        for r in db.execute(
            select(Booking.booking_id).where(Booking.tenant_id == tenant_id)
        ).all()
    ]
    booking_id = generate_next_id("B", existing_booking_ids)

    booking = Booking(
        tenant_id=tenant_id,
        booking_id=booking_id,
        customer_id=customer_id,
        event_type=event_type.strip(),
        event_location=event_location.strip(),
        booking_date=date.today(),
        delivery_date=delivery_date,
        return_date=return_date,
        total_amount=total_amount,
        deposit_paid=deposit_paid,
        remaining_amount=remaining,
        discount=discount,
        status="Confirmed",
    )
    db.add(booking)

    existing_bi_ids = [
        r[0]
        for r in db.execute(
            select(BookingItem.booking_item_id).where(BookingItem.tenant_id == tenant_id)
        ).all()
    ]
    for item_id, qty in aggregated.items():
        inv_item = inv_map[item_id]
        bi_id = generate_next_id("BI", existing_bi_ids)
        existing_bi_ids.append(bi_id)
        bi_total = _money(inv_item.rent_per_day) * qty * total_days
        db.add(
            BookingItem(
                tenant_id=tenant_id,
                booking_item_id=bi_id,
                booking_id=booking_id,
                item_id=item_id,
                quantity=qty,
                price_per_day=_money(inv_item.rent_per_day),
                total_days=total_days,
                total=bi_total,
            )
        )

    db.commit()
    return get_booking_detail(db, tenant_id, booking_id)


def add_item_to_booking(
    db: Session, tenant_id: str, booking_id: str, item_id: str, quantity: int
) -> Dict[str, Any]:
    booking = db.get(Booking, (tenant_id, booking_id))
    if not booking:
        raise DomainError(f"Booking '{booking_id}' not found.", status_code=404)
    if booking.status != "Confirmed":
        raise DomainError(f"Cannot modify items on a '{booking.status}' booking.")
    if quantity <= 0:
        raise DomainError("Quantity must be positive.")

    inv_item = db.get(InventoryItem, (tenant_id, item_id))
    if not inv_item:
        raise DomainError(f"Item ID '{item_id}' not found.", status_code=404)

    available = calculate_item_availability(
        db, tenant_id, item_id, booking.delivery_date, booking.return_date
    )
    if quantity > available:
        conflicts = get_conflicting_bookings(
            db, tenant_id, item_id, booking.delivery_date, booking.return_date
        )
        raise DomainError(
            f"Cannot add {quantity} more units of '{inv_item.name}'. Only {available} additional units available.",
            status_code=409,
            details={"item_id": item_id, "available": available, "conflicts": conflicts},
        )

    total_days = max(1, (booking.return_date - booking.delivery_date).days)
    added_total = _money(inv_item.rent_per_day) * quantity * total_days

    existing_bi = (
        db.query(BookingItem)
        .filter(
            BookingItem.tenant_id == tenant_id,
            BookingItem.booking_id == booking_id,
            BookingItem.item_id == item_id,
        )
        .first()
    )
    if existing_bi:
        existing_bi.quantity += quantity
        existing_bi.total = _money(existing_bi.total) + added_total
    else:
        existing_bi_ids = [
            r[0]
            for r in db.execute(
                select(BookingItem.booking_item_id).where(BookingItem.tenant_id == tenant_id)
            ).all()
        ]
        bi_id = generate_next_id("BI", existing_bi_ids)
        db.add(
            BookingItem(
                tenant_id=tenant_id,
                booking_item_id=bi_id,
                booking_id=booking_id,
                item_id=item_id,
                quantity=quantity,
                price_per_day=_money(inv_item.rent_per_day),
                total_days=total_days,
                total=added_total,
            )
        )

    booking.total_amount = _money(booking.total_amount) + added_total
    booking.remaining_amount = _money(booking.remaining_amount) + added_total
    db.commit()
    return get_booking_detail(db, tenant_id, booking_id)


def remove_item_from_booking(
    db: Session, tenant_id: str, booking_id: str, booking_item_id: str
) -> Dict[str, Any]:
    booking = (
        db.query(Booking)
        .options(selectinload(Booking.items), selectinload(Booking.returns))
        .filter(Booking.tenant_id == tenant_id, Booking.booking_id == booking_id)
        .first()
    )
    if not booking:
        raise DomainError(f"Booking '{booking_id}' not found.", status_code=404)
    if booking.status != "Confirmed":
        raise DomainError(f"Cannot modify items on a '{booking.status}' booking.")
    if len(booking.items) <= 1:
        raise DomainError("A booking must have at least one item. Cancel the booking instead.")

    target = next((bi for bi in booking.items if bi.booking_item_id == booking_item_id), None)
    if not target:
        raise DomainError(f"Booking item '{booking_item_id}' not found in booking '{booking_id}'.", status_code=404)

    has_returns = any(r.item_id == target.item_id for r in booking.returns)
    if has_returns:
        raise DomainError("Cannot remove an item that already has return/damage records.")

    new_remaining = _money(booking.remaining_amount) - _money(target.total)
    if new_remaining < 0:
        raise DomainError(
            "Cannot remove this item because payments/discounts already exceed the remaining subtotal."
        )

    booking.total_amount = _money(booking.total_amount) - _money(target.total)
    booking.remaining_amount = new_remaining
    db.delete(target)
    db.commit()
    return get_booking_detail(db, tenant_id, booking_id)


def cancel_booking(db: Session, tenant_id: str, booking_id: str) -> Dict[str, Any]:
    booking = db.get(Booking, (tenant_id, booking_id))
    if not booking:
        raise DomainError(f"Booking '{booking_id}' not found.", status_code=404)
    if booking.status == "Cancelled":
        raise DomainError("This booking is already cancelled.", status_code=409)
    if booking.status == "Closed":
        raise DomainError("Cannot cancel an already closed booking.", status_code=409)
    booking.status = "Cancelled"
    db.commit()
    return get_booking_detail(db, tenant_id, booking_id)


# --- Payments, Discounts, Returns & Closing Services (Tenant-Scoped) ---


def record_payment(
    db: Session,
    tenant_id: str,
    booking_id: str,
    payment_amount: Optional[Decimal] = None,
    full_payment: bool = False,
) -> Dict[str, Any]:
    booking = db.get(Booking, (tenant_id, booking_id))
    if not booking:
        raise DomainError(f"Booking '{booking_id}' not found.", status_code=404)
    if booking.status == "Cancelled":
        raise DomainError("Cannot record payment for a cancelled booking.")

    current_remaining = _money(booking.remaining_amount)
    if current_remaining <= 0:
        raise DomainError("This booking is already fully paid.")

    if full_payment:
        amt = current_remaining
    else:
        if payment_amount is None:
            raise DomainError("Payment amount is required.")
        amt = _money(payment_amount)
        if amt <= 0:
            raise DomainError("Payment amount must be a positive number.")
        if amt > current_remaining:
            raise DomainError(
                f"Payment amount greater than remaining balance (Rs.{current_remaining})."
            )

    existing_ids = [
        r[0]
        for r in db.execute(
            select(Payment.payment_id).where(Payment.tenant_id == tenant_id)
        ).all()
    ]
    payment_id = generate_next_id("P", existing_ids)
    payment = Payment(
        tenant_id=tenant_id,
        payment_id=payment_id,
        booking_id=booking_id,
        payment_amount=amt,
        payment_date=date.today(),
    )
    db.add(payment)
    booking.remaining_amount = current_remaining - amt
    db.commit()
    return get_booking_detail(db, tenant_id, booking_id)


def apply_discount(
    db: Session, tenant_id: str, booking_id: str, additional_discount: Decimal
) -> Dict[str, Any]:
    booking = db.get(Booking, (tenant_id, booking_id))
    if not booking:
        raise DomainError(f"Booking '{booking_id}' not found.", status_code=404)
    if booking.status == "Cancelled":
        raise DomainError("Cannot apply discount to a cancelled booking.")
    if booking.status == "Closed":
        raise DomainError("Cannot apply discount to a closed booking.")

    disc = _money(additional_discount)
    if disc <= 0:
        raise DomainError("Discount amount must be positive.")
    if disc > _money(booking.remaining_amount):
        raise DomainError("Additional discount cannot exceed the remaining balance.")

    booking.discount = _money(booking.discount) + disc
    booking.remaining_amount = _money(booking.remaining_amount) - disc
    db.commit()
    return get_booking_detail(db, tenant_id, booking_id)


def record_return(
    db: Session, tenant_id: str, booking_id: str, items_returns: List[Dict[str, Any]]
) -> Dict[str, Any]:
    booking = (
        db.query(Booking)
        .options(selectinload(Booking.items), selectinload(Booking.returns))
        .filter(Booking.tenant_id == tenant_id, Booking.booking_id == booking_id)
        .first()
    )
    if not booking:
        raise DomainError(f"Booking '{booking_id}' not found.", status_code=404)
    if booking.status == "Cancelled":
        raise DomainError("Cannot record returns for a cancelled booking.")
    if booking.status == "Closed":
        raise DomainError("This booking is already closed.")
    if not booking.items:
        raise DomainError("No items found in this booking.")

    booked_map = {bi.item_id: int(bi.quantity) for bi in booking.items}
    existing_return_ids = [
        r[0]
        for r in db.execute(
            select(ReturnRecord.return_id).where(ReturnRecord.tenant_id == tenant_id)
        ).all()
    ]

    accounted_map: Dict[str, int] = {}
    for r in booking.returns:
        accounted_map[r.item_id] = (
            accounted_map.get(r.item_id, 0)
            + int(r.returned_quantity)
            + int(r.damaged_quantity)
            + int(r.missing_quantity)
        )

    total_additional_charges = Decimal("0.00")

    for entry in items_returns:
        item_id = entry["item_id"]
        if item_id not in booked_map:
            raise DomainError(f"Item '{item_id}' is not part of booking '{booking_id}'.")

        ret_qty = int(entry.get("returned_quantity", 0))
        dmg_qty = int(entry.get("damaged_quantity", 0))
        mis_qty = int(entry.get("missing_quantity", 0))
        late_charges = _money(entry.get("late_charges", 0))
        extra_charges = _money(entry.get("extra_charges", 0))

        if ret_qty < 0 or dmg_qty < 0 or mis_qty < 0:
            raise DomainError("Quantities cannot be negative.")
        if late_charges < 0 or extra_charges < 0:
            raise DomainError("Charges cannot be negative.")

        total_input = ret_qty + dmg_qty + mis_qty
        if total_input <= 0:
            raise DomainError(f"Total quantity entered for item '{item_id}' must be greater than zero.")

        remaining_qty = booked_map[item_id] - accounted_map.get(item_id, 0)
        if total_input > remaining_qty:
            raise DomainError(
                f"Return quantity greater than issued quantity for item '{item_id}'. (Remaining to account: {remaining_qty})"
            )

        accounted_map[item_id] = accounted_map.get(item_id, 0) + total_input

        return_id = generate_next_id("R", existing_return_ids)
        existing_return_ids.append(return_id)
        rec = ReturnRecord(
            tenant_id=tenant_id,
            return_id=return_id,
            booking_id=booking_id,
            item_id=item_id,
            returned_quantity=ret_qty,
            damaged_quantity=dmg_qty,
            missing_quantity=mis_qty,
            late_charges=late_charges,
            extra_charges=extra_charges,
        )
        db.add(rec)
        total_additional_charges += late_charges + extra_charges

        unit_ids = entry.get("unit_ids_to_update") or []
        if unit_ids and dmg_qty > 0:
            target_status = entry.get("damaged_unit_status") or "Broken"
            if target_status not in ("Maintenance", "Broken"):
                raise DomainError("Damaged unit status must be 'Maintenance' or 'Broken'.")
            if len(unit_ids) > dmg_qty:
                raise DomainError("Selected units exceed damaged quantity.")
            for uid in unit_ids:
                unit = db.get(EquipmentUnit, (tenant_id, uid))
                if not unit or unit.item_id != item_id:
                    raise DomainError(f"Unit '{uid}' does not belong to item '{item_id}'.")
                unit.status = target_status

    booking.remaining_amount = _money(booking.remaining_amount) + total_additional_charges
    db.commit()
    return get_booking_detail(db, tenant_id, booking_id)


def close_booking(
    db: Session, tenant_id: str, booking_id: str, confirm_with_balance: bool = False
) -> Dict[str, Any]:
    booking = (
        db.query(Booking)
        .options(selectinload(Booking.items), selectinload(Booking.returns))
        .filter(Booking.tenant_id == tenant_id, Booking.booking_id == booking_id)
        .first()
    )
    if not booking:
        raise DomainError(f"Booking '{booking_id}' not found.", status_code=404)
    if booking.status == "Cancelled":
        raise DomainError("Cannot close a cancelled booking.")
    if booking.status == "Closed":
        raise DomainError("Booking is already closed.", status_code=409)
    if not booking.items:
        raise DomainError("No items found in this booking. Cancel it instead.")

    unreturned_items = []
    total_missing_count = 0
    for bi in booking.items:
        item_returns = [r for r in booking.returns if r.item_id == bi.item_id]
        already_returned = sum(int(r.returned_quantity) for r in item_returns)
        already_damaged = sum(int(r.damaged_quantity) for r in item_returns)
        already_missing = sum(int(r.missing_quantity) for r in item_returns)
        total_accounted = already_returned + already_damaged + already_missing
        if total_accounted < int(bi.quantity):
            unreturned_items.append(
                {"item_id": bi.item_id, "outstanding": int(bi.quantity) - total_accounted}
            )
        if already_missing > 0:
            total_missing_count += already_missing

    if unreturned_items:
        summary = ", ".join(f"{u['item_id']} ({u['outstanding']} left)" for u in unreturned_items)
        raise DomainError(
            f"Prevent closing booking: items not fully returned or accounted for ({summary}).",
            status_code=409,
            details={"unreturned_items": unreturned_items},
        )

    if total_missing_count > 0:
        raise DomainError(
            f"Prevent closing booking: {total_missing_count} item(s) are marked as MISSING in return records.",
            status_code=409,
            details={"missing_count": total_missing_count},
        )

    if _money(booking.remaining_amount) > 0 and not confirm_with_balance:
        raise DomainError(
            f"Booking has an outstanding balance of Rs.{booking.remaining_amount}. Confirm closing with pending balance.",
            status_code=409,
            details={"requires_balance_confirmation": True, "remaining_amount": float(booking.remaining_amount)},
        )

    booking.status = "Closed"
    db.commit()
    return get_booking_detail(db, tenant_id, booking_id)


# --- Dashboard, Reports & Calendar Services (Tenant-Scoped) ---


def get_dashboard_and_reports(db: Session, tenant_id: str) -> Dict[str, Any]:
    today = date.today()
    customers_count = db.query(Customer).filter(Customer.tenant_id == tenant_id).count()
    inventory_items = (
        db.query(InventoryItem)
        .filter(InventoryItem.tenant_id == tenant_id)
        .order_by(InventoryItem.item_id.asc())
        .all()
    )
    units = db.query(EquipmentUnit).filter(EquipmentUnit.tenant_id == tenant_id).all()
    bookings = (
        db.query(Booking)
        .options(
            selectinload(Booking.customer),
            selectinload(Booking.items).selectinload(BookingItem.item),
            selectinload(Booking.payments),
            selectinload(Booking.returns).selectinload(ReturnRecord.item),
        )
        .filter(Booking.tenant_id == tenant_id)
        .order_by(Booking.delivery_date.asc())
        .all()
    )

    active_bookings = [b for b in bookings if b.status != "Cancelled"]
    confirmed_count = sum(1 for b in bookings if b.status == "Confirmed")
    closed_count = sum(1 for b in bookings if b.status == "Closed")
    cancelled_count = sum(1 for b in bookings if b.status == "Cancelled")

    todays_deliveries = [
        _serialize_booking(b) for b in active_bookings if b.delivery_date == today
    ]
    upcoming_deliveries = [
        _serialize_booking(b)
        for b in active_bookings
        if b.delivery_date >= today and b.status == "Confirmed"
    ]
    todays_returns = [
        _serialize_booking(b) for b in active_bookings if b.return_date == today
    ]
    upcoming_returns = [
        _serialize_booking(b)
        for b in active_bookings
        if b.return_date >= today and b.status == "Confirmed"
    ]
    pending_payments = [
        _serialize_booking(b)
        for b in active_bookings
        if _money(b.remaining_amount) > 0
    ]

    total_rent = sum((_money(b.total_amount) for b in active_bookings), Decimal("0.00"))
    total_discounts = sum((_money(b.discount) for b in active_bookings), Decimal("0.00"))
    total_deposits = sum((_money(b.deposit_paid) for b in active_bookings), Decimal("0.00"))
    total_late = sum(
        (_money(r.late_charges) for b in active_bookings for r in b.returns), Decimal("0.00")
    )
    total_extra = sum(
        (_money(r.extra_charges) for b in active_bookings for r in b.returns), Decimal("0.00")
    )
    subsequent_collected = sum(
        (_money(p.payment_amount) for b in active_bookings for p in b.payments), Decimal("0.00")
    )
    total_booked_revenue = total_rent + total_late + total_extra - total_discounts
    total_collected_revenue = total_deposits + subsequent_collected
    total_pending_revenue = sum((_money(b.remaining_amount) for b in active_bookings), Decimal("0.00"))

    damage_records = []
    for b in bookings:
        for r in b.returns:
            if r.damaged_quantity > 0 or r.missing_quantity > 0:
                damage_records.append(
                    {
                        "return_id": r.return_id,
                        "booking_id": r.booking_id,
                        "customer_name": b.customer.name if b.customer else "Unknown",
                        "item_id": r.item_id,
                        "item_name": r.item.name if r.item else r.item_id,
                        "damaged_quantity": r.damaged_quantity,
                        "missing_quantity": r.missing_quantity,
                        "late_charges": float(r.late_charges),
                        "extra_charges": float(r.extra_charges),
                    }
                )

    available_today = [
        get_item_availability_detail(db, tenant_id, item.item_id, today, today)
        for item in inventory_items
    ]

    return {
        "tenant_id": tenant_id,
        "today": today.isoformat(),
        "kpis": {
            "total_customers": customers_count,
            "total_bookings": len(bookings),
            "confirmed_bookings": confirmed_count,
            "closed_bookings": closed_count,
            "cancelled_bookings": cancelled_count,
            "total_inventory_items": len(inventory_items),
            "total_inventory_units_stock": sum(i.total_quantity for i in inventory_items),
            "total_equipment_units": len(units),
            "broken_or_maintenance_units": sum(
                1 for u in units if u.status in ("Maintenance", "Broken")
            ),
            "todays_deliveries_count": len(todays_deliveries),
            "upcoming_deliveries_count": len(upcoming_deliveries),
            "todays_returns_count": len(todays_returns),
            "upcoming_returns_count": len(upcoming_returns),
            "pending_payments_count": len(pending_payments),
            "total_pending_amount": float(total_pending_revenue),
        },
        "revenue_summary": {
            "total_base_rent": float(total_rent),
            "total_late_charges": float(total_late),
            "total_extra_charges": float(total_extra),
            "total_discounts": float(total_discounts),
            "total_booked_net_revenue": float(total_booked_revenue),
            "total_deposits": float(total_deposits),
            "subsequent_collected": float(subsequent_collected),
            "total_collected_revenue": float(total_collected_revenue),
            "total_outstanding_balance": float(total_pending_revenue),
        },
        "todays_deliveries": todays_deliveries,
        "upcoming_deliveries": upcoming_deliveries,
        "todays_returns": todays_returns,
        "upcoming_returns": upcoming_returns,
        "pending_payments": pending_payments,
        "damage_report": damage_records,
        "available_inventory_today": available_today,
    }


def get_calendar_month(
    db: Session, tenant_id: str, year: int, month: int, item_id: Optional[str] = None
) -> Dict[str, Any]:
    if not (1 <= month <= 12) or not (1000 <= year <= 9999):
        raise DomainError("Invalid month or year.")

    item = None
    if item_id:
        item = db.get(InventoryItem, (tenant_id, item_id))
        if not item:
            raise DomainError(f"Item '{item_id}' not found.", status_code=404)

    _, days_in_month = py_calendar.monthrange(year, month)
    first_day = date(year, month, 1)
    last_day = date(year, month, days_in_month)

    bookings = (
        db.query(Booking)
        .options(selectinload(Booking.customer), selectinload(Booking.items))
        .filter(
            Booking.tenant_id == tenant_id,
            Booking.status != "Cancelled",
            Booking.delivery_date <= last_day,
            Booking.return_date >= first_day,
        )
        .order_by(Booking.delivery_date.asc())
        .all()
    )

    days = []
    for day_num in range(1, days_in_month + 1):
        d = date(year, month, day_num)
        day_bookings = [b for b in bookings if b.delivery_date <= d <= b.return_date]
        entry: Dict[str, Any] = {
            "date": d.isoformat(),
            "day": day_num,
            "weekday": d.weekday(),
            "active_bookings_count": len(day_bookings),
            "bookings": [
                {
                    "booking_id": b.booking_id,
                    "customer_name": b.customer.name if b.customer else "Unknown",
                    "event_type": b.event_type or "Event",
                    "status": b.status,
                    "is_delivery_day": b.delivery_date == d,
                    "is_return_day": b.return_date == d,
                }
                for b in day_bookings
            ],
        }
        if item_id:
            entry["available_stock"] = calculate_item_availability(db, tenant_id, item_id, d, d)
        days.append(entry)

    return {
        "year": year,
        "month": month,
        "month_name": py_calendar.month_name[month],
        "first_weekday": first_day.weekday(),
        "days_in_month": days_in_month,
        "item_id": item.item_id if item else None,
        "item_name": item.name if item else None,
        "days": days,
    }
