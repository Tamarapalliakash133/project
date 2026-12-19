from datetime import datetime
from typing import Any, Dict, Optional
from pydantic import BaseModel


class AgentBase(BaseModel):
    name: str = "Hotel Dining Concierge"
    system_prompt: str = ""
    greeting_message: str = (
        "Thank you for calling! I am your AI dining assistant. "
        "Would you like to hear today's menu or place an order?"
    )
    language: str = "en-IN"
    voice: str = "anushka"
    model: str = "google/gemini-2.5-flash"
    conversation_instructions: str = ""
    business_info: str = ""
    adapter_endpoint: str = ""


class AgentCreate(AgentBase):
    pass


class AgentUpdate(BaseModel):
    name: Optional[str] = None
    system_prompt: Optional[str] = None
    greeting_message: Optional[str] = None
    language: Optional[str] = None
    voice: Optional[str] = None
    model: Optional[str] = None
    conversation_instructions: Optional[str] = None
    business_info: Optional[str] = None
    adapter_endpoint: Optional[str] = None


class AgentOut(AgentBase):
    id: int
    business_id: int
    status: str
    last_active_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class AgentTestRequest(BaseModel):
    message: str
    session_id: Optional[str] = None
    caller_phone: str = "+919876543210"


class AgentTestResponse(BaseModel):
    session_id: str
    reply_text: str
    audio_url: Optional[str] = None
    extracted_state: Dict[str, Any] = {}
    order_created_id: Optional[int] = None
    order_number: Optional[str] = None
    call_ended: bool = False
