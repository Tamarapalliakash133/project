from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import Order
from app.schemas import OrderCreate, OrderOut, OrderStatusUpdate
from app.services.order_service import create_order_in_db, serialize_order
from app.websocket_manager import ws_manager

router = APIRouter(prefix="/api/orders", tags=["Orders"])


@router.get("", response_model=List[OrderOut])
def list_orders(
    status: Optional[str] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
):
    query = db.query(Order).options(joinedload(Order.items))
    if status and status.lower() != "all":
        query = query.filter(Order.status == status)
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Order.order_number.ilike(term),
                Order.customer_name.ilike(term),
                Order.customer_phone.ilike(term),
                Order.delivery_location.ilike(term),
            )
        )
    return query.order_by(Order.created_at.desc()).all()


@router.get("/stats")
def order_stats(db: Session = Depends(get_db)):
    orders = db.query(Order).all()
    counts = {
        "total": len(orders),
        "Pending": 0,
        "Preparing": 0,
        "Ready": 0,
        "Completed": 0,
        "revenue": 0.0,
    }
    for o in orders:
        if o.status in counts:
            counts[o.status] += 1
        counts["revenue"] += o.total_amount
    counts["revenue"] = round(counts["revenue"], 2)
    return counts


@router.get("/{order_id}", response_model=OrderOut)
def get_order(order_id: int, db: Session = Depends(get_db)):
    order = db.query(Order).options(joinedload(Order.items)).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order


@router.post("", response_model=OrderOut, status_code=201)
async def create_order(payload: OrderCreate, db: Session = Depends(get_db)):
    try:
        order = create_order_in_db(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    serialized = serialize_order(order)
    await ws_manager.broadcast("order_created", serialized)
    return order


@router.patch("/{order_id}/status", response_model=OrderOut)
async def update_order_status(
    order_id: int,
    payload: OrderStatusUpdate,
    db: Session = Depends(get_db),
):
    order = db.query(Order).options(joinedload(Order.items)).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")

    order.status = payload.status
    db.commit()
    db.refresh(order)

    serialized = serialize_order(order)
    await ws_manager.broadcast("order_updated", serialized)
    return order
