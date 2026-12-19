import json
from sqlalchemy.orm import Session

from core.config import settings
from models.agent import Agent
from models.business import Business, PhoneNumber
from models.menu import MenuItem

DEFAULT_HOURS = {
    "monday": {"open": "07:00", "close": "23:00", "closed": False},
    "tuesday": {"open": "07:00", "close": "23:00", "closed": False},
    "wednesday": {"open": "07:00", "close": "23:00", "closed": False},
    "thursday": {"open": "07:00", "close": "23:00", "closed": False},
    "friday": {"open": "07:00", "close": "23:30", "closed": False},
    "saturday": {"open": "07:00", "close": "23:30", "closed": False},
    "sunday": {"open": "07:00", "close": "23:00", "closed": False},
}

DEFAULT_MENU = [
    ("Paneer Tikka", "Starters", "Char-grilled cottage cheese cubes marinated in spiced yogurt.", 320.0, True, "Crispy Corn, Veg Spring Rolls"),
    ("Veg Spring Rolls", "Starters", "Crispy golden rolls stuffed with spiced julienned vegetables.", 240.0, True, "Crispy Corn, Paneer Tikka"),
    ("Chicken 65", "Starters", "Crispy South Indian spiced fried chicken bites.", 360.0, True, "Butter Chicken"),
    ("Crispy Corn", "Starters", "Golden fried sweet corn tossed with scallions and black pepper.", 260.0, True, "Paneer Tikka, Veg Spring Rolls"),
    ("Mushroom Tikka", "Starters", "Tandoor-roasted button mushrooms with bell peppers.", 290.0, False, "Paneer Tikka, Crispy Corn"),
    ("Butter Chicken", "Main Course", "Tender tandoori chicken simmered in rich tomato-butter gravy.", 440.0, True, "Chicken Tikka Masala"),
    ("Chicken Tikka Masala", "Main Course", "Char-grilled chicken tikka cooked in spiced onion-tomato masala.", 430.0, True, "Butter Chicken"),
    ("Paneer Butter Masala", "Main Course", "Soft paneer cubes in a creamy spiced tomato and cashew gravy.", 380.0, True, "Dal Makhani"),
    ("Dal Makhani", "Main Course", "Slow-cooked black lentils finished with cream and butter.", 310.0, True, "Paneer Butter Masala"),
    ("Hyderabadi Chicken Biryani", "Breads & Rice", "Aromatic basmati rice layered with spiced chicken and saffron.", 420.0, True, "Veg Dum Biryani, Jeera Rice"),
    ("Veg Dum Biryani", "Breads & Rice", "Fragrant basmati rice cooked with seasonal vegetables and herbs.", 340.0, True, "Jeera Rice"),
    ("Jeera Rice", "Breads & Rice", "Steamed basmati rice tempered with roasted cumin seeds and ghee.", 190.0, True, "Veg Dum Biryani"),
    ("Garlic Naan", "Breads & Rice", "Tandoor-baked flatbread brushed with roasted garlic butter.", 90.0, True, "Butter Roti, Tandoori Roti"),
    ("Butter Roti", "Breads & Rice", "Whole wheat tandoori roti topped with melted butter.", 60.0, True, "Garlic Naan, Tandoori Roti"),
    ("Tandoori Roti", "Breads & Rice", "Traditional whole wheat flatbread baked in a clay tandoor.", 50.0, True, "Butter Roti, Garlic Naan"),
    ("Masala Chai", "Beverages", "Freshly brewed Indian spiced tea with cardamom and ginger.", 95.0, True, "Cold Coffee, Fresh Lime Soda"),
    ("Cold Coffee", "Beverages", "Chilled blended espresso with creamy milk and chocolate drizzle.", 170.0, True, "Masala Chai, Fresh Lime Soda"),
    ("Fresh Lime Soda", "Beverages", "Chilled sparkling lime drink (sweet or salted).", 120.0, True, "Cold Coffee, Masala Chai"),
    ("Mango Lassi", "Beverages", "Chilled creamy yogurt smoothie blended with Alphonso mango.", 160.0, False, "Fresh Lime Soda, Cold Coffee"),
    ("Gulab Jamun", "Desserts", "Warm milk-solid dumplings soaked in cardamom rose syrup (2 pcs).", 150.0, True, "Chocolate Brownie, Ice Cream Sundae"),
    ("Chocolate Brownie", "Desserts", "Warm fudgy walnut brownie served with vanilla ice cream.", 220.0, True, "Gulab Jamun, Ice Cream Sundae"),
    ("Ice Cream Sundae", "Desserts", "Two scoops of vanilla & chocolate ice cream with hot fudge and nuts.", 200.0, True, "Chocolate Brownie, Gulab Jamun"),
]


def seed_database(db: Session) -> None:
    """Seed initial business, voice agent, Exotel config, and menu items (no fake orders)."""
    business = db.query(Business).order_by(Business.id.asc()).first()
    if not business:
        business = Business(
            name="The Grand Horizon Hotel",
            email="orders@grandhorizon.com",
            phone="+91-80-4000-1234",
            address="100 MG Road, Bengaluru 560001",
            timezone="Asia/Kolkata",
            operating_hours_json=json.dumps(DEFAULT_HOURS),
            delivery_available=True,
            delivery_charges=0.0,
            minimum_order_amount=150.0,
        )
        db.add(business)
        db.commit()
        db.refresh(business)

    if db.query(Agent).filter(Agent.business_id == business.id).count() == 0:
        agent = Agent(
            business_id=business.id,
            name="Horizon AI Concierge",
            system_prompt=(
                "You are a warm, polite AI voice ordering assistant. Speak strictly in English. "
                "Answer questions about the menu, suggest alternatives for unavailable items, "
                "collect customer name, phone, items, quantities, and exact full delivery address "
                "(house/flat, street, area, landmark), read back the total bill in rupees, and ask for confirmation."
            ),
            greeting_message=(
                f"Thank you for calling {business.name}. I am your AI dining assistant. "
                "Would you like to hear today's menu or place an order?"
            ),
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

    existing_names = {
        m.name.lower()
        for m in db.query(MenuItem.name).filter(MenuItem.business_id == business.id).all()
    }
    added = False
    for name, category, desc, price, avail, alts in DEFAULT_MENU:
        if name.lower() not in existing_names:
            db.add(
                MenuItem(
                    business_id=business.id,
                    name=name,
                    category=category,
                    description=desc,
                    price=price,
                    is_available=avail,
                    alternatives=alts,
                )
            )
            added = True
    if added:
        db.commit()
