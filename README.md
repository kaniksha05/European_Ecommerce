# European E-Commerce Revenue, Returns & FX Analytics

**Business Question:**
> *"Which country markets, product lines, and seasonal windows should a European e-commerce category manager prioritize for promotions and return-reduction based on net EUR revenue, return/cancellation rates, and order-value patterns over 2009–2011?"*

*(Scope note: Guides market, product, and seasonal prioritization using real historical transactions and official ECB exchange rates. Estimating exact marketing budgets or net profit margins would additionally require COGS and ad-spend data.)*

---

## Live BI Dashboard (Google Looker Studio)
- **4-Page Dark-Mode Executive Dashboard:** https://datastudio.google.com/reporting/97bb99d2-9ba2-4d1f-8104-0b555772257e/page/iBfFG/edit
  - Page 1: **Executive** · Page 2: **Trends & Timing** · Page 3: **Returns & Quality** · Page 4: **Markets & Products**

---

## Quick Start (Reproducible End-to-End Run)

From the parent workspace directory:

```bash
# 1. Install dependencies (Python 3.11+)
pip install -r retail_project/requirements.txt

# 2. Run the full medallion pipeline (Profile -> Silver/Quarantine -> Gold)
python -m retail_project.src.pipeline.run

# 3. Export Gold CSVs for Looker Studio / Power BI
python -m retail_project.src.dashboard.export_powerbi

# 4. Run all 7 automated data-quality & reconciliation tests
pytest -v retail_project/tests/test_pipeline.py
```

---

## Architecture & Medallion Layers

```
Real Public Sources
  1. UCI Online Retail II (online_retail_II.xlsx · 1,067,371 rows · CC BY 4.0)
  2. Official ECB Daily GBP->EUR FX (ecb_gbp_eur_2009_2011.csv · 529 trading days)
        │
        ▼  src/pipeline/profile.py (DuckDB + Calamine)
Bronze (data/bronze/) — untouched raw files + lossless Parquet cache + _manifest.json
        │
        ▼  src/pipeline/silver.py (DuckDB)
   ├── Silver Sales (1,003,214 rows · 93.99% · EUR-converted · 100% FX coverage)
   ├── Silver Returns (17,914 rows · 1.68% · C-prefix credit invoices)
   ├── Silver FX Daily (739 calendar days · 523 ECB trading + 216 forward-filled)
   └── Quarantine (11,908 rows · 1.12% · R1–R4 rules) + 34,335 exact duplicates removed
        │
        ▼  src/pipeline/gold.py (DuckDB)
Gold Star Schema (data/gold/)
   ├── Dimensions: dim_date, dim_fx_daily, dim_country, dim_product
   ├── Fact: fact_sales_daily (grain: order_date x country)
   └── KPI Marts: kpi_monthly_trends, kpi_country_performance,
                  kpi_hourly_heatmap, kpi_product_performance
        │
        ▼  Google Looker Studio (4-Page Simple Dark Executive Report)
```

---

## Repository Map

| Path | Description |
|---|---|
| `src/pipeline/profile.py` | Automated Bronze profiling & FX join key coverage (86.92% → 100.00%) |
| `src/pipeline/silver.py` | FX forward-fill, deduplication, `R1–R4` quarantine, strict reconciliation |
| `src/pipeline/gold.py` | Kimball star schema dimensions, daily fact table, and BI KPI marts |
| `src/pipeline/run.py` | Single-command pipeline orchestrator (`0.75s` runtime) |
| `src/dashboard/export_powerbi.py` | Exports Gold CSVs & workbook for Looker Studio / Power BI |
| `tests/test_pipeline.py` | 7 pytest checks (contracts, 100% FX coverage, grain uniqueness, reconciliation) |
| `docs/project_proposal.md` | Checkpoint 1 Proposal (5 elements + Heilmeier test + MoSCoW) |
| `docs/source_profile.md` | Automated Bronze source profile & join coverage report |
| `docs/data_quality_report.md` | Automated row reconciliation & quarantine breakdown |
| `docs/LOOKER_STUDIO_GUIDE.md` | Looker Studio calculated fields & 6-chart specification |
| `docs/adr/0001-duckdb-parquet-medallion.md` | ADR-001: Engine, storage & cloud scale-out path |
| `docs/adr/0002-fx-forward-fill-and-returns-policy.md` | ADR-002: ECB FX forward-fill, returns separation & `SUM/SUM` ratios |
| `docs/risk_register_and_governance.md` | Premortem risk register, GDPR/ethics pack & AI-use log |
