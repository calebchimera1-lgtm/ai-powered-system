"""Any AI provider: settings saved in the app (key encrypted, never shown again), and the
assistant and invoice reader working through an OpenAI-compatible API.

The provider is a fake that answers in the OpenAI "chat completions" format, which OpenAI,
Google Gemini, Groq, DeepSeek, OpenRouter, Mistral and Ollama all accept.
"""

# ruff: noqa: F811  (fixtures are imported from the invoice tests)
import io
import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from app.ai import llm
from app.models import AppSetting, AuditLog, Invoice
from tests.integration.test_assistant import READ
from tests.integration.test_invoices_api import docs, env, process_all, upload  # noqa: F401

SETTINGS = "/api/v1/assistant/settings"


class FakeOpenAI:
    def __init__(self) -> None:
        self.replies: list[Any] = []
        self.requests: list[dict[str, Any]] = []
        self.headers: list[httpx.Headers] = []
        self.status: int | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.headers.append(request.headers)
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "vision-large"}, {"id": "mini"}]})
        assert request.url.path.endswith("/chat/completions")
        body = json.loads(request.content)
        self.requests.append(body)
        if self.status:
            return httpx.Response(self.status, json={"error": {"message": "Incorrect API key"}})
        reply = self.replies.pop(0)
        return httpx.Response(200, json=reply(body) if callable(reply) else reply)


def answer(text: str) -> dict[str, Any]:
    return {
        "model": "vision-large",
        "choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 50, "completion_tokens": 10},
    }


def call(name: str, args: dict[str, Any], cid: str = "call_1") -> dict[str, Any]:
    return {
        "model": "vision-large",
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": cid,
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 80, "completion_tokens": 20},
    }


@pytest.fixture
def provider():  # type: ignore[no-untyped-def]
    fake = FakeOpenAI()
    llm.set_transport(httpx.MockTransport(fake.handler))
    yield fake
    llm.set_transport(None)
    llm.clear_cache()


def configure(client: TestClient, admin: dict, **over: Any):  # type: ignore[no-untyped-def]
    body = {
        "provider": "openai",
        "model": "vision-large",
        "base_url": "",
        "api_key": "sk-test-1234567890",
        "ai_invoice_reading": True,
        **over,
    }
    return client.put(SETTINGS, headers=admin, json=body)


def test_admin_saves_any_provider_and_the_key_is_never_shown(
    client: TestClient, env, provider, db
) -> None:
    admin = env["admin"]
    st = client.get(SETTINGS, headers=admin).json()
    assert {p["id"] for p in st["presets"]} >= {"openai", "gemini", "anthropic", "groq", "ollama"}
    assert st["has_key"] is False and st["active"] is None

    r = configure(client, admin)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["has_key"] and out["key_hint"] == "…7890" and out["active"] == "OpenAI (ChatGPT)"
    assert "sk-test" not in r.text
    assert out["base_url"] == "https://api.openai.com/v1"
    # Stored encrypted, not as plain text; the audit entry does not hold it either.
    row = db.get(AppSetting, "ai")
    assert "sk-test" not in json.dumps(row.value)
    audit = db.scalars(select(AuditLog).where(AuditLog.action == "settings.ai_provider")).all()
    assert audit and "sk-test" not in json.dumps([a.after for a in audit])

    # Saving again without a key keeps the saved one.
    r = configure(client, admin, model="mini", api_key=None)
    assert r.json()["has_key"] and r.json()["model"] == "mini"
    st = client.get("/api/v1/assistant/status", headers=env["officer"]).json()
    assert st["enabled"] and st["provider"] == "OpenAI (ChatGPT)" and st["model"] == "mini"
    assert client.get("/api/v1/store", headers=env["cashier"]).json()["assistant_enabled"]
    assert client.get("/api/v1/legal").json()["ai_provider"] == "OpenAI (ChatGPT)"


def test_only_administrators_change_the_provider(client: TestClient, env, auth_headers) -> None:
    _, manager = auth_headers("store_manager", username="mgr")
    assert client.get(SETTINGS, headers=manager).status_code == 403
    assert configure(client, manager).status_code == 403
    assert configure(client, env["officer"]).status_code == 403


