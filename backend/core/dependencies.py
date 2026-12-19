from fastapi import Depends
from sqlalchemy.orm import Session

from database.connection import get_db
from models.business import Business


def get_active_business(db: Session = Depends(get_db)) -> Business:
    """
    Return the active business for the workspace without requiring login/signup.
    All queries remain isolated by business_id.
    """
    business = db.query(Business).order_by(Business.id.asc()).first()
    if not business:
        business = Business(
            name="The Grand Horizon Hotel",
            email="orders@grandhorizon.com",
            phone="+91-80-4000-1234",
            address="100 MG Road, Bengaluru 560001",
            timezone="Asia/Kolkata",
        )
        db.add(business)
        db.commit()
        db.refresh(business)
    return business
