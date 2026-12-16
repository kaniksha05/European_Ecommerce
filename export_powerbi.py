"""Export Gold star schema & Data Quality summary for Power BI Service (XLSX) & Power BI Desktop (CSV)."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
GOLD_DIR = ROOT / "data" / "gold"
QUARANTINE_DIR = ROOT / "data" / "quarantine"
PBI_DIR = ROOT / "powerbi"
CSV_DIR = PBI_DIR / "gold_exports"


def export_for_powerbi() -> Path:
    PBI_DIR.mkdir(parents=True, exist_ok=True)
    CSV_DIR.mkdir(parents=True, exist_ok=True)

    tables = [
        "dim_date",
        "dim_fx_daily",
        "dim_country",
        "dim_product",
        "fact_sales_daily",
        "kpi_monthly_trends",
        "kpi_country_performance",
        "kpi_hourly_heatmap",
        "kpi_product_performance",
    ]

    con = duckdb.connect()
    dfs: dict[str, pd.DataFrame] = {}
    try:
        for t in tables:
            pq = (GOLD_DIR / f"{t}.parquet").as_posix()
            df = con.execute(f"SELECT * FROM read_parquet('{pq}')").fetchdf()
            dfs[t] = df
            df.to_csv(CSV_DIR / f"{t}.csv", index=False)
            print(f"[powerbi] exported CSV: {t}.csv ({len(df):,} rows)")
    finally:
        con.close()

    # Add Data Quality & Reconciliation summary table for Power BI visual #6
    qr = json.loads((QUARANTINE_DIR / "quality_report.json").read_text())
    dq_rows = [
        {"stage": "Silver Valid Sales", "rows": qr["sales_rows"], "pct_of_bronze": round(100.0 * qr["sales_rows"] / qr["bronze_rows"], 2), "category": "Valid"},
        {"stage": "Silver Valid Returns (C-invoices)", "rows": qr["returns_rows"], "pct_of_bronze": round(100.0 * qr["returns_rows"] / qr["bronze_rows"], 2), "category": "Valid"},
        {"stage": "Exact Duplicates Removed", "rows": qr["dedup_removed"], "pct_of_bronze": round(100.0 * qr["dedup_removed"] / qr["bronze_rows"], 2), "category": "Cleaned"},
    ]
    for item in qr["quarantine_by_rule"]:
        dq_rows.append(
            {
                "stage": f"Quarantine: {item['rule']}",
                "rows": item["rows"],
                "pct_of_bronze": round(item["pct_of_bronze"], 2),
                "category": "Quarantined",
            }
        )
    dq_df = pd.DataFrame(dq_rows)
    dq_df.to_csv(CSV_DIR / "kpi_data_quality.csv", index=False)
    dfs["kpi_data_quality"] = dq_df
    print(f"[powerbi] exported CSV: kpi_data_quality.csv ({len(dq_df)} rows)")

    # Bundle all Gold tables into a single multi-sheet Excel workbook for 1-click Power BI Service upload
    xlsx_out = PBI_DIR / "retail_gold_for_powerbi.xlsx"
    with pd.ExcelWriter(xlsx_out, engine="openpyxl") as writer:
        for name, df in dfs.items():
            # Excel sheet names max 31 chars
            sheet_name = name[:31]
            df.to_excel(writer, sheet_name=sheet_name, index=False)
    print(f"[powerbi] wrote multi-sheet workbook: {xlsx_out.name} ({xlsx_out.stat().st_size / 1e6:.2f} MB)")
    return xlsx_out


if __name__ == "__main__":
    export_for_powerbi()