def test_unsafe_addresses_are_refused(client: TestClient, env) -> None:
    r = configure(client, env["admin"], provider="custom", base_url="http://example.com/v1")
    assert r.status_code == 422 and "https" in r.json()["error"]["message"]
    r = configure(client, env["admin"], provider="custom", base_url="ftp://x")
    assert r.status_code == 422
    ok = configure(
        client,
        env["admin"],
        provider="ollama",
        base_url="http://host.docker.internal:11434/v1",
        api_key="",
    )
    assert ok.status_code == 200


def test_load_models_and_test_connection(client: TestClient, env, provider) -> None:
    admin = env["admin"]
    r = client.post(
        f"{SETTINGS}/models", headers=admin, json={"provider": "groq", "api_key": "gsk_x"}
    )
    assert r.status_code == 200 and r.json() == ["mini", "vision-large"]
    assert provider.headers[-1]["authorization"] == "Bearer gsk_x"
    assert "api.groq.com" in str(provider.headers[-1].get("host", "api.groq.com"))
    configure(client, admin)
    provider.replies = [answer("ready")]
    t = client.post(f"{SETTINGS}/test", headers=admin).json()
    assert t["ok"] and t["reply"] == "ready" and t["model"] == "vision-large"
    provider.status = 401
    t = client.post(f"{SETTINGS}/test", headers=admin).json()
    assert not t["ok"] and "refused the API key" in t["error"]


def test_assistant_uses_tools_through_an_openai_compatible_provider(
    client: TestClient, env, provider
) -> None:
    configure(client, env["admin"])
    h = env["officer"]

    def final(body: dict[str, Any]) -> dict[str, Any]:
        tool_msg = body["messages"][-1]
        assert tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == "call_1"
        found = json.loads(tool_msg["content"])
        return answer(f"We have {found['matches']} matching products.")

    provider.replies = [call("search_products", {"query": "milk"}), final]
    r = client.post("/api/v1/assistant/messages", headers=h, data={"text": "Do we have milk?"})
    assert r.status_code == 200, r.text
    reply = r.json()["messages"][1]
    assert reply["content"].startswith("We have ") and reply["error"] is None
    assert reply["tool_log"][0]["tool"] == "search_products" and reply["tool_log"][0]["ok"]
    assert reply["model"] == "vision-large" and reply["input_tokens"] == 130

    first = provider.requests[0]
    assert first["model"] == "vision-large"
    assert (
        first["messages"][0]["role"] == "system"
        and "Inventory Officer" in first["messages"][0]["content"]
    )
    fn = first["tools"][0]["function"]
    assert fn["name"] and "additionalProperties" not in json.dumps(first["tools"])
    second = provider.requests[1]["messages"]
    assert second[-2]["role"] == "assistant" and second[-2]["tool_calls"][0]["id"] == "call_1"
    assert provider.headers[0]["authorization"] == "Bearer sk-test-1234567890"


