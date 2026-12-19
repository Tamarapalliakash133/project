from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import asc, desc, or_
from sqlalchemy.orm import Session, joinedload

from core.dependencies import get_active_business
from database.connection import get_db
from models.business import Business
from models.order import Order
from schemas.order import OrderCreate, OrderOut, OrderStatusUpdate, OrderUpdate
from services.order_service import create_order_idempotent, restore_rooms_on_cancel, serialize_order
from websocket.dashboard import dashboard_ws_manager

router = APIRouter(prefix="/api/v1/orders", tags=["Orders"])


@router.get("")
def list_orders(
    status: Optional[str] = None,
    search: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    sort_by: str = Query(default="created_at"),
    sort_dir: str = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    query = (
        db.query(Order)
        .options(joinedload(Order.items))
        .filter(Order.business_id == business.id)
    )

    if status and status.lower() != "all":
        query = query.filter(Order.order_status == status)

    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Order.order_number.ilike(term),
                Order.customer_name.ilike(term),
                Order.customer_phone.ilike(term),
                Order.delivery_address.ilike(term),
            )
        )

    if date_from:
        try:
            dt_from = datetime.fromisoformat(date_from)
            query = query.filter(Order.created_at >= dt_from)
        except ValueError:
            pass

    if date_to:
        try:
            dt_to = datetime.fromisoformat(date_to)
            query = query.filter(Order.created_at <= dt_to)
        except ValueError:
            pass

    sort_col = getattr(Order, sort_by, Order.created_at)
    order_fn = asc if sort_dir.lower() == "asc" else desc
    total = query.count()
    items = (
        query.order_by(order_fn(sort_col))
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return {
        "items": [OrderOut.model_validate(o) for o in items],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("", response_model=OrderOut, status_code=201)
async def create_order(
    payload: OrderCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    try:
        order, created_new = create_order_idempotent(db, business, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if created_new:
        await dashboard_ws_manager.broadcast(
            "new_order", serialize_order(order), business_id=business.id
        )
    return order


@router.get("/{order_id}", response_model=OrderOut)
def get_order(
    order_id: int,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    order = (
        db.query(Order)
        .options(joinedload(Order.items))
        .filter(Order.id == order_id, Order.business_id == business.id)
        .first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order


@router.patch("/{order_id}", response_model=OrderOut)
async def update_order(
    order_id: int,
    payload: OrderUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    order = (
        db.query(Order)
        .options(joinedload(Order.items))
        .filter(Order.id == order_id, Order.business_id == business.id)
        .first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")

    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(order, k, v)
    db.commit()
    db.refresh(order)

    await dashboard_ws_manager.broadcast(
        "order_updated", serialize_order(order), business_id=business.id
    )
    return order


@router.patch("/{order_id}/status", response_model=OrderOut)
async def update_order_status(
    order_id: int,
    payload: OrderStatusUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    order = (
        db.query(Order)
        .options(joinedload(Order.items))
        .filter(Order.id == order_id, Order.business_id == business.id)
        .first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")

    prev_status = order.order_status
    order.order_status = payload.order_status
    if payload.order_status == "Cancelled" and prev_status != "Cancelled":
        restore_rooms_on_cancel(db, order)
    db.commit()
    db.refresh(order)

    await dashboard_ws_manager.broadcast(
        "order_updated", serialize_order(order), business_id=business.id
    )
    return order


@router.delete("/{order_id}", status_code=204)
def delete_order(
    order_id: int,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    order = (
        db.query(Order)
        .filter(Order.id == order_id, Order.business_id == business.id)
        .first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    db.delete(order)
    db.commit()
