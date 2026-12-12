"""Local Government AI Advisor: tool-using loop with logging, sources and permission enforcement."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.advisor import tools as T
from app.advisor.models import AdvisorConversation, AdvisorMessage, AdvisorToolCall
from app.advisor.providers import Provider, ProviderError
from app.core.authz import Principal
from app.core.deps import enabled_modules
from app.core.models import GovernmentProfile

MAX_TOOL_RESULT_CHARS = 24_000

SYSTEM = """You are the Local Government AI Advisor for {gov_en} ({gov_ar}), a {gov_type} at {level} level.
You advise {user} – an official – on administration, finance, development, structure and regulation.

Rules:
1. Base every figure on data from your tools. Never invent numbers, names or records. If the tools do not
   return what is needed, say what is missing and what data would answer the question.
2. For "what if" questions (mergers, corporatisation, budget cuts, new bodies) use run_simulation and report the
   conservative, base and optimistic results and the key assumptions – never just one number.
3. Cite sources: after each claim based on data, name the tool/table (e.g. [budget_lines 2026]).
4. You cannot take decisions or change anything. You may create DRAFTS (draft_decision, draft_restructuring_plan)
   only when the user asks; say clearly that a human must review and an authorised person must approve.
5. Your output is advisory. It is not a legal opinion, a binding decision or a judicial ruling. For legislative
   questions, say that legal review is required.
6. Respect independence: do not advise the executive to direct courts or oversight bodies.
7. You only see what this user is permitted to see. If something is outside their access, say so; do not guess.
8. Answer in the language of the user's message (Arabic or English). Be concise and structured for a busy
   decision-maker: the answer first, then evidence, risks and next steps.
Today is {today}."""


def _json(o):
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, date | datetime):
        return o.isoformat()
    return str(o)


def system_prompt(db: Session, p: Principal) -> str:
    prof = db.scalar(select(GovernmentProfile))
    return SYSTEM.format(gov_en=prof.name_en if prof else "the local government",
                         gov_ar=prof.name_ar if prof else "", gov_type=prof.gov_type if prof else "local government",
                         level=prof.level if prof else "local", user=p.full_name, today=date.today().isoformat())


def run_tool(db: Session, p: Principal, conv_id: int, name: str, args: dict, allowed: dict[str, T.Tool]) -> tuple[str, list]:
    tool = allowed.get(name)
    log = AdvisorToolCall(conversation_id=conv_id, tool=name, args=args,
                          permission=T.BY_NAME[name].permission if name in T.BY_NAME else "-")
    if tool is None:
        log.allowed = False
        log.error = "tool not available to this user"
        db.add(log)
        db.commit()
        return json.dumps({"error": "This tool is not available with the user's permissions."}), []
    try:
        result, sources = tool.handler(db, p, args)
        removed: list[str] = []
        result = T.redact(result, p, removed)
        log.sources, log.redacted_fields = sources, sorted(set(removed))
        text = json.dumps(result, ensure_ascii=False, default=_json)
        if len(text) > MAX_TOOL_RESULT_CHARS:
            text = text[:MAX_TOOL_RESULT_CHARS] + '..."[truncated: ask a narrower question]"'
    except HTTPException as e:
        db.rollback()
        log.error = str(e.detail)
        text, sources = json.dumps({"error": e.detail}, ensure_ascii=False, default=_json), []
    except Exception as e:  # tool errors go back to the model, not to the user as a crash
        db.rollback()
        log.error = f"{type(e).__name__}: {e}"
        text, sources = json.dumps({"error": f"{type(e).__name__}: {e}"}), []
    db.add(log)
    db.commit()
    return text, sources


def chat(db: Session, p: Principal, provider: Provider, message: str, conversation_id: int | None,
         max_rounds: int) -> dict:
    if conversation_id:
        conv = db.get(AdvisorConversation, conversation_id)
        if conv is None or conv.user_id != p.id:
            raise HTTPException(404, "Conversation not found")
    else:
        conv = AdvisorConversation(user_id=p.id, title=message[:120], provider=provider.name, model=provider.model)
        db.add(conv)
        db.flush()
    history = []
    for m in db.scalars(select(AdvisorMessage).where(AdvisorMessage.conversation_id == conv.id)
                        .order_by(AdvisorMessage.id).limit(40)):
        history.append({"role": m.role, "content": m.content})
    db.add(AdvisorMessage(conversation_id=conv.id, role="user", content=message))
    db.commit()
    history.append({"role": "user", "content": message})

    allowed = {t.name: t for t in T.available(p, enabled_modules(db))}
    specs = [t.spec() for t in allowed.values()]
    system = system_prompt(db, p)
    all_sources: list[dict] = []
    used_tools: list[str] = []
    tin = tout = 0
    final = None
    for _ in range(max_rounds):
        try:
            resp = provider.chat(system, history, specs)
        except ProviderError as e:
            raise HTTPException(502, f"AI provider error: {e}") from None
        tin += resp.tokens_in or 0
        tout += resp.tokens_out or 0
        if not resp.tool_calls:
            final = resp.text
            break
        history.append({"role": "assistant", "content": resp.text,
                        "tool_calls": [{"id": c.id, "name": c.name, "args": c.args} for c in resp.tool_calls]})
        for c in resp.tool_calls:
            text, sources = run_tool(db, p, conv.id, c.name, c.args, allowed)
            used_tools.append(c.name)
            all_sources.extend({"tool": c.name, **s} for s in sources)
            history.append({"role": "tool", "tool_call_id": c.id, "name": c.name, "content": text})
    if final is None:
        final = ("I could not finish within the allowed number of data look-ups. Please narrow the question. / "
                 "لم أتمكن من إكمال الإجابة ضمن عدد الاستعلامات المسموح؛ يرجى تضييق السؤال.")
    msg = AdvisorMessage(conversation_id=conv.id, role="assistant", content=final, sources=all_sources,
                         tokens_in=tin or None, tokens_out=tout or None)
    db.add(msg)
    db.commit()
    for log in db.scalars(select(AdvisorToolCall).where(AdvisorToolCall.conversation_id == conv.id,
                                                        AdvisorToolCall.message_id.is_(None))):
        log.message_id = msg.id
    db.commit()
    return {"conversation_id": conv.id, "message_id": msg.id, "answer": final, "sources": all_sources,
            "tools_used": used_tools,
            "disclaimer": {"en": "Advisory output based on system data; not a binding decision or legal opinion.",
                           "ar": "مخرجات استشارية مبنية على بيانات النظام؛ ليست قراراً ملزماً ولا رأياً قانونياً."}}
