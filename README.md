# AI-Driven Smart Inventory Management and Automated Receipt Digitization System

An inventory platform for supermarkets: inventory, POS, procurement, AI receipt/invoice digitization (OpenCV + OCR), demand forecasting, anomaly detection and financial analytics in KES.

**Stack:** React + TypeScript + Tailwind · FastAPI + SQLAlchemy + Alembic · PostgreSQL 16 · Docker Compose
· OpenCV + Tesseract OCR · pandas, scikit-learn, statsmodels (all CPU-only)

**Documentation:** [docs/README.md](docs/README.md) lists everything:
- architecture, use-case and data-flow diagrams
- ERD and database schema
- API reference
- AI methods and evaluations
- testing
- installation
- user manual

## Status

| Phase | Scope | State |
|---|---|---|
| 1. Foundation | Docker stack, database + migrations, authentication, role-based access, user management, password reset, sessions, audit log, worker queue, app shell | **Done** |
| 2. Core inventory | Products (SKU, barcodes, photos, min/max, expiry), categories, suppliers and their prices, append-only stock ledger with weighted average cost, expiry batches (oldest first), stock counts and adjustments with manager approval, damaged/expired write-offs | **Done** |
| 3. Sales & procurement | Point of sale (barcode, cash/M-Pesa/card, discounts, VAT, receipts), sales history and cash-up, returns with manager approval, purchase orders, goods received (stock, average cost, batches, supplier prices, price-change and duplicate-invoice checks), expenses, profit analytics | **Done** |
| 4. AI receipt digitization | Invoice photo/scan/PDF upload, OpenCV clean-up (perspective, deskew, binarise), Tesseract OCR, field and line extraction checked by arithmetic, product matching that learns supplier names, side-by-side human review, approval into stock as a goods-received note, honest accuracy evaluation | **Done** |
| 5. Forecasting & anomalies | Per-product demand forecasts (six models compared by backtest), stock-out dates, reorder points and draft purchase orders, irregularity detection (rules + Isolation Forest) with a review workflow, in-app notifications (low stock, expiry, approvals, predicted shortages, irregularities) | **Done** |
| 6. Dashboard, reports & finalization | Management dashboard with date and category filters, 10 reports in PDF/Excel/CSV, nightly verified backups with tested restore, end-to-end test of the demonstration scenario, full documentation | **Done** |
| Add-on: M-Pesa statement import | Upload a CSV, Excel or PDF statement from the M-Pesa portal; read in the background in batches of 500 rows; duplicates skipped by receipt number, non-completed rows set aside, cash in/out classified and matched to sales and suppliers | **Done** |
| Add-on: AI accounting assistant | Chat assistant (any AI provider: Anthropic Claude or any OpenAI-compatible API such as OpenAI, Gemini, Groq, DeepSeek, OpenRouter, Mistral or a local Ollama; chosen and keyed in the app) that answers from the shop's own books (income statement, daily sales, best sellers, expenses, stock, invoices, audit log) within each user's permissions, reads attached receipts and invoices, takes spoken questions and reads answers aloud (English or Kiswahili), prepares expenses and invoice uploads that a person confirms, and logs every conversation; optional AI vision reading of scanned invoices with Tesseract as fallback. Needs an API key from any provider (Administration → AI settings) ([installation guide, 6c](docs/installation.md)) | **Done** |

## Quick start (Docker)

Requirements: Docker 24+ with Compose v2, Git, 4 GB RAM minimum (8 GB recommended).

1. Create `.env` with random secrets (or copy `.env.example` and edit it):

```bash
make env
```

2. Build and start the database, API, worker and web server:

```bash
docker compose up -d --build
```

3. Create the first Super Administrator (it prompts for the details and password):

```bash
docker compose exec api python -m scripts.create_superadmin
```

4. Open http://localhost:8080 and sign in.

Optional, for demonstrations only: create one **demo** account per role (password `Demo@2026!`) and a small **synthetic** catalogue (10 products incl. sugar, rice, cooking oil, maize flour, milk, bread, soap and bottled water; 3 demo suppliers). Never run these on a real store's database.

```bash
docker compose exec -e ENVIRONMENT=development api python -m scripts.seed_demo_users
```

```bash
docker compose exec -e ENVIRONMENT=development api python -m scripts.seed_demo_catalog --history-days 180
```

`--history-days` (optional, up to 730) simulates that many days of trading through the real services: sales with weekly and month-end patterns, deliveries, returns and expenses. It is seeded, so it produces the same data every time (`--seed` gives a different year). 180 days takes about two minutes; forecasting needs at least 8 weeks for its better models. It also records everyday back-office noise and a few labelled irregularities for the anomaly detector, and queues a forecast and an irregularity scan when it finishes.

API documentation (OpenAPI) is available at http://localhost:8080/api/docs.

Stop the stack with `docker compose down`. Data is kept in Docker volumes; `docker compose down -v` deletes it.

## How staff accounts work

