"""AI advisor: permission-scoped tools, redaction, draft-only actions, logging, provider adapters."""

import json

import httpx
import pytest
from sqlalchemy import select

from app.advisor.models import AdvisorToolCall
from app.advisor.providers import Anthropic, LLMResponse, OpenAICompatible, Scripted, ToolCall, set_provider_override
from app.config import Settings
from app.memory.models import Decision
from tests.conftest import unit_id


@pytest.fixture
def scripted():
    holder = {}

    def _set(responses):
        holder["p"] = Scripted(responses)
        set_provider_override(holder["p"])
        return holder["p"]

    yield _set
    set_provider_override(None)


def test_not_configured_returns_clear_503(as_user):
    set_provider_override(None)
    r = as_user("governor").post("/api/advisor/chat", json={"message": "hello"})
    assert r.status_code == 503 and "LGOS_LLM_PROVIDER" in r.json()["detail"]


def test_owner_can_delete_saved_conversation(as_user, scripted):
    scripted([LLMResponse(text="saved reply")])
    created = as_user("governor").post("/api/advisor/chat", json={"message": "save this conversation"})
    assert created.status_code == 200
    conversation_id = created.json()["conversation_id"]

    deleted = as_user("governor").delete(f"/api/advisor/conversations/{conversation_id}")
    assert deleted.status_code == 200 and deleted.json() == {"ok": True}
    assert as_user("governor").get(f"/api/advisor/conversations/{conversation_id}").status_code == 404
    assert all(c["id"] != conversation_id for c in as_user("governor").get("/api/advisor/conversations").json())


def test_user_cannot_delete_another_users_conversation(as_user, scripted):
    scripted([LLMResponse(text="private reply")])
    created = as_user("governor").post("/api/advisor/chat", json={"message": "private conversation"})
    assert created.status_code == 200
    conversation_id = created.json()["conversation_id"]

    denied = as_user("works").delete(f"/api/advisor/conversations/{conversation_id}")
    assert denied.status_code == 404
    assert as_user("governor").get(f"/api/advisor/conversations/{conversation_id}").status_code == 200


