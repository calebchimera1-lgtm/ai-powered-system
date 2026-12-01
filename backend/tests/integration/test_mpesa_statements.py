"""M-Pesa statement import (Algorithm 1): CSV, Excel and PDF statements in the M-Pesa
portal's layout, read in batches in the background, with duplicates skipped, failed rows
set aside, rows classified and matched to sales and suppliers."""

# ruff: noqa: F811  (the shop fixture is imported from the sales tests)
import csv
import io
import uuid
from datetime import datetime

from fastapi.testclient import TestClient
from openpyxl import Workbook
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table
from sqlalchemy import select

from app.models import MpesaTransaction, Supplier
from app.services import statement_service
from scripts.make_sample_mpesa_statement import HEADER, rows
from tests.integration.test_invoices_api import process_all
from tests.integration.test_sales_api import shop  # noqa: F401

URL = "/api/v1/mpesa-statements"


def to_csv(table: list[list[str]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(HEADER)
    w.writerows(table)
    return buf.getvalue().encode()


def upload(client: TestClient, h: dict, data: bytes, name: str):  # type: ignore[no-untyped-def]
    return client.post(URL, headers=h, files={"file": (name, data, "application/octet-stream")})


def mpesa_sale(client: TestClient, h: dict, product: dict, ref: str) -> dict:
    r = client.post(
        "/api/v1/sales",
        headers=h,
        json={
            "client_request_id": str(uuid.uuid4()),
            "items": [{"product_id": product["id"], "quantity": "1"}],
            "payment_method": "MPESA",
            "payment_reference": ref,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_statement_is_imported_classified_and_matched(client: TestClient, shop, db) -> None:
    h = shop["manager"]
    db.add(Supplier(name="Rift Valley Dairy Co-op", payment_terms_days=30))
    db.commit()
    sale = mpesa_sale(client, shop["cashier"], shop["sugar"], "TKX7Y2LM9P")
    table = rows(
        1200,
        3,
        [("TKX7Y2LM9P", __import__("decimal").Decimal(sale["grand_total"]), datetime.now())],
    )
    r = upload(client, h, to_csv(table), "statement.csv")
    assert r.status_code == 202, r.text
    imp = r.json()
    assert imp["status"] == "QUEUED" and imp["file_type"] == "csv"
    process_all()
    out = client.get(f"{URL}/{imp['id']}", headers=h).json()
    assert out["status"] == "DONE", out
    assert out["rows_total"] == len(table) and out["rows_done"] == len(table)
    assert out["duplicates"] > 0 and out["flagged"] > 0
    assert out["imported"] + out["duplicates"] + out["flagged"] == len(table)
    assert out["matched"] + out["unmatched"] == out["imported"]
    assert all(p["reason"].startswith("status is") for p in out["problems"])
    assert float(out["cash_in"]) > 0 and float(out["cash_out"]) > 0

    tx = db.scalar(select(MpesaTransaction).where(MpesaTransaction.receipt_no == "TKX7Y2LM9P"))
    assert tx.sale_id == sale["id"] and tx.match_status == "MATCHED" and tx.direction == "IN"
    cats = set(db.scalars(select(MpesaTransaction.category)))
    assert {"CUSTOMER_PAYMENT", "SUPPLIER_PAYMENT", "CHARGE", "OTHER"} <= cats
    dairy = db.scalars(
        select(MpesaTransaction).where(MpesaTransaction.details.ilike("%Rift Valley%"))
    ).all()
    assert dairy and all(t.supplier_id and t.category == "SUPPLIER_PAYMENT" for t in dairy)

    listed = client.get(f"{URL}/transactions?match_status=MATCHED&direction=IN", headers=h).json()
    assert any(t["receipt_no"] == "TKX7Y2LM9P" for t in listed["items"])

    # The same statement again: every row is a duplicate, nothing is stored twice.
    again = upload(client, h, to_csv(table), "statement-again.csv").json()
    process_all()
    out2 = client.get(f"{URL}/{again['id']}", headers=h).json()
    assert out2["imported"] == 0 and out2["duplicates"] == len(table) - out["flagged"]


def test_sale_matched_by_amount_and_time(client: TestClient, shop, db) -> None:
    from decimal import Decimal

    sale = mpesa_sale(client, shop["cashier"], shop["bread"], "QW1E2R3T4Y")
    when = datetime.fromisoformat(sale["sold_at"]).astimezone().replace(tzinfo=None)
    from zoneinfo import ZoneInfo

    when = (
        datetime.fromisoformat(sale["sold_at"])
        .astimezone(ZoneInfo("Africa/Nairobi"))
        .replace(tzinfo=None)
    )
    amount = Decimal(sale["grand_total"])
    table = [
        [
            "TQ1W2E3R4T",
            when.strftime("%d/%m/%Y %H:%M:%S"),
            "Customer Payment from 2547**",
            "Completed",
            f"{amount:,.2f}",
            "",
            "1,000.00",
        ]
    ]
    upload(client, shop["manager"], to_csv(table), "one.csv")
    process_all()
    tx = db.scalar(select(MpesaTransaction).where(MpesaTransaction.receipt_no == "TQ1W2E3R4T"))
    assert tx.sale_id == sale["id"]


def test_excel_and_pdf_statements(client: TestClient, shop, db) -> None:
    table = rows(60, 11, [])
    wb = Workbook()
    ws = wb.active
    ws.append(HEADER)
    for r in table:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    x = upload(client, shop["manager"], buf.getvalue(), "statement.xlsx").json()
    assert x["file_type"] == "xlsx"

    pdf_rows = rows(40, 12, [])
    pbuf = io.BytesIO()
    SimpleDocTemplate(pbuf, pagesize=landscape(A4)).build([Table([HEADER, *pdf_rows])])
    p = upload(client, shop["manager"], pbuf.getvalue(), "statement.pdf").json()
    assert p["file_type"] == "pdf"
    process_all()
    for imp in (x, p):
        out = client.get(f"{URL}/{imp['id']}", headers=shop["manager"]).json()
        assert out["status"] == "DONE" and out["imported"] > 0, out


def test_not_a_statement_fails_with_a_reason(client: TestClient, shop) -> None:
    r = upload(client, shop["manager"], b"name,price\nsugar,245\n", "prices.csv").json()
    process_all()
    out = client.get(f"{URL}/{r['id']}", headers=shop["manager"]).json()
    assert out["status"] == "FAILED" and "Receipt No." in out["error"]
    bad = upload(client, shop["manager"], b"\x00\x01\x02", "x.bin")
    assert bad.status_code == 422


def test_only_finance_staff_import(client: TestClient, shop) -> None:
    r = upload(client, shop["cashier"], b"Receipt No.,Completion Time,Paid In\n", "s.csv")
    assert r.status_code == 403
    assert client.get(URL, headers=shop["cashier"]).status_code == 403


def test_parser_reads_portal_formats() -> None:
    data = (
        "Receipt No.,Completion Time,Details,Transaction Status,Paid In,Withdrawn,Balance\n"
        'RK1ABC2DEF,30-11-2026 14:22:05,Customer Payment,Completed,"1,250.00",,"5,000.00"\n'
        "RK1ABC2DEG,2026-11-30 15:00:00,Pay Merchant Charge,Completed,,-15.00,4985.00\n"
        "Total,,,,1250.00,15.00,\n"
    ).encode()
    got = statement_service.parse(data, "csv")
    assert [r.receipt for r in got] == ["RK1ABC2DEF", "RK1ABC2DEG"]
    assert str(got[0].paid_in) == "1250.00" and str(got[1].withdrawn) == "15.00"
    assert got[0].time.hour == 14 and got[0].time.tzinfo is not None
