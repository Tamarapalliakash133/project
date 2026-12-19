from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session, joinedload

from core.dependencies import get_active_business
from database.connection import get_db
from models.business import Business
from models.call import Call
from models.order import Order
from schemas.call import CallOut
from schemas.order import OrderOut
from services.analytics import (
    get_calls_summary,
    get_dashboard_stats,
    get_orders_summary,
    get_revenue_series,
)

router = APIRouter(prefix="/api/v1/dashboard", tags=["Dashboard"])


@router.get("/stats")
def dashboard_stats(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    return get_dashboard_stats(db, business.id, days=days)


@router.get("/revenue")
def dashboard_revenue(
    days: int = Query(default=14, ge=1, le=90),
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    return get_revenue_series(db, business.id, days=days)


@router.get("/calls-summary")
def dashboard_calls_summary(
    days: int = Query(default=14, ge=1, le=90),
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    return get_calls_summary(db, business.id, days=days)


@router.get("/orders-summary")
def dashboard_orders_summary(
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    return get_orders_summary(db, business.id)


@router.get("/recent-orders", response_model=list[OrderOut])
def dashboard_recent_orders(
    limit: int = Query(default=5, ge=1, le=50),
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    return (
        db.query(Order)
        .options(joinedload(Order.items))
        .filter(Order.business_id == business.id)
        .order_by(Order.created_at.desc())
        .limit(limit)
        .all()
    )


@router.get("/recent-calls", response_model=list[CallOut])
def dashboard_recent_calls(
    limit: int = Query(default=5, ge=1, le=50),
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    return (
        db.query(Call)
        .filter(Call.business_id == business.id)
        .order_by(Call.created_at.desc())
        .limit(limit)
        .all()
    )
