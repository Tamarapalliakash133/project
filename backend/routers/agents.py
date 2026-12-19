import json
import logging
import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from core.dependencies import get_active_business
from database.connection import get_db
from models.agent import Agent
from models.business import Business
from models.call import Call
from schemas.agent import (
    AgentCreate,
    AgentOut,
    AgentTestRequest,
    AgentTestResponse,
    AgentUpdate,
)
from schemas.order import OrderCreate, OrderItemIn
from services.order_service import create_order_idempotent, serialize_order
from services.voice_agent import voice_agent
from websocket.dashboard import dashboard_ws_manager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/agents", tags=["Voice Agents"])


@router.get("", response_model=list[AgentOut])
def list_agents(
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    return (
        db.query(Agent)
        .filter(Agent.business_id == business.id)
        .order_by(Agent.id.asc())
        .all()
    )


@router.post("", response_model=AgentOut, status_code=201)
def create_agent(
    payload: AgentCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    agent = Agent(business_id=business.id, **payload.model_dump())
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


@router.get("/{agent_id}", response_model=AgentOut)
def get_agent(
    agent_id: int,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    agent = (
        db.query(Agent)
        .filter(Agent.id == agent_id, Agent.business_id == business.id)
        .first()
    )
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found.")
    return agent


@router.patch("/{agent_id}", response_model=AgentOut)
def update_agent(
    agent_id: int,
    payload: AgentUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    agent = (
        db.query(Agent)
        .filter(Agent.id == agent_id, Agent.business_id == business.id)
        .first()
    )
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found.")

    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(agent, k, v)
    db.commit()
    db.refresh(agent)
    return agent


@router.post("/{agent_id}/activate", response_model=AgentOut)
async def activate_agent(
    agent_id: int,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    agent = (
        db.query(Agent)
        .filter(Agent.id == agent_id, Agent.business_id == business.id)
        .first()
    )
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found.")
    agent.status = "active"
    agent.last_active_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(agent)
    await dashboard_ws_manager.broadcast(
        "agent_status_changed",
        {"agent_id": agent.id, "status": agent.status},
        business_id=business.id,
    )
    return agent


@router.post("/{agent_id}/deactivate", response_model=AgentOut)
async def deactivate_agent(
    agent_id: int,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    agent = (
        db.query(Agent)
        .filter(Agent.id == agent_id, Agent.business_id == business.id)
        .first()
    )
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found.")
    agent.status = "inactive"
    db.commit()
    db.refresh(agent)
    await dashboard_ws_manager.broadcast(
        "agent_status_changed",
        {"agent_id": agent.id, "status": agent.status},
        business_id=business.id,
    )
    return agent


@router.post("/{agent_id}/test", response_model=AgentTestResponse)
async def test_agent(
    agent_id: int,
    payload: AgentTestRequest,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    agent = (
        db.query(Agent)
        .filter(Agent.id == agent_id, Agent.business_id == business.id)
        .first()
    )
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found.")

    session_id = payload.session_id or f"test-{uuid.uuid4().hex[:10]}"
    call_rec = db.query(Call).filter(Call.call_sid == session_id).first()
    if not call_rec:
        call_rec = Call(
            business_id=business.id,
            agent_id=agent.id,
            call_sid=session_id,
            caller_number=payload.caller_phone,
            call_direction="inbound",
            call_status="Answered",
        )
        db.add(call_rec)
        db.commit()
        db.refresh(call_rec)

    history = json.loads(call_rec.transcript or "[]")
    state = json.loads(call_rec.extracted_info or "{}")

    turn = await voice_agent.process_turn(
        db=db,
        business=business,
        agent=agent,
        history=history,
        current_state=state,
        user_message=payload.message,
        caller_phone=payload.caller_phone,
    )

    reply_text = turn["reply_text"]
    new_state = turn.get("order_state") or state
    end_call = bool(turn.get("end_call"))
    history.append({"role": "user", "text": payload.message})
    history.append({"role": "assistant", "text": reply_text})

    order_id = None
    order_number = None

    if turn.get("confirm_order") and new_state.get("items"):
        try:
            order_payload = OrderCreate(
                customer_name=new_state.get("customer_name") or "Guest",
                customer_phone=new_state.get("customer_phone") or payload.caller_phone,
                delivery_address=new_state.get("delivery_address") or "Room Service",
                notes=new_state.get("notes") or "",
                conversation_summary=reply_text,
                call_id=call_rec.id,
                idempotency_key=f"call-{session_id}",
                items=[
                    OrderItemIn(
                        item_name=i["item_name"],
                        quantity=int(i.get("quantity", 1)),
                    )
                    for i in new_state["items"]
                ],
            )
            order, created_new = create_order_idempotent(db, business, order_payload)
            order_id = order.id
            order_number = order.order_number
            call_rec.order_generated = True
            if created_new:
                await dashboard_ws_manager.broadcast(
                    "new_order", serialize_order(order), business_id=business.id
                )
        except ValueError as exc:
            logger.warning("Booking validation failed for test session %s: %s", session_id, exc)
            reply_text = voice_agent.booking_validation_reply(new_state)
            end_call = False
            history[-1]["text"] = reply_text

    call_rec.transcript = json.dumps(history)
    call_rec.extracted_info = json.dumps(new_state)
    if end_call:
        call_rec.call_status = "Completed"
        call_rec.ended_at = datetime.now(timezone.utc)
        started = call_rec.started_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        call_rec.duration = max(15, int((call_rec.ended_at - started).total_seconds()))
    agent.last_active_at = datetime.now(timezone.utc)
    db.commit()

    preferred_lang = new_state.get("preferred_language") or "en-IN"
    audio_url = await voice_agent.text_to_speech(
        reply_text, voice=agent.voice, language_code=preferred_lang
    )

    return AgentTestResponse(
        session_id=session_id,
        reply_text=reply_text,
        audio_url=audio_url,
        extracted_state=new_state,
        order_created_id=order_id,
        order_number=order_number,
        call_ended=end_call,
    )
