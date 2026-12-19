from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import MenuItem
from app.schemas import MenuItemCreate, MenuItemOut, MenuItemUpdate
from app.websocket_manager import ws_manager

router = APIRouter(prefix="/api/menu", tags=["Menu"])


@router.get("", response_model=List[MenuItemOut])
def list_menu(available_only: Optional[bool] = None, db: Session = Depends(get_db)):
    query = db.query(MenuItem)
    if available_only is True:
        query = query.filter(MenuItem.is_available.is_(True))
    elif available_only is False:
        query = query.filter(MenuItem.is_available.is_(False))
    return query.order_by(MenuItem.category, MenuItem.name).all()


@router.post("", response_model=MenuItemOut, status_code=201)
async def create_menu_item(payload: MenuItemCreate, db: Session = Depends(get_db)):
    existing = db.query(MenuItem).filter(MenuItem.name.ilike(payload.name.strip())).first()
    if existing:
        raise HTTPException(status_code=400, detail="Menu item with this name already exists.")
    item = MenuItem(**payload.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    await ws_manager.broadcast("menu_updated", MenuItemOut.model_validate(item).model_dump(mode="json"))
    return item


@router.patch("/{item_id}", response_model=MenuItemOut)
async def update_menu_item(item_id: int, payload: MenuItemUpdate, db: Session = Depends(get_db)):
    item = db.query(MenuItem).filter(MenuItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Menu item not found.")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(item, field, value)

    db.commit()
    db.refresh(item)
    await ws_manager.broadcast("menu_updated", MenuItemOut.model_validate(item).model_dump(mode="json"))
    return item
