from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from core.dependencies import get_active_business
from database.connection import get_db
from models.business import Business
from models.menu import MenuItem
from schemas.menu import CategoryCreate, MenuItemCreate, MenuItemOut, MenuItemUpdate

router = APIRouter(prefix="/api/v1/menu", tags=["Menu"])


@router.get("/categories")
def list_categories(
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    rows = (
        db.query(MenuItem.category)
        .filter(MenuItem.business_id == business.id)
        .distinct()
        .order_by(MenuItem.category.asc())
        .all()
    )
    return [r[0] for r in rows]


@router.post("/categories", status_code=201)
def create_category(payload: CategoryCreate):
    return {"name": payload.name.strip()}


@router.get("", response_model=list[MenuItemOut])
def list_menu(
    category: Optional[str] = None,
    search: Optional[str] = None,
    available_only: Optional[bool] = None,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    query = db.query(MenuItem).filter(MenuItem.business_id == business.id)
    if category and category.lower() != "all":
        query = query.filter(MenuItem.category == category)
    if search:
        query = query.filter(MenuItem.name.ilike(f"%{search.strip()}%"))
    if available_only is True:
        query = query.filter(MenuItem.is_available.is_(True))
    elif available_only is False:
        query = query.filter(MenuItem.is_available.is_(False))
    return query.order_by(MenuItem.category.asc(), MenuItem.name.asc()).all()


@router.post("", response_model=MenuItemOut, status_code=201)
def create_menu_item(
    payload: MenuItemCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    existing = (
        db.query(MenuItem)
        .filter(MenuItem.business_id == business.id, MenuItem.name.ilike(payload.name.strip()))
        .first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="Menu item with this name already exists.")

    item = MenuItem(business_id=business.id, **payload.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.get("/{item_id}", response_model=MenuItemOut)
def get_menu_item(
    item_id: int,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    item = (
        db.query(MenuItem)
        .filter(MenuItem.id == item_id, MenuItem.business_id == business.id)
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail="Menu item not found.")
    return item


@router.patch("/{item_id}", response_model=MenuItemOut)
def update_menu_item(
    item_id: int,
    payload: MenuItemUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    item = (
        db.query(MenuItem)
        .filter(MenuItem.id == item_id, MenuItem.business_id == business.id)
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail="Menu item not found.")

    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(item, k, v)
    db.commit()
    db.refresh(item)
    return item


@router.delete("/{item_id}", status_code=204)
def delete_menu_item(
    item_id: int,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    item = (
        db.query(MenuItem)
        .filter(MenuItem.id == item_id, MenuItem.business_id == business.id)
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail="Menu item not found.")
    db.delete(item)
    db.commit()
