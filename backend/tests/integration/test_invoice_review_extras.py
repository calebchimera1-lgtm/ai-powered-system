"""Invoice review helpers: adding the printed supplier, the chosen VAT rate, the due date
and new selling prices set on approval; and staff's own AI service (keys and local models).
"""

# ruff: noqa: F811  (fixtures are imported from the invoice tests)
import json
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.ai import llm
from app.models import AISettings, AuditLog, Invoice, Product, Supplier, UserAISettings
from tests.integration.test_ai_providers import chat, save, service  # noqa: F401
from tests.integration.test_invoices_api import docs, env, process_all, upload  # noqa: F401

D = Decimal


def read_invoice(client: TestClient, env, docs, name: str = "x.jpg") -> dict:  # type: ignore[no-untyped-def]
    data, _ = docs["classic"]
    r = upload(client, env["officer"], data, name)
    assert r.status_code == 202, r.text
    process_all()
    inv = client.get(f"/api/v1/invoices/{r.json()['id']}", headers=env["officer"]).json()
    assert inv["status"] == "NEEDS_REVIEW", inv["error_message"]
    return inv


def review_body(inv: dict, **over: Any) -> dict:
    body = {
        "supplier_id": inv["supplier"]["id"] if inv["supplier"] else None,
        "invoice_number": inv["invoice_number"],
        "invoice_date": inv["invoice_date"],
        "subtotal": inv["subtotal"],
        "tax_total": inv["tax_total"],
        "grand_total": inv["grand_total"],
        "prices_include_vat": inv["prices_include_vat"],
        "items": [
            {
                "id": i["id"],
                "description": i["description"],
                "product_id": i["product"]["id"],
                "quantity": i["quantity"],
                "unit_price": i["unit_price"],
                "line_total": i["line_total"],
            }
            for i in inv["items"]
        ],
    }
    body.update(over)
    return body


# --- Supplier from the document ----------------------------------------------------------


def test_printed_supplier_is_added_once_and_reused(client: TestClient, env, docs, db) -> None:  # type: ignore[no-untyped-def]
    h = env["officer"]
    inv = read_invoice(client, env, docs)
    # As if the supplier had not been recognised: not in the list yet.
    row = db.get(Invoice, inv["id"])
    row.supplier_id = None
    row.extracted_supplier_name = "East Repair Inc."
    row.kra_pin = None
    row.ocr_text = "East Repair Inc.\n1912 Harvest Lane\nTel 0712 345 678\nINVOICE US-001"
    db.commit()

    got = client.get(f"/api/v1/invoices/{inv['id']}", headers=h).json()
    assert got["printed_supplier"] == {
        "name": "East Repair Inc.",
        "kra_pin": None,
        "phone": "0712 345 678",
        "address": "1912 Harvest Lane",
    }
    assert (
        client.post(
            f"/api/v1/invoices/{inv['id']}/supplier", headers=env["cashier"], json={}
        ).status_code
        == 403
    )

    r = client.post(f"/api/v1/invoices/{inv['id']}/supplier", headers=h, json={})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["supplier"]["name"] == "East Repair Inc."
    assert not any(f["code"] == "MISSING_SUPPLIER" for f in out["flags"])
    sup = db.get(Supplier, out["supplier"]["id"])
    assert sup.address == "1912 Harvest Lane" and sup.phone == "0712 345 678"

    # Adding it again (any letter case) links the same record instead of a duplicate.
    row = db.get(Invoice, inv["id"])
    row.supplier_id = None
    db.commit()
    r = client.post(
        f"/api/v1/invoices/{inv['id']}/supplier", headers=h, json={"name": "EAST REPAIR INC."}
    )
    assert r.json()["supplier"]["id"] == sup.id
    n = db.scalar(
        select(func.count())
        .select_from(Supplier)
        .where(func.lower(Supplier.name) == "east repair inc.")
    )
    assert n == 1
    actions = db.scalars(select(AuditLog.action).where(AuditLog.entity_type == "invoice")).all()
    assert "invoice.supplier_added" in actions and "invoice.supplier_linked" in actions