def test_answer_grounded_in_tool_data_with_sources(as_user, scripted, db):
    prov = scripted([
        LLMResponse(text="", tool_calls=[ToolCall("c1", "get_budget_summary", {})]),
        LLMResponse(text="Budget execution is shown above [budget_lines]."),
    ])
    r = as_user("governor").post("/api/advisor/chat", json={"message": "كيف وضع الميزانية؟"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["tools_used"] == ["get_budget_summary"]
    assert any(s["table"] == "budget_lines" for s in out["sources"])
    tool_msg = prov.seen[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and json.loads(tool_msg["content"])["year"]
    assert "Never invent numbers" in prov.seen[0]["system"]
    log = db.scalar(select(AdvisorToolCall).where(AdvisorToolCall.tool == "get_budget_summary"))
    assert log.allowed and log.sources and log.message_id == out["message_id"]
    conv = as_user("governor").get(f"/api/advisor/conversations/{out['conversation_id']}").json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]


def test_tools_offered_follow_permissions(as_user, scripted):
    prov = scripted([LLMResponse(text="ok")])
    as_user("works").post("/api/advisor/chat", json={"message": "hi"})
    offered = set(prov.seen[0]["tools"])
    assert "list_companies" not in offered and "get_budget_summary" in offered
    assert "draft_restructuring_plan" in offered


def test_disallowed_tool_is_refused_and_logged(as_user, scripted, db):
    scripted([LLMResponse(text="", tool_calls=[ToolCall("c1", "list_companies", {})]), LLMResponse(text="cannot")])
    r = as_user("works").post("/api/advisor/chat", json={"message": "list companies"})
    assert r.status_code == 200
    log = db.scalar(select(AdvisorToolCall).where(AdvisorToolCall.tool == "list_companies"))
    assert log.allowed is False


def test_scope_and_redaction_apply_inside_tools(as_user, scripted, db):
    prov = scripted([
        LLMResponse(text="", tool_calls=[ToolCall("c1", "get_unit_profile", {"unit_id": unit_id(db, "FIN")}),
                                         ToolCall("c2", "get_hr_summary", {})]),
        LLMResponse(text="done"),
    ])
    as_user("works").post("/api/advisor/chat", json={"message": "finance ministry?"})
    tool_results = [m for m in prov.seen[1]["messages"] if m["role"] == "tool"]
    assert "error" in json.loads(tool_results[0]["content"])  # outside scope → refused like the HTTP API
    hr = json.loads(tool_results[1]["content"])
    assert hr["units"] and all("monthly_payroll" not in u for u in hr["units"])


def test_drafts_require_human_approval(as_user, scripted, db):
    scripted([
        LLMResponse(text="", tool_calls=[ToolCall("c1", "draft_decision", {
            "title": "Prioritise drainage in Al-Rawdah", "context": "Repeated flooding in the district",
            "decision_text": "Fast-track PRJ-09", "rationale": "Flood risk", "unit_ids": [unit_id(db, "WRK-RD")]})]),
        LLMResponse(text="Draft created for your review."),
    ])
    r = as_user("governor").post("/api/advisor/chat", json={"message": "draft a decision on drainage"})
    assert r.status_code == 200
    d = db.scalar(select(Decision).where(Decision.source == "advisor_draft"))
    assert d.status == "draft" and d.approved_by is None


def test_simulation_through_advisor(as_user, scripted, db):
    prov = scripted([
        LLMResponse(text="", tool_calls=[ToolCall("c1", "run_simulation", {
            "kind": "merge", "inputs": {"unit_ids": [unit_id(db, "WRK"), unit_id(db, "TRN")]}})]),
        LLMResponse(text="Merging works and transport ..."),
    ])
    as_user("governor").post("/api/advisor/chat", json={"message": "ماذا يحدث إذا دمجنا وزارة النقل مع الأشغال؟"})
    res = json.loads(prov.seen[1]["messages"][-1]["content"])
    assert set(res["financial"]) == {"conservative", "base", "optimistic"}


def test_openai_compatible_adapter_format():
    seen = {}

    def handler(req: httpx.Request):
        seen["url"], seen["auth"], seen["body"] = str(req.url), req.headers.get("authorization"), json.loads(req.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "t1", "type": "function", "function": {"name": "get_budget_summary", "arguments": "{\"year\": 2026}"}}]}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5}})

    s = Settings(llm_provider="openai_compatible", llm_base_url="http://ollama:11434/v1", llm_model="qwen2.5",
                 llm_api_key="k")
    p = OpenAICompatible(s, client=httpx.Client(transport=httpx.MockTransport(handler)))
    r = p.chat("sys", [{"role": "user", "content": "q"}], [{"name": "get_budget_summary", "description": "d",
                                                            "parameters": {"type": "object", "properties": {}}}])
    assert seen["url"] == "http://ollama:11434/v1/chat/completions" and seen["auth"] == "Bearer k"
    assert seen["body"]["messages"][0] == {"role": "system", "content": "sys"}
    assert seen["body"]["tools"][0]["function"]["name"] == "get_budget_summary"
    assert r.tool_calls[0].args == {"year": 2026} and r.tokens_in == 10


def test_anthropic_adapter_format():
    seen = {}

    def handler(req: httpx.Request):
        seen["key"], seen["body"] = req.headers.get("x-api-key"), json.loads(req.content)
        return httpx.Response(200, json={"content": [{"type": "text", "text": "Hi"}], "usage": {"input_tokens": 3,
                                                                                                "output_tokens": 1}})

    s = Settings(llm_provider="anthropic", llm_model="claude-x", llm_api_key="secret")
    p = Anthropic(s, client=httpx.Client(transport=httpx.MockTransport(handler)))
    msgs = [{"role": "user", "content": "q"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "a", "name": "t", "args": {}}]},
            {"role": "tool", "tool_call_id": "a", "name": "t", "content": "{}"}]
    r = p.chat("sys", msgs, [])
    assert seen["key"] == "secret" and seen["body"]["system"] == "sys"
    assert seen["body"]["messages"][2]["content"][0]["type"] == "tool_result"
    assert r.text == "Hi"


def test_api_key_never_exposed(as_user, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "llm_api_key", "sk-super-secret")
    me = as_user("governor").get("/api/auth/me").text
    st = as_user("governor").get("/api/advisor/status").text
    assert "sk-super-secret" not in me and "sk-super-secret" not in st
