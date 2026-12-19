from datetime import datetime
from typing import List, Literal, Optional
from pydantic import BaseModel, Field

OrderStatus = Literal[
    "Pending",
    "Confirmed",
    "Preparing",
    "Out for delivery",
    "Delivered",
    "Cancelled",
]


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
    subtotal: float

    model_config = {"from_attributes": True}


class OrderCreate(BaseModel):
    customer_name: str
    customer_phone: str
    delivery_address: str = "Room Service"
    notes: str = ""
    conversation_summary: str = ""
    call_id: Optional[int] = None
    idempotency_key: Optional[str] = None
    items: List[OrderItemIn] = Field(min_length=1)


class OrderUpdate(BaseModel):
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    delivery_address: Optional[str] = None
    notes: Optional[str] = None
    order_status: Optional[OrderStatus] = None


class OrderStatusUpdate(BaseModel):
    order_status: OrderStatus


class OrderOut(BaseModel):
    id: int
    business_id: int
    call_id: Optional[int] = None
    order_number: str
    customer_name: str
    customer_phone: str
    delivery_address: str
    subtotal: float
    tax_amount: float
    total_amount: float
    order_status: str
    notes: str = ""
    conversation_summary: str = ""
    created_at: datetime
    updated_at: datetime
    items: List[OrderItemOut] = []

    model_config = {"from_attributes": True}
