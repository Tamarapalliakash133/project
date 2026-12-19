from typing import List, Optional, Tuple
from sqlalchemy.orm import Session

from core.config import settings
from models.business import Business
from models.menu import MenuItem
from models.order import Order, OrderItem
from schemas.order import OrderCreate, OrderOut


def generate_order_number(db: Session, business_id: int) -> str:
    last_order = (
        db.query(Order)
        .filter(Order.business_id == business_id)
        .order_by(Order.id.desc())
        .first()
    )
    next_num = 1001 if not last_order else 1001 + last_order.id
    return f"RES-{next_num}"


def find_menu_item(db: Session, business_id: int, name_or_id: str | int) -> Optional[MenuItem]:
    base_q = db.query(MenuItem).filter(MenuItem.business_id == business_id)
    if isinstance(name_or_id, int):
        return base_q.filter(MenuItem.id == name_or_id).first()
    query = str(name_or_id).strip()
    exact = base_q.filter(MenuItem.name.ilike(query)).first()
    if exact:
        return exact
    return base_q.filter(MenuItem.name.ilike(f"%{query}%")).first()


def calculate_order_totals(
    db: Session,
    business: Business,
    items: List[dict],
) -> Tuple[float, float, float, List[OrderItem], List[str]]:
    subtotal = 0.0
    order_items: List[OrderItem] = []
    unavailable_notes: List[str] = []

    for entry in items:
        qty = max(1, int(entry.get("quantity", 1)))
        menu_item = None
        if entry.get("menu_item_id"):
            menu_item = find_menu_item(db, business.id, int(entry["menu_item_id"]))
        if not menu_item and entry.get("item_name"):
            menu_item = find_menu_item(db, business.id, str(entry["item_name"]))

        if not menu_item:
            unavailable_notes.append(f"{entry.get('item_name', 'Room type')} is not available at our hotel.")
            continue

        if not menu_item.is_available or menu_item.available_rooms <= 0:
            alt = f" Suggested alternatives: {menu_item.alternatives}." if menu_item.alternatives else ""
            unavailable_notes.append(f"{menu_item.name} is currently sold out.{alt}")
            continue

        line_sub = round(menu_item.price * qty, 2)
        subtotal += line_sub
        order_items.append(
            OrderItem(
                menu_item_id=menu_item.id,
                item_name=menu_item.name,
                quantity=qty,
                unit_price=menu_item.price,
                subtotal=line_sub,
            )
        )

    subtotal = round(subtotal, 2)
    tax_amount = round(subtotal * settings.TAX_RATE, 2)
    delivery_fee = business.delivery_charges if business.delivery_available else 0.0
    total_amount = round(subtotal + tax_amount + delivery_fee, 2)
    return subtotal, tax_amount, total_amount, order_items, unavailable_notes


def create_order_idempotent(
    db: Session,
    business: Business,
    payload: OrderCreate,
) -> Tuple[Order, bool]:
    """
    Create an order using backend-validated menu prices.
    Returns (order, created_new) to prevent duplicate orders on retried events.
    """
    if payload.idempotency_key:
        existing = (
            db.query(Order)
            .filter(
                Order.business_id == business.id,
                Order.idempotency_key == payload.idempotency_key,
            )
            .first()
        )
        if existing:
            return existing, False

    raw_items = [item.model_dump() for item in payload.items]
    subtotal, tax_amount, total_amount, order_items, unavailable_notes = calculate_order_totals(
        db, business, raw_items
    )

    if unavailable_notes:
        raise ValueError(" ".join(unavailable_notes))
    if not order_items:
        raise ValueError("No valid available menu items provided.")

    order = Order(
        business_id=business.id,
        call_id=payload.call_id,
        order_number=generate_order_number(db, business.id),
        idempotency_key=payload.idempotency_key,
        customer_name=payload.customer_name.strip(),
        customer_phone=payload.customer_phone.strip(),
        delivery_address=payload.delivery_address.strip() or "Standard Check-in",
        subtotal=subtotal,
        tax_amount=tax_amount,
        total_amount=total_amount,
        order_status="Pending",
        notes=payload.notes or "",
        conversation_summary=payload.conversation_summary or "",
        items=order_items,
    )
    db.add(order)

    # Decrement available room count in the database
    for oi in order_items:
        if oi.menu_item_id:
            room = db.query(MenuItem).filter(MenuItem.id == oi.menu_item_id).first()
            if room:
                room.available_rooms = max(0, room.available_rooms - 1)
                if room.available_rooms == 0:
                    room.is_available = False

    db.commit()
    db.refresh(order)
    return order, True


def restore_rooms_on_cancel(db: Session, order: Order) -> None:
    """Restore room inventory when a booking is cancelled."""
    for oi in order.items:
        if oi.menu_item_id:
            room = db.query(MenuItem).filter(MenuItem.id == oi.menu_item_id).first()
            if room:
                room.available_rooms = min(room.total_rooms, room.available_rooms + 1)
                if room.available_rooms > 0:
                    room.is_available = True


def serialize_order(order: Order) -> dict:
    return OrderOut.model_validate(order).model_dump(mode="json")
