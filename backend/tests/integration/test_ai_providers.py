"""Any AI service: the settings page, encrypted keys, and the OpenAI-compatible connector.

The AI service is replaced by a fake HTTP transport that answers in the OpenAI Chat
Completions format, so the real request translation (system prompt, tools, tool results,
images, JSON schema), the tool loop against the database, invoice reading, the settings
API and the audit log all run. A real call needs the shop's own API key.
"""

# ruff: noqa: F811  (fixtures are imported from the invoice tests)
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.ai import llm, providers
from app.core.config import get_settings
from app.models import AISettings, AuditLog, Invoice
from tests.integration.test_assistant import READ, ask
from tests.integration.test_invoices_api import docs, env, process_all, upload  # noqa: F401

SECRET = "sk-test-0123456789abcdefWXYZ"


def chat(
    content: str | None = None, calls: list[dict[str, Any]] | None = None, finish: str = "stop"
) -> dict[str, Any]:
    msg: dict[str, Any] = {"role": "assistant", "content": content}
    if calls:
        msg["tool_calls"] = calls
        finish = "tool_calls"
    return {
        "id": "chatcmpl-1",
        "model": "test-model-2",
        "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 30},
    }


def call(name: str, args: dict[str, Any], cid: str = "call_1") -> dict[str, Any]:
    return {
        "id": cid,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }


class FakeService:
    def __init__(self) -> None:
        self.replies: list[Callable[[dict[str, Any]], Any] | dict[str, Any] | tuple[int, Any]] = []
        self.requests: list[dict[str, Any]] = []
        self.urls: list[str] = []
        self.headers: list[httpx.Headers] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        self.urls.append(str(request.url))
        self.headers.append(request.headers)
        reply = self.replies.pop(0)
        if isinstance(reply, tuple):
            return httpx.Response(reply[0], json=reply[1])
        return httpx.Response(200, json=reply(body) if callable(reply) else reply)


@pytest.fixture
def service():  # type: ignore[no-untyped-def]
    f = FakeService()
    llm.set_http_client(httpx.Client(transport=httpx.MockTransport(f.handler)))
    yield f
    llm.set_http_client(None)


def save(client: TestClient, h: dict, **over: Any) -> Any:
    body = {
        "provider": "openai",
        "model": "test-model",
        "api_key": SECRET,
        "effort": "medium",
        "invoice_reading": True,
        **over,
    }
    return client.put("/api/v1/system/ai", json=body, headers=h)


# --- The settings page --------------------------------------------------------------


def test_only_administrators_manage_ai_settings(client: TestClient, env) -> None:
    for who in ("officer", "cashier"):
        assert client.get("/api/v1/system/ai", headers=env[who]).status_code == 403
        assert save(client, env[who]).status_code == 403


def test_saving_a_key_switches_the_assistant_on_without_a_restart(
    client: TestClient, env, db
) -> None:
    h = env["admin"]
    before = client.get("/api/v1/system/ai", headers=h).json()
    assert before["source"] is None and before["key_saved"] is False
    ids = {p["id"] for p in before["providers"]}
    assert {
        "anthropic",
        "openai",
        "google",
        "openrouter",
        "groq",
        "mistral",
        "deepseek",
        "ollama",
        "custom",
    } <= ids
    assert client.get("/api/v1/assistant/status", headers=env["officer"]).json()["enabled"] is False

    r = save(client, h)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (
        out["source"] == "settings page"
        and out["provider"] == "openai"
        and out["model"] == "test-model"
    )
    assert out["key_saved"] is True and out["key_hint"] == "…WXYZ"
    assert SECRET not in r.text  # the key never goes back to the browser

    status = client.get("/api/v1/assistant/status", headers=env["officer"]).json()
    assert (
        status["enabled"] is True
        and status["provider"] == "OpenAI"
        and status["model"] == "test-model"
    )
    assert client.get("/api/v1/legal").json()["ai_provider"] == "OpenAI"

    stored = db.get(AISettings, 1).api_key_encrypted
    assert stored and SECRET not in stored  # encrypted at rest
    log = db.scalars(select(AuditLog).where(AuditLog.action == "ai_settings.saved")).one()
    assert SECRET not in json.dumps(log.after) and log.after["key_changed"] is True

    # Saving again without a key keeps the saved one.
    assert save(client, h, api_key="", model="other-model").json()["key_hint"] == "…WXYZ"