- Only a **Super Administrator** creates accounts (Users → Add staff member). Store Managers can view them.
- By default a new account gets a **one-time setup link** (valid 30 minutes) to hand to the staff member, who chooses their own password. Alternatively, set a temporary password, which must be changed at first sign-in.
- Forgotten password: an administrator opens the user's ⋯ menu → *Create reset link*.
- Five wrong passwords lock an account for 15 minutes; an administrator can unlock it sooner.
- Deactivating an account or choosing *Sign out everywhere* takes effect immediately.
- Every sign-in, failed sign-in and administrative change is recorded in the **Audit log**.

## Development

Backend (Python 3.12, needs a local PostgreSQL 16):

```bash
cd backend && python3.12 -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
```

```bash
alembic upgrade head && uvicorn app.main:app --reload
```

Frontend (Node 20+), proxies `/api` to `localhost:8000`:

```bash
cd frontend && npm install && npm run dev
```

Alternatively, `make dev` runs the database and API in Docker with hot reload.

## Tests

Backend tests run against a real PostgreSQL database (`inventory_test`, created automatically). Set `TEST_DATABASE_URL` to use a different server.

```bash
cd backend && python -m pytest
```

```bash
cd frontend && npm test
```

Current results (end of Phase 6): **287 backend tests** and **77 frontend tests**, all passing; see [docs/testing.md](docs/testing.md). They include hand-computed weighted-average-cost and margin checks, oldest-expiry-first batch deduction, the negative-stock guard, the append-only ledger trigger, and two concurrency tests (two tills selling the last stock at the same moment cannot oversell).

Each phase is also exercised end-to-end in a real browser against the Docker stack. Phase 6 (on a fresh clone installed by following [docs/installation.md](docs/installation.md)): the manager's dashboard with period and category filters, downloading reports in each format, the officer's stock-only dashboard and inventory reports, the cashier limited to their own daily sales, a backup from the Backups page, and the dashboard at phone width. Phase 5: the notification bell, the forecast list and a product's forecast chart, a draft purchase order created from reorder suggestions, a manager reviewing an irregularity (a note is required), the notification centre, the cashier kept out, and the forecast at phone width. Phase 4: a phone photo of an invoice read, corrected (invoice number, one unmatched product chosen by hand) and approved into stock; the same file refused a second time; a PDF read from its text layer; a scanned till receipt; the review screen at phone width; a cashier blocked. Phase 3: scanning at the till (including rapid repeat scans), cash and M-Pesa sales, a cashier return approved by a manager, a purchase order received in part with a supplier price rise flagged, a duplicate supplier invoice refused, expenses, the profit page, and the till at phone width. Phase 2: barcode/typo search, creating a product with opening stock, photo upload, barcode generation, a count correction, a large adjustment held for and approved by a manager, a write-off, and the cashier's read-only phone view.

## How stock works

- Stock changes only through ledger movements (opening stock, receipts, sales, returns, adjustments, write-offs). Each records who, when, how much and the running balance. The database refuses edits or deletions of ledger rows.
- Cost of stock uses the **weighted average cost** (WAC): each receipt blends its price into the average; sales and write-offs are valued at the current average.
- Perishables can **track expiry**: each delivery is a batch, and sales and write-offs take the oldest-expiring stock first.
- Stock cannot go below zero unless a Super Administrator explicitly authorises it.
- Manual adjustments worth more than **KES 5,000** at cost wait for a Store Manager's approval (configurable: `STOCK_ADJUSTMENT_APPROVAL_THRESHOLD`). Nobody can approve their own request.
- Cashiers see prices and stock levels, never costs or margins.

## How sales and profit work

- Shelf prices include VAT; VAT is extracted per line (`price × rate / (100 + rate)`). A whole-sale discount is spread across lines in proportion to their value, so each line's VAT stays correct.
- Each sale records the cost of every line at that moment (weighted average cost), so profit is exact even when supplier prices change later.
- Cashiers may discount up to **10%** (`MAX_CASHIER_DISCOUNT_PERCENT`); more needs a Store Manager and is recorded in the audit log.
- The till sends a one-time request id with each sale, so a double-click or a network retry can never record the same sale twice. Two tills selling the last items at the same moment cannot oversell.
- Returns refund the discounted price actually paid. Resaleable items go back into stock (into their original expiry batch); damaged items are refunded but count as a stock loss. Cashiers' returns wait for a manager.
- Supplier costs are entered **excluding VAT** (input VAT is reclaimable). The same supplier invoice number cannot be received twice, and cost changes of **10%** or more are flagged (`PRICE_CHANGE_ALERT_PERCENT`).
- Profit definitions: Revenue = sales excluding VAT, minus refunds excluding VAT. Gross profit = Revenue − cost of goods sold. Net profit (estimate) = gross profit − stock losses ± stock adjustments − operating expenses.
- Receipt header details come from `.env`: `STORE_NAME`, `STORE_ADDRESS`, `STORE_PHONE`, `STORE_KRA_PIN`, `RECEIPT_FOOTER`.

