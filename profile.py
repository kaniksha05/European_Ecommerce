"""Step 1: Automated Bronze source profiling and join key coverage (UCI Online Retail II + ECB FX)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
BRONZE_DIR = ROOT / "data" / "bronze"
DOCS_DIR = ROOT / "docs"

XLSX_PATH = BRONZE_DIR / "online_retail_II.xlsx"
ECB_PATH = BRONZE_DIR / "ecb_gbp_eur_2009_2011.csv"
RAW_PARQUET_CACHE = BRONZE_DIR / "_retail_raw.parquet"


def load_or_cache_retail_bronze(
    xlsx_path: Path = XLSX_PATH, cache_path: Path = RAW_PARQUET_CACHE
) -> tuple[Path, dict[str, int]]:
    """Read both Excel sheets (untouched raw data) and cache as Parquet for fast DuckDB scans."""
    sheet_counts: dict[str, int] = {}
    if cache_path.exists():
        con = duckdb.connect()
        try:
            rows = con.execute(
                f"SELECT source_sheet, count(*) FROM read_parquet('{cache_path.as_posix()}') GROUP BY 1 ORDER BY 1"
            ).fetchall()
            sheet_counts = {r[0]: int(r[1]) for r in rows}
            return cache_path, sheet_counts
        finally:
            con.close()

    print(f"[profile] reading Excel sheets from {xlsx_path.name} (calamine engine)...")
    frames = []
    for sheet in ["Year 2009-2010", "Year 2010-2011"]:
        df = pd.read_excel(xlsx_path, sheet_name=sheet, engine="calamine")
        # Normalize string columns so mixed-type Invoice/StockCode serialize cleanly to Parquet
        for col in ["Invoice", "StockCode", "Description", "Country"]:
            df[col] = df[col].astype("string")
        df["source_sheet"] = sheet
        sheet_counts[sheet] = len(df)
        frames.append(df)
        print(f"  -> {sheet}: {len(df):,} rows")

    full = pd.concat(frames, ignore_index=True)
    full.to_parquet(cache_path, index=False, compression="zstd")
    print(f"[profile] cached untouched raw Bronze Parquet: {cache_path.name} ({cache_path.stat().st_size / 1e6:.2f} MB)")
    return cache_path, sheet_counts


def run_profile() -> dict:
    """Profile both Bronze sources, detect anomalies, and compute FX join key coverage."""
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    raw_pq, sheet_counts = load_or_cache_retail_bronze()

    con = duckdb.connect()
    try:
        # 1. Retail basic stats
        n_retail = int(con.execute(f"SELECT count(*) FROM read_parquet('{raw_pq.as_posix()}')").fetchall()[0][0])
        date_min, date_max = con.execute(
            f"SELECT min(InvoiceDate), max(InvoiceDate) FROM read_parquet('{raw_pq.as_posix()}')"
        ).fetchall()[0]
        n_countries = int(
            con.execute(f"SELECT count(DISTINCT Country) FROM read_parquet('{raw_pq.as_posix()}')").fetchall()[0][0]
        )
        n_invoices = int(
            con.execute(f"SELECT count(DISTINCT Invoice) FROM read_parquet('{raw_pq.as_posix()}')").fetchall()[0][0]
        )
        n_skus = int(
            con.execute(f"SELECT count(DISTINCT StockCode) FROM read_parquet('{raw_pq.as_posix()}')").fetchall()[0][0]
        )

        # Null counts per original column
        orig_cols = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country"]
        null_stats = {}
        for c in orig_cols:
            nn = int(
                con.execute(
                    f'SELECT sum(CASE WHEN "{c}" IS NULL THEN 1 ELSE 0 END) FROM read_parquet(\'{raw_pq.as_posix()}\')'
                ).fetchall()[0][0]
            )
            null_stats[c] = {"nulls": nn, "pct": round(100.0 * nn / n_retail, 2)}

        # Anomaly counts (real data quality issues in Bronze)
        anomalies = con.execute(
            f"""
            SELECT
                sum(CASE WHEN Invoice LIKE 'C%' THEN 1 ELSE 0 END) AS cancellations,
                sum(CASE WHEN Quantity <= 0 AND NOT (Invoice LIKE 'C%') THEN 1 ELSE 0 END) AS non_cancel_neg_qty,
                sum(CASE WHEN Price <= 0 THEN 1 ELSE 0 END) AS non_positive_price,
                sum(CASE WHEN UPPER(TRIM(StockCode)) IN ('POST','DOT','M','BANK CHARGES','ADJUST','ADJUST2','AMAZONFEE','CRUK','D','S','TEST001','TEST002')
                         OR NOT regexp_matches(UPPER(TRIM(StockCode)), '^[0-9]{{5}}') THEN 1 ELSE 0 END) AS non_product_skus,
                sum(CASE WHEN "Customer ID" IS NULL THEN 1 ELSE 0 END) AS missing_customer_id
            FROM read_parquet('{raw_pq.as_posix()}')
            """
        ).fetchall()[0]

        exact_dups = int(
            con.execute(
                f"""
                SELECT count(*) - count(DISTINCT (Invoice, StockCode, Description, Quantity, InvoiceDate, Price, "Customer ID", Country))
                FROM read_parquet('{raw_pq.as_posix()}')
                """
            ).fetchall()[0][0]
        )

        # 2. ECB FX basic stats
        ecb_stats = con.execute(
            f"""
            SELECT
                count(*) AS rows,
                min(CAST(TIME_PERIOD AS DATE)) AS min_dt,
                max(CAST(TIME_PERIOD AS DATE)) AS max_dt,
                round(min(CAST(OBS_VALUE AS DOUBLE)), 5) AS min_rate,
                round(max(CAST(OBS_VALUE AS DOUBLE)), 5) AS max_rate,
                sum(CASE WHEN OBS_VALUE IS NULL THEN 1 ELSE 0 END) AS null_rates
            FROM read_csv_auto('{ECB_PATH.as_posix()}')
            """
        ).fetchall()[0]

        # 3. Join key coverage: direct match vs forward-filled calendar match
        direct_cov = con.execute(
            f"""
            WITH r AS (SELECT CAST(InvoiceDate AS DATE) AS dt FROM read_parquet('{raw_pq.as_posix()}')),
                 e AS (SELECT DISTINCT CAST(TIME_PERIOD AS DATE) AS dt FROM read_csv_auto('{ECB_PATH.as_posix()}'))
            SELECT
                count(*) AS total_rows,
                sum(CASE WHEN e.dt IS NOT NULL THEN 1 ELSE 0 END) AS matched_rows,
                count(DISTINCT r.dt) AS total_dates,
                count(DISTINCT CASE WHEN e.dt IS NOT NULL THEN r.dt END) AS matched_dates
            FROM r LEFT JOIN e ON r.dt = e.dt
            """
        ).fetchall()[0]

        ffill_cov = con.execute(
            f"""
            WITH cal AS (
                SELECT CAST(gs AS DATE) AS dt
                FROM generate_series(DATE '2009-12-01', DATE '2011-12-09', INTERVAL 1 DAY) AS t(gs)
            ),
            ecb_raw AS (
                SELECT CAST(TIME_PERIOD AS DATE) AS dt, CAST(OBS_VALUE AS DOUBLE) AS gbp_per_eur
                FROM read_csv_auto('{ECB_PATH.as_posix()}')
            ),
            ecb_full AS (
                SELECT
                    cal.dt,
                    LAST_VALUE(ecb_raw.gbp_per_eur IGNORE NULLS) OVER (
                        ORDER BY cal.dt ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                    ) AS gbp_per_eur
                FROM cal LEFT JOIN ecb_raw ON cal.dt = ecb_raw.dt
            ),
            r AS (SELECT CAST(InvoiceDate AS DATE) AS dt FROM read_parquet('{raw_pq.as_posix()}'))
            SELECT
                count(*) AS total_rows,
                sum(CASE WHEN f.gbp_per_eur IS NOT NULL THEN 1 ELSE 0 END) AS matched_rows,
                count(DISTINCT r.dt) AS total_dates,
                count(DISTINCT CASE WHEN f.gbp_per_eur IS NOT NULL THEN r.dt END) AS matched_dates
            FROM r LEFT JOIN ecb_full f ON r.dt = f.dt
            """
        ).fetchall()[0]

        # Top countries preview
        top_countries = con.execute(
            f"""
            SELECT Country, count(*) AS rows
            FROM read_parquet('{raw_pq.as_posix()}')
            GROUP BY 1 ORDER BY 2 DESC LIMIT 10
            """
        ).fetchall()
    finally:
        con.close()

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "retail": {
            "file": XLSX_PATH.name,
            "size_mb": round(XLSX_PATH.stat().st_size / 1e6, 2),
            "sheets": sheet_counts,
            "total_rows": n_retail,
            "columns": len(orig_cols),
            "date_min": str(date_min),
            "date_max": str(date_max),
            "distinct_invoices": n_invoices,
            "distinct_skus": n_skus,
            "distinct_countries": n_countries,
            "nulls": null_stats,
            "anomalies": {
                "cancellations_C_prefix": int(anomalies[0]),
                "non_cancel_negative_or_zero_qty": int(anomalies[1]),
                "non_positive_price": int(anomalies[2]),
                "non_standard_or_fee_skus": int(anomalies[3]),
                "missing_customer_id": int(anomalies[4]),
                "exact_duplicate_rows": exact_dups,
            },
            "top_countries": [{"country": c, "rows": int(r)} for c, r in top_countries],
        },
        "ecb_fx": {
            "file": ECB_PATH.name,
            "size_kb": round(ECB_PATH.stat().st_size / 1e3, 1),
            "rows": int(ecb_stats[0]),
            "date_min": str(ecb_stats[1]),
            "date_max": str(ecb_stats[2]),
            "gbp_per_eur_min": float(ecb_stats[3]),
            "gbp_per_eur_max": float(ecb_stats[4]),
            "null_rates": int(ecb_stats[5]),
        },
        "join_coverage": {
            "direct_business_day_only": {
                "row_coverage_pct": round(100.0 * direct_cov[1] / direct_cov[0], 2),
                "matched_dates": f"{direct_cov[3]}/{direct_cov[2]}",
            },
            "after_weekend_holiday_forward_fill": {
                "row_coverage_pct": round(100.0 * ffill_cov[1] / ffill_cov[0], 2),
                "matched_dates": f"{ffill_cov[3]}/{ffill_cov[2]}",
            },
        },
    }

    (DOCS_DIR / "source_profile.json").write_text(json.dumps(report, indent=2))

    # Write Bronze manifest
    manifest = {
        "ingested_at_utc": report["generated_at_utc"],
        "sources": {
            "uci_online_retail_ii": {
                "file": XLSX_PATH.name,
                "size_bytes": XLSX_PATH.stat().st_size,
                "origin": "https://archive.ics.uci.edu/dataset/502/online+retail+ii (DOI: 10.24432/C5CG6D)",
                "licence": "CC BY 4.0",
            },
            "ecb_gbp_eur_fx": {
                "file": ECB_PATH.name,
                "size_bytes": ECB_PATH.stat().st_size,
                "origin": "https://data-api.ecb.europa.eu/service/data/EXR/D.GBP.EUR.SP00.A",
                "licence": "Public official ECB statistical data",
            },
        },
    }
    (BRONZE_DIR / "_manifest.json").write_text(json.dumps(manifest, indent=2))

    # Render Markdown report
    lines = [
        "# Bronze Source Profile & Join Key Coverage Report",
        "",
        "Generated automatically by `src/pipeline/profile.py` (DuckDB + Calamine).",
        "",
        "## 1. Source Overview",
        "",
        "| Source | Format | Size | Rows | Date Range | Candidate Key |",
        "|---|---|---:|---:|---|---|",
        f"| `{XLSX_PATH.name}` (2 sheets) | XLSX | {report['retail']['size_mb']} MB | {n_retail:,} | {date_min} → {date_max} | none (composite line-item key needed) |",
        f"| `{ECB_PATH.name}` | CSV | {report['ecb_fx']['size_kb']} KB | {report['ecb_fx']['rows']:,} | {report['ecb_fx']['date_min']} → {report['ecb_fx']['date_max']} | `TIME_PERIOD` (date) |",
        "",
        f"- **Sheet split:** `Year 2009-2010` = **{sheet_counts['Year 2009-2010']:,}** rows · `Year 2010-2011` = **{sheet_counts['Year 2010-2011']:,}** rows",
        f"- **Cardinality:** `{n_invoices:,}` distinct invoices · `{n_skus:,}` distinct stock codes · `{n_countries}` countries",
        f"- **ECB GBP/EUR range:** `{report['ecb_fx']['gbp_per_eur_min']}` to `{report['ecb_fx']['gbp_per_eur_max']}` GBP per 1 EUR (0 nulls)",
        "",
        "## 2. Null Profile (UCI Online Retail II)",
        "",
        "| Column | Null Rows | % of Bronze |",
        "|---|---:|---:|",
    ]
    for col, st in null_stats.items():
        lines.append(f"| `{col}` | {st['nulls']:,} | {st['pct']:.2f}% |")

    a = report["retail"]["anomalies"]
    lines += [
        "",
        "## 3. Data Quality Anomalies Found in Bronze",
        "",
        "| Anomaly | Rows | % of Bronze | Planned Silver Treatment |",
        "|---|---:|---:|---|",
        f"| Exact duplicate line items | {a['exact_duplicate_rows']:,} | {100.0 * a['exact_duplicate_rows'] / n_retail:.2f}% | Deduplicate in Silver |",
        f"| Cancelled/credit invoices (`Invoice` starts with `C`) | {a['cancellations_C_prefix']:,} | {100.0 * a['cancellations_C_prefix'] / n_retail:.2f}% | Separate into `silver/returns.parquet` for return-rate KPIs |",
        f"| Non-cancellation rows with `Quantity <= 0` | {a['non_cancel_negative_or_zero_qty']:,} | {100.0 * a['non_cancel_negative_or_zero_qty'] / n_retail:.2f}% | Quarantine (`R1_INVALID_QUANTITY`) |",
        f"| Rows with `Price <= 0` (adjustments/damaged/free) | {a['non_positive_price']:,} | {100.0 * a['non_positive_price'] / n_retail:.2f}% | Quarantine (`R2_NON_POSITIVE_PRICE`) |",
        f"| Non-product fee/service SKUs (`POST`, `DOT`, `M`, etc.) | {a['non_standard_or_fee_skus']:,} | {100.0 * a['non_standard_or_fee_skus'] / n_retail:.2f}% | Quarantine (`R3_NON_PRODUCT_SKU`) |",
        f"| Missing `Customer ID` (guest/unregistered orders) | {a['missing_customer_id']:,} | {100.0 * a['missing_customer_id'] / n_retail:.2f}% | Keep in sales revenue with `is_guest_order = TRUE` flag |",
        "",
        "## 4. Join Key Coverage (`InvoiceDate` → ECB `TIME_PERIOD`)",
        "",
        "| Join Strategy | Row Coverage (%) | Dates Matched | Explanation |",
        "|---|---:|---|---|",
        f"| Direct join (ECB business days only) | {report['join_coverage']['direct_business_day_only']['row_coverage_pct']:.2f}% | {report['join_coverage']['direct_business_day_only']['matched_dates']} | ECB does not publish FX rates on weekends/bank holidays (e.g., Sunday online orders) |",
        f"| **After weekend/holiday forward-fill (ADR-002)** | **{report['join_coverage']['after_weekend_holiday_forward_fill']['row_coverage_pct']:.2f}%** | **{report['join_coverage']['after_weekend_holiday_forward_fill']['matched_dates']}** | Standard financial convention: apply latest published ECB close rate |",
        "",
    ]
    (DOCS_DIR / "source_profile.md").write_text("\n".join(lines))
    print(f"[profile] wrote {DOCS_DIR / 'source_profile.md'}")
    return report


if __name__ == "__main__":
    run_profile()
