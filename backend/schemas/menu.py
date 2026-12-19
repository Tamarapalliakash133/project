from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class MenuItemBase(BaseModel):
    name: str
    description: str = ""
    category: str
    price: float = Field(gt=0)
    is_available: bool = True
    total_rooms: int = Field(default=5, ge=0)
    available_rooms: int = Field(default=5, ge=0)
    alternatives: str = ""


class MenuItemCreate(MenuItemBase):
    pass


class MenuItemUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    price: Optional[float] = Field(default=None, gt=0)
    is_available: Optional[bool] = None
    total_rooms: Optional[int] = Field(default=None, ge=0)
    available_rooms: Optional[int] = Field(default=None, ge=0)
    alternatives: Optional[str] = None


class MenuItemOut(MenuItemBase):
    id: int
    business_id: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class CategoryCreate(BaseModel):
    name: str
