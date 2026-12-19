from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from database.connection import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Call(Base):
    __tablename__ = "calls"

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    call_sid = Column(String(120), unique=True, nullable=False, index=True)
    caller_number = Column(String(40), nullable=False, default="")
    call_direction = Column(String(20), default="inbound", nullable=False)
    call_status = Column(String(30), default="Initiated", nullable=False, index=True)
    duration = Column(Integer, default=0, nullable=False)
    transcript = Column(Text, default="[]", nullable=False)
    extracted_info = Column(Text, default="{}", nullable=False)
    recording_url = Column(String(300), default="")
    order_generated = Column(Boolean, default=False, nullable=False)
    started_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    ended_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    business = relationship("Business", back_populates="calls")
    agent = relationship("Agent", back_populates="calls")
    orders = relationship("Order", back_populates="call")
