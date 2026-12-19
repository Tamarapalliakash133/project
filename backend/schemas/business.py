from datetime import datetime
from typing import Any, Dict, Optional
from pydantic import BaseModel


class BusinessOut(BaseModel):
    id: int
    name: str
    email: str
    phone: str
    address: str
    timezone: str
    operating_hours_json: str
    delivery_available: bool
    delivery_charges: float
    minimum_order_amount: float
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class BusinessUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    timezone: Optional[str] = None
    delivery_available: Optional[bool] = None
    delivery_charges: Optional[float] = None
    minimum_order_amount: Optional[float] = None


class BusinessHoursUpdate(BaseModel):
    hours: Dict[str, Any]


class DeliverySettingsUpdate(BaseModel):
    delivery_available: bool
    delivery_charges: float = 0.0
    minimum_order_amount: float = 0.0


class ExotelConfigIn(BaseModel):
    exotel_account_sid: str
    exotel_api_key: Optional[str] = None
    exotel_api_token: Optional[str] = None
    exotel_number: str
    exotel_app_id: str = ""
    landing_flow: str = "Voicebot Flow"


class ExotelConfigOut(BaseModel):
    exotel_account_sid: str
    exotel_number: str
    exotel_app_id: str
    landing_flow: str
    websocket_endpoint: str
    integration_status: str
    has_api_key: bool
    has_api_token: bool
    connected_agent_name: Optional[str] = None
    last_connected_at: Optional[datetime] = None