def test_supplier_name_is_needed(client: TestClient, env, docs, db) -> None:  # type: ignore[no-untyped-def]
    inv = read_invoice(client, env, docs)
    row = db.get(Invoice, inv["id"])
    row.supplier_id, row.extracted_supplier_name = None, None
    db.commit()
    r = client.post(f"/api/v1/invoices/{inv['id']}/supplier", headers=env["officer"], json={})
    assert r.status_code == 422 and "Type it in" in r.text


# --- VAT rate, due date, selling prices --------------------------------------------------


def test_chosen_vat_rate_is_checked(client: TestClient, env, docs) -> None:  # type: ignore[no-untyped-def]
    h = env["officer"]
    inv = read_invoice(client, env, docs)
    url = f"/api/v1/invoices/{inv['id']}"
    body = review_body(
        inv,
        subtotal="145.00",
        tax_total="9.06",
        grand_total="154.06",
        vat_rate="16",
        due_date="2026-12-31",
    )
    out = client.put(url, headers=h, json=body).json()
    codes = {f["code"] for f in out["flags"]}
    assert "VAT_RATE_MISMATCH" in codes and "VAT_RATE_UNUSUAL" not in codes
    assert D(out["vat_rate"]) == 16 and out["due_date"] == "2026-12-31"

    body.update(tax_total="23.20", grand_total="168.20")  # 145 x 16%
    codes = {f["code"] for f in client.put(url, headers=h, json=body).json()["flags"]}
    assert not codes & {"VAT_RATE_MISMATCH", "VAT_RATE_UNUSUAL", "TOTAL_MISMATCH"}

    body.update(vat_rate="6.25", tax_total="9.06", grand_total="154.06")  # as printed
    codes = {f["code"] for f in client.put(url, headers=h, json=body).json()["flags"]}
    assert not codes & {"VAT_RATE_MISMATCH", "VAT_RATE_UNUSUAL"}
    assert client.put(url, headers=h, json={**body, "vat_rate": "120"}).status_code == 422


def test_new_selling_prices_are_set_on_approval(client: TestClient, env, docs, db) -> None:  # type: ignore[no-untyped-def]
    h = env["officer"]
    inv = read_invoice(client, env, docs)
    body = review_body(inv)
    body["items"][0].update(selling_price="999.00", profit_percent="25")
    out = client.put(f"/api/v1/invoices/{inv['id']}", headers=h, json=body).json()
    assert (
        D(out["items"][0]["selling_price"]) == D("999")
        and D(out["items"][0]["profit_percent"]) == 25
    )
    assert out["items"][1]["selling_price"] is None
    pid = inv["items"][0]["product"]["id"]
    untouched = inv["items"][1]["product"]["id"]
    before_other = db.get(Product, untouched).selling_price

    r = client.post(f"/api/v1/invoices/{inv['id']}/approve", headers=h, json={})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Product, pid).selling_price == D("999.00")
    assert db.get(Product, untouched).selling_price == before_other
    log = db.scalars(
        select(AuditLog).where(
            AuditLog.action == "product.price_changed", AuditLog.entity_id == str(pid)
        )
    ).one()
    assert log.after["from_invoice"] == inv["id"]
    approved = db.scalars(select(AuditLog).where(AuditLog.action == "invoice.approved")).one()
    assert approved.after["selling_prices_updated"] == 1


# --- My AI service ------------------------------------------------------------------------


def mine(client: TestClient, h: dict, **over: Any) -> Any:
    body = {"provider": "openai", "model": "my-model", "api_key": "sk-mine-abcdefgh1234", **over}
    return client.put("/api/v1/me/ai", json=body, headers=h)


