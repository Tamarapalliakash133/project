import json
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from core.dependencies import get_active_business
from database.connection import get_db
from models.business import Business
from models.call import Call
from models.order import Order
from schemas.call import CallDetailOut, CallOut
from schemas.order import OrderOut

router = APIRouter(prefix="/api/v1/calls", tags=["Calls"])


@router.get("")
def list_calls(
    status: Optional[str] = None,
    search: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    query = db.query(Call).filter(Call.business_id == business.id)
    if status and status.lower() != "all":
        query = query.filter(Call.call_status == status)
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(Call.call_sid.ilike(term), Call.caller_number.ilike(term))
        )

    total = query.count()
    items = (
        query.order_by(Call.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {
        "items": [CallOut.model_validate(c) for c in items],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/{call_id}", response_model=CallDetailOut)
def get_call_detail(
    call_id: int,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    call = (
        db.query(Call)
        .filter(Call.id == call_id, Call.business_id == business.id)
        .first()
    )
    if not call:
        raise HTTPException(status_code=404, detail="Call not found.")

    order = (
        db.query(Order)
        .filter(Order.call_id == call.id, Order.business_id == business.id)
        .first()
    )
    out = CallDetailOut.model_validate(call)
    out.parsed_transcript = json.loads(call.transcript or "[]")
    out.parsed_extracted_info = json.loads(call.extracted_info or "{}")
    if order:
        out.associated_order_id = order.id
        out.associated_order_number = order.order_number
    return out


@router.get("/{call_id}/transcript")
def get_call_transcript(
    call_id: int,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    call = (
        db.query(Call)
        .filter(Call.id == call_id, Call.business_id == business.id)
        .first()
    )
    if not call:
        raise HTTPException(status_code=404, detail="Call not found.")
    return {"call_id": call.id, "transcript": json.loads(call.transcript or "[]")}


@router.get("/{call_id}/recording")
def get_call_recording(
    call_id: int,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    call = (
        db.query(Call)
        .filter(Call.id == call_id, Call.business_id == business.id)
        .first()
    )
    if not call:
        raise HTTPException(status_code=404, detail="Call not found.")
    return {"call_id": call.id, "recording_url": call.recording_url or None}


@router.get("/{call_id}/order", response_model=Optional[OrderOut])
def get_call_order(
    call_id: int,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    order = (
        db.query(Order)
        .options(joinedload(Order.items))
        .filter(Order.call_id == call_id, Order.business_id == business.id)
        .first()
    )
    return order
