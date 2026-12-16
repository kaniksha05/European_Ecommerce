# Data Quality & Reconciliation Report (UCI Online Retail II + ECB FX)

Generated: `2026-12-16T15:37:48.179929+00:00`

## Pipeline Row Reconciliation

| Stage | Rows | % of Bronze |
|---|---:|---:|
| Bronze input (`online_retail_II.xlsx`, 2 sheets) | 1,067,371 | 100.00% |
| Exact duplicates removed (composite key) | 34,335 | 3.22% |
| Quarantined (failed validation rules `R1–R4`) | 11,908 | 1.12% |
| Silver valid returns (`C`-prefix credit invoices) | 17,914 | 1.68% |
| **Silver valid merchandise sales** | **1,003,214** | **93.99%** |

**Reconciliation check (`Bronze == Sales + Returns + Quarantine + Dedup`):** PASS

**FX Join Coverage (`order_date → fx_daily`):** **100.00%** (0 unmatched rows after weekend/holiday forward-fill).

**Guest Orders Preserved:** 226,637 valid sales rows (22.59%) had NULL `Customer ID` and were preserved with `is_guest_order = TRUE` rather than dropped.

## Quarantine Breakdown by Rule

| Rule ID | Description | Quarantined Rows | % of Bronze |
|---|---|---:|---:|
| `R3_NON_PRODUCT_SKU` | Non-merchandise fee/service/adjustment code (POST, DOT, M, BANK CHARGES, etc.) | 5,980 | 0.560% |
| `R2_NON_POSITIVE_PRICE` | Zero or negative unit price (write-offs, damaged stock, free samples) | 5,928 | 0.555% |