def test_staff_can_use_their_own_key(client: TestClient, env, service, db) -> None:  # type: ignore[no-untyped-def]
    h = env["officer"]
    out = client.get("/api/v1/me/ai", headers=h).json()
    assert out["allowed"] is True and out["saved"] is False and out["shop"] is None
    assert "ollama" not in {p["id"] for p in out["providers"]}  # own addresses off by default
    assert client.get("/api/v1/assistant/status", headers=h).json()["enabled"] is False

    r = mine(client, h)
    assert r.status_code == 200, r.text
    assert r.json()["in_use"] is True and r.json()["key_hint"] == "…1234"
    assert "sk-mine" not in r.text
    assert "sk-mine" not in db.scalars(select(UserAISettings)).one().api_key_encrypted
    status = client.get("/api/v1/assistant/status", headers=h).json()
    assert status["enabled"] and status["own_settings"] and status["model"] == "my-model"
    # Others are not affected.
    assert client.get("/api/v1/assistant/status", headers=env["admin"]).json()["enabled"] is False

    service.replies = [chat("Answered with your own key.")]
    from tests.integration.test_assistant import ask

    r = ask(client, h, "Hello")
    assert r.status_code == 200, r.text
    assert service.headers[0]["authorization"] == "Bearer sk-mine-abcdefgh1234"

    # The administrator switches personal keys off: the shop's settings apply again.
    assert save(client, env["admin"], allow_personal_keys=False).status_code == 200
    assert client.get("/api/v1/assistant/status", headers=h).json()["own_settings"] is False
    assert mine(client, h).status_code == 409


def test_local_models_need_the_administrators_permission(client: TestClient, env, db) -> None:  # type: ignore[no-untyped-def]
    h = env["officer"]
    r = mine(client, h, provider="ollama", model="llama3.2", api_key="")
    assert r.status_code == 422 and "administrator" in r.text
    r = mine(client, h, base_url="http://10.0.0.5:8080/v1")  # own address for a listed service
    assert r.status_code == 422

    assert save(client, env["admin"], allow_personal_addresses=True).status_code == 200
    assert db.get(AISettings, 1).allow_personal_addresses is True
    r = mine(client, h, provider="ollama", model="llama3.2", api_key="")
    assert r.status_code == 200, r.text
    assert r.json()["in_use"] is True and "ollama" in {p["id"] for p in r.json()["providers"]}
    assert client.delete("/api/v1/me/ai", headers=h).json()["saved"] is False


@pytest.fixture
def model_server():  # type: ignore[no-untyped-def]
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path == "/v1/models":
            return httpx.Response(404, json={"error": {"message": "not found"}})
        if request.url.path == "/api/tags":
            return httpx.Response(
                200, json={"models": [{"name": "qwen2.5vl:7b"}, {"name": "llama3.2:latest"}]}
            )
        return httpx.Response(500)

    llm.set_http_client(httpx.Client(transport=httpx.MockTransport(handler)))
    yield seen
    llm.set_http_client(None)


def test_find_models_lists_pulled_ollama_models(client: TestClient, env, model_server) -> None:  # type: ignore[no-untyped-def]
    r = client.post(
        "/api/v1/system/ai/models",
        headers=env["admin"],
        json={"provider": "ollama", "base_url": "http://host.docker.internal:11434/v1"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["models"] == ["llama3.2:latest", "qwen2.5vl:7b"]
    assert model_server[-1] == "http://host.docker.internal:11434/api/tags"


def test_unreachable_local_model_explains_docker(client: TestClient, env) -> None:  # type: ignore[no-untyped-def]
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    llm.set_http_client(httpx.Client(transport=httpx.MockTransport(handler)))
    try:
        r = client.post(
            "/api/v1/system/ai/test",
            headers=env["admin"],
            json={"provider": "ollama", "model": "llama3.2"},
        )
    finally:
        llm.set_http_client(None)
    msg = r.json()["message"]
    assert r.json()["ok"] is False and "host.docker.internal" in msg and "ollama serve" in msg


def test_key_never_in_personal_audit(client: TestClient, env, db) -> None:  # type: ignore[no-untyped-def]
    mine(client, env["officer"])
    log = db.scalars(select(AuditLog).where(AuditLog.action == "ai_settings.personal_saved")).one()
    assert "sk-mine" not in json.dumps(log.after) and log.after["key_changed"] is True
