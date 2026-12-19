from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from database.connection import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Business(Base):
    __tablename__ = "businesses"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(160), nullable=False)
    email = Column(String(160), default="")
    phone = Column(String(40), default="")
    address = Column(Text, default="")
    timezone = Column(String(60), default="Asia/Kolkata")
    operating_hours_json = Column(Text, default="{}")
    delivery_available = Column(Boolean, default=True)
    delivery_charges = Column(Float, default=0.0)
    minimum_order_amount = Column(Float, default=0.0)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    phone_numbers = relationship("PhoneNumber", back_populates="business", cascade="all, delete-orphan")
    agents = relationship("Agent", back_populates="business", cascade="all, delete-orphan")
    calls = relationship("Call", back_populates="business", cascade="all, delete-orphan")
    orders = relationship("Order", back_populates="business", cascade="all, delete-orphan")
    menu_items = relationship("MenuItem", back_populates="business", cascade="all, delete-orphan")


class PhoneNumber(Base):
    __tablename__ = "phone_numbers"

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    exotel_account_sid = Column(String(120), default="")
    exotel_api_key_enc = Column(String(255), default="")
    exotel_api_token_enc = Column(String(255), default="")
    exotel_number = Column(String(40), default="")
    exotel_app_id = Column(String(120), default="")
    landing_flow = Column(String(120), default="Voicebot Flow")
    websocket_endpoint = Column(String(255), default="")
    integration_status = Column(String(40), default="Not Configured")
    last_connected_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    business = relationship("Business", back_populates="phone_numbers")
