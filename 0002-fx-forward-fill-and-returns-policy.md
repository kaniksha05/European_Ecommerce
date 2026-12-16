# ADR 0002: ECB FX Weekend Forward-Fill, Returns Separation & Semantic-Layer Ratio Policy

## Status
Accepted (2026-12-16)

## Context
Profiling our Bronze datasets revealed three critical analytical traps:
1. **Weekend/Holiday FX Gap (13.08% unmatched rows):** The ECB publishes reference exchange rates only on European business days (`523` trading days in our window), whereas online retail orders occur on Sundays and UK bank holidays. A direct date join matches only **86.92%** of rows (`504/604` order dates), while GBP/EUR fluctuated by **12.5%** (`0.8104` to `0.9114`) over 2009–2011.
2. **Conflating Returns with Corrupted Data:** `19,494` Bronze rows have `Invoice` starting with `'C'` and negative `Quantity`. Dropping them as "bad data" would overstate net revenue by **€835,388** and hide country-level return problems (e.g., France's 5.72% return rate).
3. **22.77% Missing `Customer ID` (Guest Orders) & Average-of-Ratios Error:** Dropping NULL `Customer ID` rows would silently erase **22.6% of valid sales revenue**. Similarly, averaging pre-computed line-level return rates or order values violates ratio additivity.

## Decision
1. **ECB FX Forward-Fill:** Generate a continuous 739-day calendar (`2009-12-01` to `2011-12-09`) in `silver/fx_daily.parquet` and forward-fill weekends/holidays using the latest published ECB close rate (`LAST_VALUE(... IGNORE NULLS)`), flagging imputed days with `is_ffill_rate = TRUE`. This lifts FX join coverage from **86.92% → 100.00%**.
2. **Separate Returns Table:** Route valid `C`-prefix credit invoices (`Quantity < 0`, `Price > 0`, merchandise SKU) into `silver/returns.parquet` rather than Quarantine, reserving Quarantine (`R1–R4`) strictly for non-merchandise fees (`POST`, `DOT`, `M`), zero/negative prices, and impossible quantities.
3. **Preserve Guest Orders & Additive Gold Sums:** Keep NULL `Customer ID` sales with `is_guest_order = TRUE`. Store additive `gross_sales_eur`, `returns_eur`, and `orders` in `fact_sales_daily.parquet` so BI computes `Return Rate % = SUM(returns_eur) / SUM(gross_sales_eur)` and `AOV = SUM(gross_sales_eur) / SUM(orders)` accurately at every slice.

## Consequences
- **Positive:** 100.00% FX join coverage (verified by `test_fx_forward_fill_100_percent_coverage`); zero silent row loss (`Bronze == Sales + Returns + Quarantine + Dedup`); Gold return rate reconciles to Silver within `<0.001%` (`test_semantic_return_rate_matches_silver`).
- **Negative / Disclosure:** Weekend orders use Friday's ECB close rate (standard accounting practice); customer-retention metrics must filter to `is_guest_order = FALSE` and disclose the 22.6% guest-order share.
