# Sample M-Pesa statement (SYNTHETIC)

`sample-statement.csv` is invented test data in the M-Pesa portal's column layout (Receipt
No., Completion Time, Details, Transaction Status, Paid In, Withdrawn, Balance). Phone
numbers are masked as the portal masks them. It contains customer payments, supplier
payments, charges, bank withdrawals, some "Failed" rows and some repeated rows.

Import it under **Finance → M-Pesa statements**. Make your own, including your shop's own
M-Pesa sales so they show as matched:

```bash
docker compose exec api python -m scripts.make_sample_mpesa_statement --out /app/storage/statement.csv --rows 3000 --from-db
```
