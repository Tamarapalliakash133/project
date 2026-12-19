from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class MenuItemBase(BaseModel):
    name: str
    description: str = ""
    category: str
    price: float = Field(gt=0)
    is_available: bool = True
    alternatives: str = ""


class MenuItemCreate(MenuItemBase):
    pass


class MenuItemUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    price: Optional[float] = Field(default=None, gt=0)
    is_available: Optional[bool] = None
    alternatives: Optional[str] = None


class MenuItemOut(MenuItemBase):
    id: int
    business_id: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class CategoryCreate(BaseModel):
    name: str
