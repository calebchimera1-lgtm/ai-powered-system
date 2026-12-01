"""Write a SYNTHETIC M-Pesa statement (CSV or Excel) in the M-Pesa portal's column layout,
for trying the statement import and for tests. Names and phone numbers are invented and
masked like the portal masks them.

    python -m scripts.make_sample_mpesa_statement --out statement.csv --rows 3000
    python -m scripts.make_sample_mpesa_statement --out statement.xlsx --from-db

--from-db also includes the shop's own M-Pesa sales of the last 30 days (by receipt number and amount), so
they show as matched after the import. A few rows are repeated and a few have the status
"Failed", to show duplicate detection and rows set aside for checking.
"""

import argparse
import csv
import random
import string
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

HEADER = [
    "Receipt No.",
    "Completion Time",
    "Details",
    "Transaction Status",
    "Paid In",
    "Withdrawn",
    "Balance",
]
NAMES = ["JOHN K", "MARY W", "PETER O", "GRACE A", "SAMUEL M", "FAITH N", "BRIAN K", "AMINA H"]
SUPPLIERS = [
    "Nairobi Wholesale Distributors",
    "Rift Valley Dairy Co-op",
    "Coast Household Supplies",
]


def receipt(rng: random.Random) -> str:
    return "T" + "".join(rng.choice(string.ascii_uppercase + string.digits) for _ in range(9))


def phone(rng: random.Random) -> str:
    return f"2547{rng.randint(10, 99)}****{rng.randint(10, 99)}"


def rows(count: int, seed: int, sales: list[tuple[str, Decimal, datetime]]) -> list[list[str]]:
    rng = random.Random(seed)
    end = datetime.now().replace(microsecond=0)
    t = end - timedelta(days=30)
    step = timedelta(seconds=max(30, int(30 * 24 * 3600 / max(count, 1))))
    balance = Decimal("25000.00")
    out: list[list[str]] = []
    for ref, amount, when in sales:  # the shop's own M-Pesa sales
        balance += amount
        out.append(
            [
                ref,
                when.strftime("%Y-%m-%d %H:%M:%S"),
                f"Customer Payment from {phone(rng)} - {rng.choice(NAMES)}",
                "Completed",
                f"{amount:.2f}",
                "",
                f"{balance:.2f}",
            ]
        )
    target = len(out) + count  # `count` rows of other transactions on top of the sales
    while len(out) < target:
        t += step
        kind = rng.random()
        if kind < 0.78:
            amt = Decimal(rng.choice([20, 35, 50, 65, 120, 245, 390, 450, 760, 1200]))
            balance += amt
            row = [
                receipt(rng),
                t,
                f"Customer Payment from {phone(rng)} - {rng.choice(NAMES)}",
                "Completed",
                f"{amt:.2f}",
                "",
                f"{balance:.2f}",
            ]
        elif kind < 0.86:
            amt = Decimal(rng.choice([3500, 4800, 6200, 9000]))
            balance -= amt
            row = [
                receipt(rng),
                t,
                f"Business Payment to {rng.choice(SUPPLIERS)}",
                "Completed",
                "",
                f"-{amt:.2f}",
                f"{balance:.2f}",
            ]
        elif kind < 0.94:
            amt = Decimal(rng.choice([15, 25, 33, 53]))
            balance -= amt
            row = [
                receipt(rng),
                t,
                "Pay Merchant Charge",
                "Completed",
                "",
                f"-{amt:.2f}",
                f"{balance:.2f}",
            ]
        elif kind < 0.97:
            amt = Decimal(rng.choice([1000, 2000, 5000]))
            balance -= amt
            row = [
                receipt(rng),
                t,
                "Withdraw to bank account",
                "Completed",
                "",
                f"-{amt:.2f}",
                f"{balance:.2f}",
            ]
        else:
            row = [
                receipt(rng),
                t,
                f"Customer Payment from {phone(rng)} - {rng.choice(NAMES)}",
                "Failed",
                "150.00",
                "",
                f"{balance:.2f}",
            ]
        if isinstance(row[1], datetime):
            row[1] = row[1].strftime("%Y-%m-%d %H:%M:%S")
        out.append(row)
    # A few rows exported twice, as happens when two statements overlap.
    for i in rng.sample(range(len(out)), k=min(25, len(out) // 50 or 1)):
        out.append(list(out[i]))
    out.sort(key=lambda r: r[1], reverse=True)  # the portal lists newest first
    return out


def from_db() -> list[tuple[str, Decimal, datetime]]:
    from sqlalchemy import select

    from app.core.config import get_settings
    from app.core.database import SessionLocal
    from app.models import Sale

    tz = get_settings().store_timezone
    with SessionLocal() as db:
        sales = db.execute(
            select(Sale.payment_reference, Sale.grand_total, Sale.sold_at).where(
                Sale.payment_method == "MPESA",
                Sale.payment_reference.is_not(None),
                Sale.sold_at >= datetime.now(UTC) - timedelta(days=30),  # one month's statement
            )
        ).all()
    out = []
    for ref, total, when in sales:
        ref = str(ref).removeprefix("STK ").strip()
        if 6 <= len(ref) <= 20 and ref.isalnum():
            local = when.astimezone(ZoneInfo(tz)).replace(
                tzinfo=None
            )  # the portal prints local time
            out.append((ref.upper(), Decimal(total).quantize(Decimal("1")), local))
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--rows", type=int, default=3000)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--from-db", action="store_true")
    a = p.parse_args()
    data = rows(a.rows, a.seed, from_db() if a.from_db else [])
    if a.out.suffix.lower() == ".xlsx":
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.append(HEADER)
        for r in data:
            ws.append(r)
        wb.save(a.out)
    else:
        with a.out.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(HEADER)
            w.writerows(data)
    print(f"Wrote {len(data)} rows (synthetic) to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