def test_attached_receipt_is_sent_as_an_image(client: TestClient, env, provider, docs) -> None:
    configure(client, env["admin"])
    buf = io.BytesIO()
    Image.new("RGB", (300, 400), "white").save(buf, "PNG")
    provider.replies = [answer("A blank receipt."), answer("A PDF invoice.")]
    r = client.post(
        "/api/v1/assistant/messages",
        headers=env["officer"],
        data={"text": "read this"},
        files={"file": ("r.png", buf.getvalue(), "image/png")},
    )
    assert r.status_code == 200
    parts = provider.requests[0]["messages"][1]["content"]
    assert parts[0]["type"] == "image_url"
    assert parts[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    # PDFs are sent as page images (most providers do not take PDFs).
    data, _ = docs["pdf"]
    client.post(
        "/api/v1/assistant/messages",
        headers=env["officer"],
        data={"text": "and this"},
        files={"file": ("i.pdf", data, "application/pdf")},
    )
    last_user = [m for m in provider.requests[1]["messages"] if m["role"] == "user"][-1]
    assert any(p.get("type") == "image_url" for p in last_user["content"])


def test_scanned_invoice_is_read_by_any_vision_model(
    client: TestClient, env, provider, docs, db
) -> None:
    configure(client, env["admin"])
    provider.replies = [answer("```json\n" + json.dumps(READ) + "\n```")]
    data, _ = docs["classic"]
    inv = upload(client, env["officer"], data, "photo.jpg").json()
    process_all()
    out = client.get(f"/api/v1/invoices/{inv['id']}", headers=env["officer"]).json()
    assert out["status"] == "NEEDS_REVIEW" and out["invoice_number"] == "FD-2201"
    assert db.get(Invoice, inv["id"]).ocr_engine == "ai-vision"
    req = provider.requests[0]
    assert req["response_format"] == {"type": "json_object"}
    assert "JSON schema" in json.dumps(req["messages"][-1])


def test_switching_ai_invoice_reading_off_uses_ocr(
    client: TestClient, env, provider, docs, db
) -> None:
    configure(client, env["admin"], ai_invoice_reading=False)
    data, _ = docs["classic"]
    inv = upload(client, env["officer"], data, "photo.jpg").json()
    process_all()
    assert db.get(Invoice, inv["id"]).ocr_engine != "ai-vision" and provider.requests == []


def test_removing_the_provider_switches_the_assistant_off(client: TestClient, env) -> None:
    configure(client, env["admin"])
    assert client.get("/api/v1/assistant/status", headers=env["officer"]).json()["enabled"]
    r = client.delete(SETTINGS, headers=env["admin"])
    assert r.status_code == 200 and r.json()["has_key"] is False
    assert not client.get("/api/v1/assistant/status", headers=env["officer"]).json()["enabled"]


def test_any_user_can_use_their_own_key(client: TestClient, env, provider) -> None:
    """No shop provider set: a staff member saves their own key and the assistant works for
    them only."""
    h, other = env["officer"], env["cashier"]
    assert not client.get("/api/v1/assistant/status", headers=h).json()["enabled"]
    r = client.put(
        "/api/v1/assistant/my-settings",
        headers=h,
        json={
            "provider": "groq",
            "model": "mini",
            "base_url": "",
            "api_key": "gsk-personal-0000",
            "ai_invoice_reading": True,
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["active"] == "Groq" and r.json()["key_hint"] == "…0000"
    assert "gsk-personal" not in r.text
    st = client.get("/api/v1/assistant/status", headers=h).json()
    assert st["enabled"] and st["personal"] and st["model"] == "mini"
    assert not client.get("/api/v1/assistant/status", headers=other).json()["enabled"]

    provider.replies = [answer("Hello from your own key.")]
    r = client.post("/api/v1/assistant/messages", headers=h, data={"text": "hi"})
    assert r.json()["messages"][1]["content"] == "Hello from your own key."
    assert provider.headers[-1]["authorization"] == "Bearer gsk-personal-0000"
    provider.replies = [answer("ready")]
    assert client.post("/api/v1/assistant/my-settings/test", headers=h).json()["ok"]
    client.delete("/api/v1/assistant/my-settings", headers=h)
    assert not client.get("/api/v1/assistant/status", headers=h).json()["enabled"]


def test_own_key_overrides_the_shop_provider(client: TestClient, env, provider) -> None:
    configure(client, env["admin"])
    client.put(
        "/api/v1/assistant/my-settings",
        headers=env["officer"],
        json={
            "provider": "lmstudio",
            "model": "local-model",
            "base_url": "",
            "api_key": None,
            "ai_invoice_reading": True,
        },
    )
    officer = client.get("/api/v1/assistant/status", headers=env["officer"]).json()
    cashier = client.get("/api/v1/assistant/status", headers=env["cashier"]).json()
    assert officer["provider"].startswith("LM Studio") and officer["model"] == "local-model"
    assert cashier["provider"] == "OpenAI (ChatGPT)"


@pytest.mark.parametrize(
    "url",
    [
        "http://192.168.1.50:11434/v1",
        "http://10.0.0.7:1234/v1",
        "http://localhost:11434/v1",
        "http://ollama:11434/v1",
        "http://ai-pc.local:11434/v1",
    ],
)
def test_local_network_models_may_use_http(client: TestClient, env, url) -> None:
    r = configure(client, env["admin"], provider="ollama", base_url=url, api_key="")
    assert r.status_code == 200, r.text
    assert r.json()["active"].startswith("Ollama")
