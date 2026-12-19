import json
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from core.dependencies import get_active_business
from database.connection import get_db
from models.business import Business
from schemas.business import (
    BusinessHoursUpdate,
    BusinessOut,
    BusinessUpdate,
    DeliverySettingsUpdate,
)

router = APIRouter(prefix="/api/v1/business", tags=["Business"])


@router.get("", response_model=BusinessOut)
def get_business(business: Business = Depends(get_active_business)):
    return business


@router.patch("", response_model=BusinessOut)
def update_business(
    payload: BusinessUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(business, k, v)
    db.commit()
    db.refresh(business)
    return business


@router.get("/hours")
def get_business_hours(business: Business = Depends(get_active_business)):
    return {"hours": json.loads(business.operating_hours_json or "{}")}


@router.put("/hours")
def update_business_hours(
    payload: BusinessHoursUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    business.operating_hours_json = json.dumps(payload.hours)
    db.commit()
    return {"hours": payload.hours}


@router.get("/delivery")
def get_delivery_settings(business: Business = Depends(get_active_business)):
    return {
        "delivery_available": business.delivery_available,
        "delivery_charges": business.delivery_charges,
        "minimum_order_amount": business.minimum_order_amount,
    }


@router.put("/delivery")
def update_delivery_settings(
    payload: DeliverySettingsUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    business.delivery_available = payload.delivery_available
    business.delivery_charges = payload.delivery_charges
    business.minimum_order_amount = payload.minimum_order_amount
    db.commit()
    return payload.model_dump()
