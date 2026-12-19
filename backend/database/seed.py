import json
from sqlalchemy.orm import Session

from core.config import settings
from models.agent import Agent
from models.business import Business, PhoneNumber
from models.menu import MenuItem

DEFAULT_HOURS = {
    "monday": {"open": "00:00", "close": "23:59", "closed": False},
    "tuesday": {"open": "00:00", "close": "23:59", "closed": False},
    "wednesday": {"open": "00:00", "close": "23:59", "closed": False},
    "thursday": {"open": "00:00", "close": "23:59", "closed": False},
    "friday": {"open": "00:00", "close": "23:59", "closed": False},
    "saturday": {"open": "00:00", "close": "23:59", "closed": False},
    "sunday": {"open": "00:00", "close": "23:59", "closed": False},
}

DEFAULT_ROOMS = [
    ("Standard Single Room", "Standard", "Cozy room with 1 queen bed, high-speed Wi-Fi, and complimentary breakfast.", 2500.0, True, "Standard Double Room, Deluxe King Room"),
    ("Standard Double Room", "Standard", "Comfortable room with 2 double beds, work desk, and city view.", 3200.0, True, "Deluxe King Room, Standard Single Room"),
    ("Deluxe King Room", "Deluxe", "Spacious room with king-size bed, rain shower, mini-bar, and balcony.", 4500.0, True, "Deluxe Twin Room, Executive Suite"),
    ("Deluxe Twin Room", "Deluxe", "Elegant room with twin beds, lounge seating, and pool view.", 4600.0, True, "Deluxe King Room, Junior Suite"),
    ("Deluxe Sea View Room", "Deluxe", "Premium ocean-facing deluxe room with private balcony.", 5500.0, False, "Deluxe King Room, Executive Suite"),
    ("Junior Suite", "Suite", "Open-plan suite with separate seating area, king bed, and bathtub.", 6500.0, True, "Executive Suite, Deluxe King Room"),
    ("Family Connecting Room", "Suite", "Two interconnecting rooms ideal for families, sleeps up to 4 guests.", 6800.0, True, "Executive Suite, Deluxe Twin Room"),
    ("Executive Suite", "Suite", "Luxury suite with living room, workspace, club lounge access, and breakfast.", 7500.0, True, "Junior Suite, Garden Pool Villa"),
    ("Garden Pool Villa", "Villa", "Private standalone villa with plunge pool, garden patio, and butler service.", 12000.0, True, "Executive Suite"),
    ("Presidential Suite", "Villa", "Top-floor two-bedroom penthouse suite with panoramic terrace and dining area.", 15000.0, False, "Garden Pool Villa, Executive Suite"),
]


def seed_database(db: Session) -> None:
    """Seed initial hotel business, room booking voice agent, Exotel config, and room inventory."""
    business = db.query(Business).order_by(Business.id.asc()).first()
    if not business:
        business = Business(
            name="The Grand Horizon Hotel",
            email="reservations@grandhorizon.com",
            phone="+91-80-4000-1234",
            address="100 MG Road, Bengaluru 560001",
            timezone="Asia/Kolkata",
            operating_hours_json=json.dumps(DEFAULT_HOURS),
            delivery_available=True,
            delivery_charges=0.0,
            minimum_order_amount=0.0,
        )
        db.add(business)
        db.commit()
        db.refresh(business)

    agent = db.query(Agent).filter(Agent.business_id == business.id).first()
    room_greeting = (
        f"Thank you for calling {business.name}. "
        "Which language would you prefer to speak in — English, Hindi, Telugu, Tamil, or Kannada?"
    )
    room_prompt = (
        "You are a warm, polite hotel front-desk reservations agent. "
        "First ask the caller which language they prefer, then speak ONLY in that chosen language for the entire call. "
        "Share available room types, bed capacities, and nightly rates, suggest alternatives if sold out or too small for the group, "
        "collect one booking detail at a time: never ask two questions in one reply. "
        "Ask for room type, check-in date, nights, guest count, guest name, and confirmation in separate turns."
    )
    if not agent:
        agent = Agent(
            business_id=business.id,
            name="Hotel Room Booking Concierge",
            system_prompt=room_prompt,
            greeting_message=room_greeting,
            language="en-IN",
            voice=settings.RAPIDROUTER_TTS_VOICE,
            model=settings.RAPIDROUTER_LLM_MODEL,
            conversation_instructions="Keep responses under 3 sentences and natural for voice calls.",
            business_info=f"{business.name}, {business.address}",
            adapter_endpoint=settings.AGENT_ENDPOINT or f"{settings.RAPIDROUTER_BASE_URL}/chat/completions",
            status="active",
        )
        db.add(agent)
        db.commit()
    elif "dining assistant" in (agent.greeting_message or "").lower() or "which language" not in (agent.greeting_message or "").lower():
        agent.name = "Hotel Room Booking Concierge"
        agent.greeting_message = room_greeting
        agent.system_prompt = room_prompt
        db.commit()

    if db.query(PhoneNumber).filter(PhoneNumber.business_id == business.id).count() == 0:
        ws_url = settings.BASE_URL.replace("http://", "ws://").replace("https://", "wss://").rstrip("/")
        phone = PhoneNumber(
            business_id=business.id,
            exotel_account_sid="" if "your_exotel" in settings.EXOTEL_ACCOUNT_SID else settings.EXOTEL_ACCOUNT_SID,
            exotel_api_key_enc="" if "your_exotel" in settings.EXOTEL_API_KEY else settings.EXOTEL_API_KEY,
            exotel_api_token_enc="" if "your_exotel" in settings.EXOTEL_API_TOKEN else settings.EXOTEL_API_TOKEN,
            exotel_number="" if "your_exotel" in settings.effective_exotel_number else settings.effective_exotel_number,
            exotel_app_id=settings.EXOTEL_APP_ID,
            landing_flow="Voicebot Flow",
            websocket_endpoint=f"{ws_url}/ws/exotel/media",
            integration_status="Connected" if settings.is_exotel_configured else "Not Configured",
        )
        db.add(phone)
        db.commit()

    # Transition legacy restaurant menu items if present
    has_legacy_food = (
        db.query(MenuItem)
        .filter(MenuItem.business_id == business.id, MenuItem.name == "Paneer Tikka")
        .first()
    )
    if has_legacy_food:
        db.query(MenuItem).filter(MenuItem.business_id == business.id).delete()
        db.commit()

    existing_names = {
        m.name.lower()
        for m in db.query(MenuItem.name).filter(MenuItem.business_id == business.id).all()
    }
    added = False
    for name, category, desc, price, avail, alts in DEFAULT_ROOMS:
        if name.lower() not in existing_names:
            room_count = 5 if avail else 0
            db.add(
                MenuItem(
                    business_id=business.id,
                    name=name,
                    category=category,
                    description=desc,
                    price=price,
                    is_available=avail,
                    total_rooms=5,
                    available_rooms=room_count,
                    alternatives=alts,
                )
            )
            added = True
    if added:
        db.commit()
