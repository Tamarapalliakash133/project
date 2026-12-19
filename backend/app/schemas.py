from datetime import datetime
from typing import List, Literal, Optional
from pydantic import BaseModel, Field

OrderStatus = Literal["Pending", "Preparing", "Ready", "Completed"]


class MenuItemBase(BaseModel):
    name: str
    category: str
    description: str = ""
    price: float = Field(gt=0)
    is_available: bool = True
    alternatives: str = ""
    dietary_tag: str = "Veg"
    prep_time_mins: int = 15


class MenuItemCreate(MenuItemBase):
    pass


class MenuItemUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    price: Optional[float] = Field(default=None, gt=0)
    is_available: Optional[bool] = None
    alternatives: Optional[str] = None
    dietary_tag: Optional[str] = None
    prep_time_mins: Optional[int] = None


class MenuItemOut(MenuItemBase):
    id: int

    model_config = {"from_attributes": True}


class OrderItemIn(BaseModel):
    menu_item_id: Optional[int] = None
    item_name: str
    quantity: int = Field(ge=1)


class OrderItemOut(BaseModel):
    id: int
    menu_item_id: Optional[int] = None
    item_name: str
    quantity: int
    unit_price: float
    total_price: float

    model_config = {"from_attributes": True}


class OrderCreate(BaseModel):
    customer_name: str
    customer_phone: str
    order_type: str = "Room Service"
    delivery_location: str = "Room Service"
    special_instructions: str = ""
    source: str = "AI Voice Call"
    call_sid: Optional[str] = None
    items: List[OrderItemIn] = Field(min_length=1)


class OrderStatusUpdate(BaseModel):
    status: OrderStatus


class OrderOut(BaseModel):
    id: int
    order_number: str
    customer_name: str
    customer_phone: str
    order_type: str
    delivery_location: str
    subtotal: float
    tax_amount: float
    total_amount: float
    status: str
    source: str
    call_sid: Optional[str] = None
    special_instructions: Optional[str] = ""
    created_at: datetime
    updated_at: datetime
    items: List[OrderItemOut] = []

    model_config = {"from_attributes": True}


class SimulateVoiceRequest(BaseModel):
    session_id: Optional[str] = None
    caller_phone: str = "+919876543210"
    message: str


class SimulateVoiceResponse(BaseModel):
    session_id: str
    reply_text: str
    audio_url: Optional[str] = None
    order_created: Optional[OrderOut] = None
    call_ended: bool = False
    extracted_state: dict = {}
