# ADR 0001: Local DuckDB + ZSTD Parquet Medallion Architecture (with Cloud Scale-Out Path)

## Status
Accepted (2026-12-16)

## Context
Our project integrates two real public datasets: UCI Online Retail II (`online_retail_II.xlsx`, 45.62 MB, 1,067,371 rows across 2 sheets) and official European Central Bank daily GBP→EUR exchange rates (`ecb_gbp_eur_2009_2011.csv`, 115.2 KB, 529 rows). We need a fast, reproducible Bronze → Silver/Quarantine → Gold pipeline that runs reliably on a student laptop and feeds Google Looker Studio with clean Gold tables.

## Options Considered
1. **Cloud Data Lake + Spark (Azure ADLS Gen2 / Databricks / AWS EMR):** Ideal for >100 GB datasets, but introduces cloud billing, cluster startup latency, and credential setup overhead unjustified for a ~46 MB source dataset.
2. **pandas + Excel/CSV end-to-end:** Slow to repeatedly parse 45 MB Excel files (~40s per run with openpyxl) and lacks declarative SQL grain checks and columnar compression.
3. **DuckDB + ZSTD Parquet (local medallion) + Google Looker Studio (cloud BI):** Uses `python-calamine` once to mirror untouched Bronze Excel to a 6.38 MB ZSTD Parquet cache, then executes all Silver, Quarantine, and Gold SQL transformations in DuckDB in **0.75 seconds**.

## Decision
We will run the medallion transformation pipeline locally using **DuckDB** and **ZSTD-compressed Parquet**, and publish the aggregated Gold CSVs (~712 KB total) to **Google Looker Studio** for cloud-hosted interactive BI visualization.

## Consequences
- **Positive:** Zero cloud compute cost; full 1.07M-row pipeline runs in **0.75s** and 7 pytest checks run in **0.08s**; clean separation between local analytical engineering and cloud BI presentation.
- **Scale-Out Path:** Because all transformations are pure SQL over Parquet with explicit Bronze/Silver/Quarantine/Gold boundaries, scaling past 100 GB requires only pointing the same SQL queries at **Azure ADLS Gen2 / AWS S3 / GCS** with **Spark SQL + Delta Lake / Apache Iceberg**.
