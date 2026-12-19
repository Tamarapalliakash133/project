from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel


class CallOut(BaseModel):
    id: int
    business_id: int
    agent_id: Optional[int] = None
    call_sid: str
    caller_number: str
    call_direction: str
    call_status: str
    duration: int
    transcript: str
    extracted_info: str
    recording_url: str
    order_generated: bool
    started_at: datetime
    ended_at: Optional[datetime] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class TranscriptEntry(BaseModel):
    role: str
    text: str
    timestamp: Optional[str] = None


class CallDetailOut(CallOut):
    parsed_transcript: List[Dict[str, Any]] = []
    parsed_extracted_info: Dict[str, Any] = {}
    associated_order_id: Optional[int] = None
    associated_order_number: Optional[str] = None
