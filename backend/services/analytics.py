from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Dict, List
from sqlalchemy.orm import Session

from models.agent import Agent
from models.call import Call
from models.order import Order


def get_dashboard_stats(db: Session, business_id: int, days: int = 30) -> Dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    calls = db.query(Call).filter(Call.business_id == business_id, Call.created_at >= since).all()
    orders = db.query(Order).filter(Order.business_id == business_id, Order.created_at >= since).all()
    agent = db.query(Agent).filter(Agent.business_id == business_id).first()

    total_calls = len(calls)
    answered_calls = sum(1 for c in calls if c.call_status in ("Answered", "Completed"))
    missed_calls = sum(1 for c in calls if c.call_status == "Missed")
    failed_calls = sum(1 for c in calls if c.call_status == "Failed")

    total_orders = len(orders)
    pending_orders = sum(1 for o in orders if o.order_status == "Pending")
    confirmed_orders = sum(
        1 for o in orders if o.order_status in ("Confirmed", "Preparing", "Out for delivery", "Delivered")
    )
    total_revenue = round(
        sum(o.total_amount for o in orders if o.order_status != "Cancelled"),
        2,
    )
    avg_duration = round(sum(c.duration for c in calls) / total_calls, 1) if total_calls else 0.0
    conversion_rate = round((total_orders / answered_calls) * 100, 1) if answered_calls else 0.0

    return {
        "total_incoming_calls": total_calls,
        "answered_calls": answered_calls,
        "missed_calls": missed_calls,
        "failed_calls": failed_calls,
        "total_orders": total_orders,
        "pending_orders": pending_orders,
        "confirmed_orders": confirmed_orders,
        "total_revenue": total_revenue,
        "average_call_duration": avg_duration,
        "order_conversion_rate": conversion_rate,
        "agent_status": agent.status if agent else "offline",
        "date_range_days": days,
    }


def get_revenue_series(db: Session, business_id: int, days: int = 14) -> List[Dict]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    orders = (
        db.query(Order)
        .filter(Order.business_id == business_id, Order.created_at >= since, Order.order_status != "Cancelled")
        .all()
    )
    buckets = defaultdict(lambda: {"revenue": 0.0, "orders": 0})
    for o in orders:
        day_key = o.created_at.strftime("%Y-%m-%d")
        buckets[day_key]["revenue"] += o.total_amount
        buckets[day_key]["orders"] += 1

    result = []
    for i in range(days - 1, -1, -1):
        d = (datetime.now(timezone.utc) - timedelta(days=i)).strftime("%Y-%m-%d")
        result.append({"date": d, "revenue": round(buckets[d]["revenue"], 2), "orders": buckets[d]["orders"]})
    return result


def get_calls_summary(db: Session, business_id: int, days: int = 14) -> List[Dict]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    calls = db.query(Call).filter(Call.business_id == business_id, Call.created_at >= since).all()
    buckets = defaultdict(lambda: {"total": 0, "answered": 0, "missed": 0, "failed": 0})
    for c in calls:
        d = c.created_at.strftime("%Y-%m-%d")
        buckets[d]["total"] += 1
        if c.call_status in ("Answered", "Completed"):
            buckets[d]["answered"] += 1
        elif c.call_status == "Missed":
            buckets[d]["missed"] += 1
        elif c.call_status == "Failed":
            buckets[d]["failed"] += 1

    result = []
    for i in range(days - 1, -1, -1):
        d = (datetime.now(timezone.utc) - timedelta(days=i)).strftime("%Y-%m-%d")
        result.append({"date": d, **buckets[d]})
    return result


def get_orders_summary(db: Session, business_id: int) -> List[Dict]:
    orders = db.query(Order).filter(Order.business_id == business_id).all()
    counts = defaultdict(int)
    for o in orders:
        counts[o.order_status] += 1
    statuses = ["Pending", "Confirmed", "Preparing", "Out for delivery", "Delivered", "Cancelled"]
    return [{"status": st, "count": counts[st]} for st in statuses]
