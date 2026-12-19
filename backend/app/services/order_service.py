from typing import List, Optional, Tuple
from sqlalchemy.orm import Session

from app.config import settings
from app.models import MenuItem, Order, OrderItem
from app.schemas import OrderCreate, OrderOut


def generate_order_number(db: Session) -> str:
    last_order = db.query(Order).order_by(Order.id.desc()).first()
    next_num = 1001 if not last_order else 1001 + last_order.id
    return f"ORD-{next_num}"


def find_menu_item(db: Session, name_or_id: str | int) -> Optional[MenuItem]:
    if isinstance(name_or_id, int):
        return db.query(MenuItem).filter(MenuItem.id == name_or_id).first()
    query = str(name_or_id).strip().lower()
    exact = db.query(MenuItem).filter(MenuItem.name.ilike(query)).first()
    if exact:
        return exact
    return db.query(MenuItem).filter(MenuItem.name.ilike(f"%{query}%")).first()


def calculate_bill(db: Session, items: List[dict]) -> Tuple[float, float, float, List[OrderItem], List[str]]:
    """
    Validate items against the menu DB and calculate subtotal, tax, and total.
    Returns (subtotal, tax_amount, total_amount, order_items, unavailable_notes).
    """
    subtotal = 0.0
    order_items: List[OrderItem] = []
    unavailable_notes: List[str] = []

    for entry in items:
        qty = max(1, int(entry.get("quantity", 1)))
        menu_item = None
        if entry.get("menu_item_id"):
            menu_item = find_menu_item(db, int(entry["menu_item_id"]))
        if not menu_item and entry.get("item_name"):
            menu_item = find_menu_item(db, str(entry["item_name"]))

        if not menu_item:
            unavailable_notes.append(f"{entry.get('item_name', 'Unknown item')} is not on our menu.")
            continue

        if not menu_item.is_available:
            alt_msg = f" Try {menu_item.alternatives} instead." if menu_item.alternatives else ""
            unavailable_notes.append(f"{menu_item.name} is currently unavailable.{alt_msg}")
            continue

        line_total = round(menu_item.price * qty, 2)
        subtotal += line_total
        order_items.append(
            OrderItem(
                menu_item_id=menu_item.id,
                item_name=menu_item.name,
                quantity=qty,
                unit_price=menu_item.price,
                total_price=line_total,
            )
        )

    subtotal = round(subtotal, 2)
    tax_amount = round(subtotal * settings.TAX_RATE, 2)
    total_amount = round(subtotal + tax_amount, 2)
    return subtotal, tax_amount, total_amount, order_items, unavailable_notes


def create_order_in_db(db: Session, payload: OrderCreate) -> Order:
    raw_items = [item.model_dump() for item in payload.items]
    subtotal, tax_amount, total_amount, order_items, unavailable_notes = calculate_bill(db, raw_items)

    if unavailable_notes:
        raise ValueError(" ".join(unavailable_notes))
    if not order_items:
        raise ValueError("No valid available menu items found for this order.")

    order = Order(
        order_number=generate_order_number(db),
        customer_name=payload.customer_name.strip(),
        customer_phone=payload.customer_phone.strip(),
        order_type=payload.order_type.strip() or "Room Service",
        delivery_location=payload.delivery_location.strip() or "Room Service",
        subtotal=subtotal,
        tax_amount=tax_amount,
        total_amount=total_amount,
        status="Pending",
        source=payload.source,
        call_sid=payload.call_sid,
        special_instructions=payload.special_instructions or "",
        items=order_items,
    )
    db.add(order)
    db.commit()
    db.refresh(order)
    return order


def serialize_order(order: Order) -> dict:
    return OrderOut.model_validate(order).model_dump(mode="json")