def test_form_mistakes_are_explained(client: TestClient, env) -> None:
    h = env["admin"]
    r = save(client, h, api_key="")
    assert r.status_code == 422 and "API key from OpenAI" in r.text
    r = save(client, h, provider="custom", base_url="")
    assert r.status_code == 422 and "address" in r.text
    r = save(client, h, provider="custom", base_url="ftp://example.test")
    assert r.status_code == 422 and "https://" in r.text
    assert save(client, h, provider="nonsense").status_code == 422
    # A local model needs no key.
    assert save(client, h, provider="ollama", api_key="", model="llama-local").status_code == 200


def test_removing_the_page_settings_falls_back_to_env(client: TestClient, env, monkeypatch) -> None:
    h = env["admin"]
    save(client, h)
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "env-anthropic-key")
    out = client.delete("/api/v1/system/ai", headers=h).json()
    assert out["source"] == ".env" and out["provider"] == "anthropic" and out["key_hint"] == "…-key"


def test_env_can_name_any_provider(client: TestClient, env, monkeypatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "ai_provider", "groq")
    monkeypatch.setattr(s, "ai_api_key", "gsk-env")
    monkeypatch.setattr(s, "ai_model", "some-groq-model")
    c = providers.current()
    assert c is not None and c.base_url == "https://api.groq.com/openai/v1" and c.source == ".env"
    monkeypatch.setattr(s, "ai_model", "")  # no guessing a model name
    assert providers.current() is None


def test_unreadable_saved_key_is_reported(client: TestClient, env, monkeypatch) -> None:
    h = env["admin"]
    save(client, h)
    monkeypatch.setattr(get_settings(), "ai_settings_key", "a-different-server-secret")
    providers.forget()
    out = client.get("/api/v1/system/ai", headers=h).json()
    assert out["key_unreadable"] is True and out["key_saved"] is False
    assert client.get("/api/v1/assistant/status", headers=env["officer"]).json()["enabled"] is False


def test_connection_test(client: TestClient, env, service, db) -> None:
    h = env["admin"]
    service.replies = [chat("OK")]
    r = client.post(
        "/api/v1/system/ai/test",
        json={"provider": "openrouter", "model": "vendor/model", "api_key": SECRET},
        headers=h,
    )
    assert r.json()["ok"] is True and "OK" in r.json()["message"]
    assert service.urls[0] == "https://openrouter.ai/api/v1/chat/completions"
    assert service.headers[0]["authorization"] == f"Bearer {SECRET}"
    assert db.get(AISettings, 1) is None  # a test saves nothing

    service.replies = [(401, {"error": {"message": "Incorrect API key"}})]
    r = client.post(
        "/api/v1/system/ai/test",
        json={"provider": "openai", "model": "m", "api_key": "bad-key-123"},
        headers=h,
    )
    assert r.json() == {
        "ok": False,
        "message": "OpenAI refused the API key. Check it under AI settings.",
        "model": None,
        "milliseconds": r.json()["milliseconds"],
    }

    service.replies = [(404, {"error": {"message": "model not found"}})]
    r = client.post(
        "/api/v1/system/ai/test",
        json={"provider": "custom", "base_url": "https://llm.example.test/v1", "model": "nope"},
        headers=h,
    )
    assert "does not know the model “nope”" in r.json()["message"]
    assert service.urls[-1] == "https://llm.example.test/v1/chat/completions"


# --- The assistant on a non-Claude model -----------------------------------------------


