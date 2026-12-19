# AI-Powered Hotel Voice Ordering and Management System

An end-to-end hotel voice ordering platform powered by **Exotel** (inbound telephony), **Sarvam AI** (Speech-to-Text & Text-to-Speech), **Google Gemini Flash** (conversational AI receptionist), **FastAPI + SQLite** (backend & database), and an **HTML/CSS/JS** real-time staff management dashboard.

## Project Structure

```
akash/
├── backend/
│   ├── .env                 # Put your API keys here
│   ├── .env.example         # Template environment variables
│   ├── requirements.txt     # Python dependencies
│   └── app/
│       ├── main.py          # FastAPI entrypoint, WebSocket & static serving
│       ├── config.py        # Pydantic settings loader
│       ├── database.py      # SQLAlchemy engine & session
│       ├── models.py        # MenuItem, Order, OrderItem, CallSession models
│       ├── schemas.py       # Pydantic request/response schemas
│       ├── seed.py          # Initial hotel menu & sample orders
│       ├── websocket_manager.py
│       ├── routers/
│       │   ├── orders.py    # Order CRUD & status transitions
│       │   ├── menu.py      # Menu CRUD & availability toggle
│       │   └── voice.py     # Exotel webhooks & AI voice simulator
│       └── services/
│           ├── exotel_service.py
│           ├── gemini_service.py
│           ├── sarvam_service.py
│           └── order_service.py
└── frontend/
    ├── index.html           # Staff dashboard & AI Call Simulator UI
    ├── styles.css
    └── app.js
```

## Setup & Running

1. **Create a virtual environment and install dependencies:**
   ```powershell
   cd backend
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **Configure API keys in `backend/.env`:**
   - `RAPIDROUTER_API_KEY`: Single unified key from [rapidrouter.ai](https://rapidrouter.ai/) for **LLM** (`/chat/completions`), **STT** (`/audio/transcriptions`), and **TTS** (`/audio/speech`)
   - *(Optional direct fallback)* `GEMINI_API_KEY` and `SARVAM_API_KEY` if not using RapidRouter
   - `EXOTEL_ACCOUNT_SID`, `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, `EXOTEL_CALLER_ID`: From Exotel Dashboard
   - `BASE_URL`: Your public HTTPS URL (e.g. ngrok URL) when receiving live Exotel webhooks

3. **Run the FastAPI server:**
   ```powershell
   uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```

4. **Open the Staff Dashboard:**
   Visit `http://localhost:8000` in your browser.

## Exotel Webhook Configuration
Point your Exotel Voice Applet (Passthru / Voicebot) to:
- **Incoming Call URL:** `https://<your-public-domain>/api/voice/exotel/incoming`
- **Recording / Turn Callback:** `https://<your-public-domain>/api/voice/exotel/respond`
