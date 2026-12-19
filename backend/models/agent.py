from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from database.connection import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Agent(Base):
    __tablename__ = "agents"

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(120), nullable=False, default="Hotel Dining Concierge")
    system_prompt = Column(Text, default="")
    greeting_message = Column(
        Text,
        default="Thank you for calling! I am your AI dining assistant. Would you like to hear today's menu or place an order?",
    )
    language = Column(String(30), default="en-IN")
    voice = Column(String(60), default="anushka")
    model = Column(String(100), default="google/gemini-2.5-flash")
    conversation_instructions = Column(Text, default="")
    business_info = Column(Text, default="")
    adapter_endpoint = Column(String(255), default="")
    status = Column(String(30), default="active", nullable=False)
    last_active_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    business = relationship("Business", back_populates="agents")
    calls = relationship("Call", back_populates="agent")