## How forecasting and irregularities work

**Insights → Demand forecast.** Every night (and on request) the worker learns from up to a year of daily sales.
- Six models compete for each product: two simple baselines, a moving average, Holt-Winters, Croston for slow sellers, and a gradient-boosting model that knows weekdays, month-end paydays and Kenyan public holidays.
- Each model forecasts past weeks it has not seen, and the most accurate one is used for that product.
- The page shows the next 4 weeks with an 80% range, the date stock is expected to run out, and the reorder point (sales over the supplier lead time plus safety stock).
- **Reorder suggestions** turns these into a draft purchase order per supplier, which someone checks and sends.

**Insights → Irregularities** (Store Manager, Super Admin).
- Each product's and each person's daily adjustments, write-offs, returns and refunds are compared with their own normal over the previous 90 days.
- Clear rules (for example, many adjustments in one day) and an Isolation Forest flag unusual days. Each alert says why it was raised, what is at stake in KES, and what to check.
- Alerts are prompts to investigate, never accusations. Alerts about a member of staff are visible only to managers, and nobody reviews their own.
- A manager records *issue found* or *no issue*. That outcome is the honest measure of how useful the alerts are.

**Notifications** (the bell) cover:
- low and out of stock, at the moment a sale crosses the line
- batches near expiry
- approvals waiting
- predicted shortages
- irregularities

Each person gets their own copy, at most once a day per item.

**Accuracy, measured on a simulated year the engines were never tuned on:**
- The chosen forecasts were about 25% more accurate than "same weekday last week" (MASE 0.75).
- The 80% range held the real figure on 72.5% of days. It is too narrow, and the report says so.
- Irregularity detection caught every injected case with 93% precision, but those cases are clear-cut and synthetic.

Method, limits and full tables: [docs/ai/forecasting-and-anomalies.md](docs/ai/forecasting-and-anomalies.md).

## How invoice scanning works

Purchasing → **Scan invoices**. Photograph the invoice (or upload a scan or PDF). A background worker straightens and cleans the image, reads it with Tesseract (a PDF with a text layer is read directly; with an AI provider set up, the AI model reads it instead and Tesseract is the fallback) and proposes the supplier, invoice number, date, totals and lines, each matched to a catalogue product.

- **Nothing reaches stock until a person approves it.** The review screen shows the document beside the fields; unclear fields are highlighted, and a product matched only by a similar name must be confirmed.
- The lines are checked by arithmetic (quantity × price = total; lines add up to the subtotal), as are the totals, the date and the cost changes. The same supplier invoice number cannot be approved twice, and the same file cannot be uploaded twice.
- Approval creates a normal goods-received note (stock, average cost, batches, supplier prices). VAT-inclusive prices are converted to cost excluding VAT.
- It learns: how each supplier writes each product is remembered on approval, so the next invoice matches exactly.
- The share of lines reviewers had to correct is shown on the page. That is the real-world accuracy measure.

Accuracy on 60 **synthetic** test invoices that were never used for tuning: line items F1 98.1%, date, total and supplier 100%, invoice number 90%, 0.9 s per document. These figures are for the Tesseract reader; the optional AI vision reader has not been measured on this set (that needs the shop's API key: run `scripts/evaluate_ocr.py` with it). Real invoices will be harder; see [docs/ai/ocr-methodology.md](docs/ai/ocr-methodology.md) for the method, failure analysis and limits, and [sample-data/invoices](sample-data/invoices) for 12 labelled synthetic samples to try.

## Dashboard, reports and backups

- **Home** is the management dashboard for managers, admins and inventory officers. Officers see the stock and forecast panels without money figures. It covers today's and the period's sales, gross profit, stock value, low stock, expiry, predicted shortages, pending approvals, irregularities, revenue by day and category, and fast and slow movers. Filter by period and category.
- **Insights → Reports** has 10 reports as PDF, Excel or CSV: inventory valuation, daily and monthly sales, profitability, purchase history, supplier performance, stock movement summary, expired and damaged stock, irregularities, and demand forecast. What you can download depends on your role, and every export is audited.
- **Backups** run nightly: a database dump plus uploaded files, checksummed and verified, keeping 7 daily, 4 weekly and 5 manual backups. A Super Admin can make and download them under **Administration → Backups**. To restore, use `make restore NAME=…`; it was tested end to end and is described in [docs/installation.md](docs/installation.md#4-backups-and-recovery).

## Security notes

- Passwords: Argon2id. Tokens: 15-minute JWT access token kept in memory + rotating refresh token in an HttpOnly, SameSite=Strict cookie, stored hashed server-side. Reuse of an old refresh token revokes the session.
- Secrets come only from `.env` (git-ignored). In production mode the API refuses to start with the default JWT secret.
- When serving over HTTPS, set `COOKIE_SECURE=true` and `FRONTEND_URL=https://…` in `.env`.
