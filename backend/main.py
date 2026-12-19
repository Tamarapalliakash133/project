import sys
from contextlib import asynccontextmanager
from pathlib import Path

_BACKEND_DIR = str(Path(__file__).resolve().parent)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from core.config import BASE_DIR, settings
from database.connection import Base, SessionLocal, engine
from database.seed import seed_database
from routers import agents, business, calls, dashboard, integrations, menu, orders
from websocket import dashboard as ws_dashboard
from websocket import exotel as ws_exotel

STATIC_DIR = BASE_DIR / "static"
FRONTEND_DIR = BASE_DIR.parent / "frontend"
STATIC_DIR.mkdir(parents=True, exist_ok=True)
(STATIC_DIR / "audio").mkdir(parents=True, exist_ok=True)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    # Ensure new inventory columns exist on pre-existing tables
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    if "menu_items" in insp.get_table_names():
        cols = {c["name"] for c in insp.get_columns("menu_items")}
        with engine.begin() as conn:
            if "total_rooms" not in cols:
                conn.execute(text("ALTER TABLE menu_items ADD COLUMN total_rooms INTEGER NOT NULL DEFAULT 5"))
            if "available_rooms" not in cols:
                conn.execute(text("ALTER TABLE menu_items ADD COLUMN available_rooms INTEGER NOT NULL DEFAULT 5"))
    db = SessionLocal()
    try:
        seed_database(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="VoiceOrder AI — SaaS Platform",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(dashboard.router)
app.include_router(orders.router)
app.include_router(calls.router)
app.include_router(agents.router)
app.include_router(menu.router)
app.include_router(business.router)
app.include_router(integrations.router)

app.include_router(ws_dashboard.router)
app.include_router(ws_exotel.router)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/api/v1/health")
def health_check():
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "currency_symbol": settings.CURRENCY_SYMBOL,
        "integrations": {
            "rapidrouter": settings.is_rapidrouter_configured,
            "exotel": settings.is_exotel_configured,
        },
    }


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
