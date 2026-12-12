"""AI advisor API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.advisor import service
from app.advisor import tools as T
from app.advisor.models import AdvisorConversation, AdvisorMessage, AdvisorToolCall
from app.advisor.providers import get_provider
from app.config import get_settings
from app.core import ratelimit
from app.core.authz import Principal
from app.core.deps import enabled_modules, require, require_module
from app.db import get_db

router = APIRouter(prefix="/api/advisor", tags=["advisor"], dependencies=[Depends(require_module("advisor"))])


class ChatIn(BaseModel):
    message: str = Field(..., min_length=2, max_length=4000)
    conversation_id: int | None = None


@router.get("/status")
def status(p: Principal = Depends(require("advisor.use")), db: Session = Depends(get_db)):
    s = get_settings()
    prov = get_provider(s)
    return {"configured": prov is not None, "provider": prov.name if prov else s.llm_provider,
            "model": prov.model if prov else None,
            "tools": [{"name": t.name, "description": t.description, "writes_draft": t.writes_draft}
                      for t in T.available(p, enabled_modules(db))]}


@router.post("/chat")
def chat(body: ChatIn, p: Principal = Depends(require("advisor.use")), db: Session = Depends(get_db)):
    s = get_settings()
    ratelimit.hit(f"advisor:{p.id}", s.advisor_rate_per_minute)
    prov = get_provider(s)
    if prov is None:
        raise HTTPException(503, "The AI advisor has no model configured. Set LGOS_LLM_PROVIDER, LGOS_LLM_MODEL "
                                 "(and LGOS_LLM_API_KEY / LGOS_LLM_BASE_URL) in .env.")
    return service.chat(db, p, prov, body.message, body.conversation_id, s.llm_max_tool_rounds)


@router.get("/conversations")
def conversations(all_users: bool = False, p: Principal = Depends(require("advisor.use", "advisor.logs")),
                  db: Session = Depends(get_db)):
    stmt = select(AdvisorConversation).order_by(AdvisorConversation.id.desc()).limit(100)
    if not (all_users and p.has_any("advisor.logs")):
        stmt = stmt.where(AdvisorConversation.user_id == p.id)
    return [{"id": c.id, "title": c.title, "created_at": c.created_at, "user_id": c.user_id, "provider": c.provider,
             "model": c.model} for c in db.scalars(stmt)]


@router.get("/conversations/{conv_id}")
def conversation(conv_id: int, p: Principal = Depends(require("advisor.use", "advisor.logs")),
                 db: Session = Depends(get_db)):
    c = db.get(AdvisorConversation, conv_id)
    if c is None or (c.user_id != p.id and not p.has_any("advisor.logs")):
        raise HTTPException(404, "Conversation not found")
    msgs = db.scalars(select(AdvisorMessage).where(AdvisorMessage.conversation_id == c.id).order_by(AdvisorMessage.id))
    calls = db.scalars(select(AdvisorToolCall).where(AdvisorToolCall.conversation_id == c.id).order_by(AdvisorToolCall.id))
    return {"id": c.id, "title": c.title, "user_id": c.user_id,
            "messages": [{"id": m.id, "role": m.role, "content": m.content, "sources": m.sources, "at": m.at}
                         for m in msgs],
            "tool_calls": [{"id": t.id, "message_id": t.message_id, "tool": t.tool, "args": t.args,
                            "permission": t.permission, "allowed": t.allowed, "redacted_fields": t.redacted_fields,
                            "sources": t.sources, "error": t.error, "at": t.at} for t in calls]}


@router.delete("/conversations/{conv_id}")
def delete_conversation(conv_id: int, p: Principal = Depends(require("advisor.use")), db: Session = Depends(get_db)):
    c = db.get(AdvisorConversation, conv_id)
    if c is None or c.user_id != p.id:
        raise HTTPException(404, "Conversation not found")
    db.delete(c)
    db.commit()
    return {"ok": True}
