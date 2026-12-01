"""Invoice review helpers: add the printed supplier in one step, and set new selling prices
from the profit calculator when the delivery is approved."""

# ruff: noqa: F811  (fixtures are imported from the invoice tests)
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import AuditLog, Invoice, Product, Supplier
from tests.integration.test_invoices_api import docs, env, process_all, upload  # noqa: F401


def read_invoice(client: TestClient, env, docs) -> dict:  # type: ignore[no-untyped-def]
    data, _ = docs["classic"]
    inv = upload(client, env["officer"], data, "photo.jpg").json()
    process_all()
    return client.get(f"/api/v1/invoices/{inv['id']}", headers=env["officer"]).json()


def test_printed_supplier_is_added_and_selected(client: TestClient, env, docs, db) -> None:
    inv = read_invoice(client, env, docs)
    # Pretend the supplier is new to the shop.
    db.get(Invoice, inv["id"]).supplier_id = None
    db.commit()
    r = client.post(
        f"/api/v1/invoices/{inv['id']}/supplier",
        headers=env["officer"],
        json={"name": "East Repair Inc.", "kra_pin": "P051111999Z"},
    )
    assert r.status_code == 200, r.text
    sup = db.scalar(select(Supplier).where(Supplier.name == "East Repair Inc."))
    assert sup is not None and sup.kra_pin == "P051111999Z"
    assert r.json()["supplier"]["id"] == sup.id
    # The same name again links the existing supplier instead of a duplicate.
    r = client.post(
        f"/api/v1/invoices/{inv['id']}/supplier",
        headers=env["officer"],
        json={"name": "east repair inc."},
    )
    assert r.json()["supplier"]["id"] == sup.id
    assert len(db.scalars(select(Supplier).where(Supplier.name.ilike("east repair%"))).all()) == 1


def test_cashier_cannot_add_suppliers_from_invoices(client: TestClient, env, docs) -> None:
    inv = read_invoice(client, env, docs)
    r = client.post(f"/api/v1/invoices/{inv['id']}/supplier", headers=env["cashier"], json={})
    assert r.status_code == 403


def test_new_selling_price_is_set_on_approval_and_logged(client: TestClient, env, docs, db) -> None:
    inv = read_invoice(client, env, docs)
    h = env["officer"]
    body = {
        "supplier_id": inv["supplier"]["id"],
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
                "item_code": i["item_code"],
                "quantity": i["quantity"],
                "unit_price": i["unit_price"],
                "line_total": i["line_total"],
                "product_id": i["product"]["id"],
                "suggested": False,
                "batch_number": None,
                "expiry_date": "2027-06-30" if i["product"]["tracks_expiry"] else None,
            }
            for i in inv["items"]
        ],
    }
    assert client.put(f"/api/v1/invoices/{inv['id']}", headers=h, json=body).status_code == 200
    target = inv["items"][0]["product"]["id"]
    assert inv["items"][0]["product"]["selling_price"] is not None
    r = client.post(
        f"/api/v1/invoices/{inv['id']}/approve",
        headers=h,
        json={"price_updates": [{"product_id": target, "selling_price": "199.00"}]},
    )
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Product, target).selling_price == Decimal("199.00")
    log = db.scalar(select(AuditLog).where(AuditLog.action == "product.price_from_invoice"))
    assert log is not None and log.after["selling_price"] == "199.00"


def test_price_update_only_for_products_on_the_invoice(client: TestClient, env, docs) -> None:
    inv = read_invoice(client, env, docs)
    r = client.post(
        f"/api/v1/invoices/{inv['id']}/approve",
        headers=env["officer"],
        json={"price_updates": [{"product_id": 999999, "selling_price": "10"}]},
    )
    assert r.status_code == 422
