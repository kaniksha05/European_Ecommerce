# Bronze Source Profile & Join Key Coverage Report

Generated automatically by `src/pipeline/profile.py` (DuckDB + Calamine).

## 1. Source Overview

| Source | Format | Size | Rows | Date Range | Candidate Key |
|---|---|---:|---:|---|---|
| `online_retail_II.xlsx` (2 sheets) | XLSX | 45.62 MB | 1,067,371 | 2009-12-01 07:45:00 → 2011-12-09 12:50:00 | none (composite line-item key needed) |
| `ecb_gbp_eur_2009_2011.csv` | CSV | 115.2 KB | 529 | 2009-12-01 → 2011-12-09 | `TIME_PERIOD` (date) |

- **Sheet split:** `Year 2009-2010` = **525,461** rows · `Year 2010-2011` = **541,910** rows
- **Cardinality:** `53,628` distinct invoices · `5,305` distinct stock codes · `43` countries
- **ECB GBP/EUR range:** `0.8104` to `0.9114` GBP per 1 EUR (0 nulls)

## 2. Null Profile (UCI Online Retail II)

| Column | Null Rows | % of Bronze |
|---|---:|---:|
| `Invoice` | 0 | 0.00% |
| `StockCode` | 0 | 0.00% |
| `Description` | 4,382 | 0.41% |
| `Quantity` | 0 | 0.00% |
| `InvoiceDate` | 0 | 0.00% |
| `Price` | 0 | 0.00% |
| `Customer ID` | 243,007 | 22.77% |
| `Country` | 0 | 0.00% |

## 3. Data Quality Anomalies Found in Bronze

| Anomaly | Rows | % of Bronze | Planned Silver Treatment |
|---|---:|---:|---|
| Exact duplicate line items | 34,335 | 3.22% | Deduplicate in Silver |
| Cancelled/credit invoices (`Invoice` starts with `C`) | 19,494 | 1.83% | Separate into `silver/returns.parquet` for return-rate KPIs |
| Non-cancellation rows with `Quantity <= 0` | 3,457 | 0.32% | Quarantine (`R1_INVALID_QUANTITY`) |
| Rows with `Price <= 0` (adjustments/damaged/free) | 6,207 | 0.58% | Quarantine (`R2_NON_POSITIVE_PRICE`) |
| Non-product fee/service SKUs (`POST`, `DOT`, `M`, etc.) | 6,093 | 0.57% | Quarantine (`R3_NON_PRODUCT_SKU`) |
| Missing `Customer ID` (guest/unregistered orders) | 243,007 | 22.77% | Keep in sales revenue with `is_guest_order = TRUE` flag |

## 4. Join Key Coverage (`InvoiceDate` → ECB `TIME_PERIOD`)

| Join Strategy | Row Coverage (%) | Dates Matched | Explanation |
|---|---:|---|---|
| Direct join (ECB business days only) | 86.92% | 504/604 | ECB does not publish FX rates on weekends/bank holidays (e.g., Sunday online orders) |
| **After weekend/holiday forward-fill (ADR-002)** | **100.00%** | **604/604** | Standard financial convention: apply latest published ECB close rate |
