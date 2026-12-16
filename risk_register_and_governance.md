# Risk Register, Governance Pack & AI-Use Log

---

## 1. Premortem Risk Register

| # | Risk | Category | Likelihood | Impact | Early Warning | Mitigation | Owner | Status |
|---|---|---|---|---|---|---|---|---|
| 1 | **Overlapping Excel sheets inflate revenue** (Dec 1–9, 2010 appears in both sheets + duplicate lines) | Data Quality | High | High | 34,335 exact duplicates found in `source_profile.md` | Composite-key deduplication in `silver.py` with exact count reconciled | Data Engineer | **Mitigated** (34,335 deduped; reconciled) |
| 2 | **Weekend/holiday orders fail ECB FX join** | Integration | High | High | Direct join matched only 86.92% of rows (`504/604` dates) | 739-day calendar forward-fill in `silver/fx_daily.parquet` (ADR-002) + pytest assertion | Data Engineer | **Mitigated** (100.00% FX coverage) |
| 3 | **Dropping NULL `Customer ID` erases 22.6% of revenue** | Analytical / Bias | High | High | 243,007 NULL `Customer ID` rows in Bronze | Preserve all valid sales with `is_guest_order = TRUE`; disclose guest share | Analytics Engineer | **Mitigated** (226,637 guest rows preserved) |
| 4 | **Non-product SKUs (`POST`, `DOT`, `M`) distort product rankings** | Data Quality | Medium | Medium | 5,980 fee/service rows in Bronze | Quarantine via `R3_NON_PRODUCT_SKU` so Gold reflects true merchandise | Data Engineer | **Mitigated** (5,980 quarantined) |
| 5 | **Conflating valid returns (`C`-invoices) with bad data** | Business Logic | Medium | High | 17,914 valid credit invoices worth €835K | Separate into `silver/returns.parquet`; compute `Return Rate % = SUM/SUM` | Analytics Engineer | **Mitigated** (verified to <0.001%) |
| 6 | **Mistaking gross revenue for profit margin** (no COGS in public data) | Business / Scope | Medium | Medium | Stakeholder asks for profit or ad-budget sizing | Explicitly state revenue/returns scope in proposal, README, and slides | Project Lead | **Mitigated** (scope disclosed) |

---

## 2. Data Governance, Privacy & Ethics Pack

### Licences & Attribution
- **UCI Online Retail II:** UC Irvine Machine Learning Repository (Dataset ID `502`, DOI: `10.24432/C5CG6D`, Dr. Daqing Chen, 2019), licensed under **Creative Commons Attribution 4.0 (CC BY 4.0)**.
- **ECB Daily Reference Exchange Rates:** Official European Central Bank Data Portal (`data-api.ecb.europa.eu`), public official statistical data.

### Privacy & GDPR Assessment
- **Pseudonymised identifiers only:** UCI Online Retail II contains no names, emails, addresses, or payment details — only numeric `Customer ID` codes and country names.
- **Data minimisation in Gold & BI:** The Gold layer and Google Looker Studio dashboard publish **only aggregated country, date, hour, and product metrics** — no individual customer IDs are exposed in the BI layer.

### Disclosed Limitations & Biases
- **Guest checkout bias:** `22.59%` of valid sales rows lack a `Customer ID`; all revenue totals include guest orders, while any future customer-level RFM segmentation would represent registered accounts only.
- **No cost/margin data:** Public transaction prices reflect gross selling price (excluding COGS, shipping cost, and marketing spend).
- **Historical window (2009–2011):** Findings illustrate seasonal, B2B/retail, and FX-reporting mechanics on real historical data rather than 2026 market prices.

---

## 3. AI-Use Log

| Date | Tool / Assistant | Purpose | Human Verification & Adaptation |
|---|---|---|---|
| 2026-12-16 | Antigravity (AI Coding Assistant) | Profiled UCI Online Retail II + ECB FX CSV, built DuckDB medallion pipeline (`profile.py`, `silver.py`, `gold.py`, `run.py`), 7 pytest checks, and Looker Studio 4-page Simple Dark dashboard | Verified by running full pipeline on all 1,067,371 real Bronze rows, confirming 7/7 pytest assertions pass, and visually reviewing all 4 pages in Google Looker Studio |
| 2026-12-16 | Antigravity (AI Coding Assistant) | Drafted Proposal, ADRs 0001–0002, Risk Register, Governance Pack, and 10-slide presentation | Cross-checked all KPIs (€21.89M net EUR, 39,516 orders, 3.68% return rate, 100.0% FX coverage) directly against `docs/source_profile.md` and `docs/data_quality_report.md` |