def test_assistant_answers_with_an_openai_compatible_model(
    client: TestClient, env, service, auth_headers
) -> None:
    save(client, env["admin"], provider="google", model="gemini-test")
    _, h = auth_headers("store_manager", username="mgr2")

    def answer(body: dict[str, Any]) -> dict[str, Any]:
        tool_msg = body["messages"][-1]
        assert tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == "call_1"
        result = json.loads(tool_msg["content"])
        return chat(f"Revenue was KES {result['revenue']}.")

    service.replies = [
        chat(
            calls=[call("financial_summary", {"date_from": "2026-11-01", "date_to": "2026-11-26"})]
        ),
        answer,
    ]
    r = ask(client, h, "How much did we sell this month?")
    assert r.status_code == 200, r.text
    reply = r.json()["messages"][1]
    assert reply["content"].startswith("Revenue was KES 0") and reply["error"] is None
    assert reply["tool_log"][0]["tool"] == "financial_summary" and reply["tool_log"][0]["ok"]
    assert reply["model"] == "test-model-2" and reply["input_tokens"] == 240

    first = service.requests[0]
    assert (
        service.urls[0]
        == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    )
    assert first["model"] == "gemini-test" and first["messages"][0]["role"] == "system"
    assert "Store Manager" in first["messages"][0]["content"]
    names = {t["function"]["name"] for t in first["tools"]}
    assert "financial_summary" in names and all(t["type"] == "function" for t in first["tools"])
    second = service.requests[1]
    assert second["messages"][-2]["tool_calls"][0]["function"]["name"] == "financial_summary"


def test_errors_from_other_services_are_explained(client: TestClient, env, service) -> None:
    save(client, env["admin"], provider="mistral", model="m")
    service.replies = [(429, {"error": {"message": "rate limit"}})]
    r = ask(client, env["officer"], "What is low on stock?")
    reply = r.json()["messages"][1]
    assert reply["error"] and "busy" in reply["content"]


# --- Invoice reading on a non-Claude model ---------------------------------------------


def test_scanned_invoice_is_read_by_any_vision_model(
    client: TestClient, env, service, docs, db
) -> None:
    save(client, env["admin"], provider="openai", model="vision-model")
    service.replies = [chat(json.dumps(READ))]
    data, _ = docs["classic"]
    inv = upload(client, env["officer"], data, "photo.jpg").json()
    process_all()
    out = client.get(f"/api/v1/invoices/{inv['id']}", headers=env["officer"]).json()
    assert out["status"] == "NEEDS_REVIEW" and out["invoice_number"] == "FD-2201"
    req = service.requests[0]
    assert req["response_format"]["type"] == "json_schema"
    assert req["max_completion_tokens"] == get_settings().ai_max_output_tokens
    parts = req["messages"][0]["content"]
    assert parts[0]["type"] == "image_url" and parts[0]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,"
    )
    row = db.get(Invoice, inv["id"])
    assert row.ocr_engine == "ai-vision" and any("OpenAI vision" in s for s in row.processing_steps)


def test_services_without_json_schema_get_plain_json(
    client: TestClient, env, service, docs, db
) -> None:
    save(client, env["admin"], provider="deepseek", model="ds")
    service.replies = [
        (400, {"error": {"message": "response_format json_schema not supported"}}),
        chat(json.dumps(READ)),
    ]
    data, _ = docs["classic"]
    inv = upload(client, env["officer"], data, "photo.jpg").json()
    process_all()
    assert db.get(Invoice, inv["id"]).invoice_number == "FD-2201"
    retry = service.requests[1]
    assert (
        retry["response_format"] == {"type": "json_object"}
        and "JSON schema" in retry["messages"][-1]["content"]
    )
    assert retry["max_tokens"] == get_settings().ai_max_output_tokens  # not an OpenAI-only name


def test_pdfs_become_page_images_and_text_for_other_services() -> None:
    import base64
    import io

    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    pdf = canvas.Canvas(buf)
    pdf.drawString(72, 720, "FRESH DAIRY LTD Invoice FD-2201")
    pdf.save()
    block = {
        "type": "document",
        "source": {
            "type": "base64",
            "media_type": "application/pdf",
            "data": base64.b64encode(buf.getvalue()).decode(),
        },
    }
    msgs = llm.to_openai_messages(
        "sys", [{"role": "user", "content": [block, {"type": "text", "text": "Read it"}]}]
    )
    parts = msgs[1]["content"]
    assert msgs[0] == {"role": "system", "content": "sys"}
    assert parts[0]["type"] == "text" and "FD-2201" in parts[0]["text"]
    assert parts[1]["type"] == "image_url" and parts[1]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,"
    )
    assert parts[-1] == {"type": "text", "text": "Read it"}
