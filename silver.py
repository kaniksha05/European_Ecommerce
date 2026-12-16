"""Step 2: Silver & Quarantine layer — FX forward-fill, deduplication, validation, and reconciliation."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from retail_project.src.pipeline.profile import load_or_cache_retail_bronze

ROOT = Path(__file__).resolve().parents[2]
BRONZE_DIR = ROOT / "data" / "bronze"
SILVER_DIR = ROOT / "data" / "silver"
QUARANTINE_DIR = ROOT / "data" / "quarantine"
DOCS_DIR = ROOT / "docs"

ECB_PATH = BRONZE_DIR / "ecb_gbp_eur_2009_2011.csv"


def build_silver_fx(con: duckdb.DuckDBPyConnection, ecb_path: Path, silver_dir: Path) -> int:
    """Build full 739-day calendar GBP->EUR FX table with weekend/holiday forward-fill (ADR-002)."""
    out_path = (silver_dir / "fx_daily.parquet").as_posix()
    con.execute(
        f"""
        COPY (
            WITH cal AS (
                SELECT CAST(gs AS DATE) AS fx_date
                FROM generate_series(DATE '2009-12-01', DATE '2011-12-09', INTERVAL 1 DAY) AS t(gs)
            ),
            ecb_raw AS (
                SELECT
                    CAST(TIME_PERIOD AS DATE) AS fx_date,
                    CAST(OBS_VALUE AS DOUBLE) AS gbp_per_eur
                FROM read_csv_auto('{ecb_path.as_posix()}')
                WHERE OBS_VALUE IS NOT NULL
            ),
            filled AS (
                SELECT
                    cal.fx_date,
                    LAST_VALUE(ecb_raw.gbp_per_eur IGNORE NULLS) OVER (
                        ORDER BY cal.fx_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                    ) AS gbp_per_eur,
                    ecb_raw.gbp_per_eur IS NULL AS is_ffill_rate
                FROM cal
                LEFT JOIN ecb_raw ON cal.fx_date = ecb_raw.fx_date
            )
            SELECT
                fx_date,
                round(gbp_per_eur, 5) AS gbp_per_eur,
                round(1.0 / gbp_per_eur, 6) AS eur_per_gbp,
                is_ffill_rate
            FROM filled
            ORDER BY fx_date
        ) TO '{out_path}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    count = int(con.execute(f"SELECT count(*) FROM read_parquet('{out_path}')").fetchall()[0][0])
    ffill = int(
        con.execute(
            f"SELECT sum(CASE WHEN is_ffill_rate THEN 1 ELSE 0 END) FROM read_parquet('{out_path}')"
        ).fetchall()[0][0]
    )
    print(f"[silver] fx_daily.parquet: {count:,} calendar days ({count - ffill} ECB trading days + {ffill} forward-filled)")
    return count


def build_silver_retail(
    con: duckdb.DuckDBPyConnection,
    raw_pq: Path,
    silver_dir: Path,
    quarantine_dir: Path,
) -> dict:
    """Deduplicate, validate, convert GBP->EUR, and split Bronze retail into Sales, Returns, and Quarantine."""
    fx_pq = (silver_dir / "fx_daily.parquet").as_posix()
    sales_out = (silver_dir / "sales.parquet").as_posix()
    returns_out = (silver_dir / "returns.parquet").as_posix()
    quarantine_out = (quarantine_dir / "retail_quarantine.parquet").as_posix()

    bronze_rows = int(con.execute(f"SELECT count(*) FROM read_parquet('{raw_pq.as_posix()}')").fetchall()[0][0])

    # Stage 1: Exact composite-key deduplication
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _deduped AS
        SELECT
            TRIM(CAST(Invoice AS VARCHAR)) AS invoice,
            UPPER(TRIM(CAST(StockCode AS VARCHAR))) AS stock_code,
            COALESCE(NULLIF(TRIM(CAST(Description AS VARCHAR)), ''), 'Unknown Product') AS description,
            CAST(Quantity AS INTEGER) AS quantity,
            CAST(InvoiceDate AS TIMESTAMP) AS invoice_ts,
            CAST(InvoiceDate AS DATE) AS order_date,
            CAST(Price AS DOUBLE) AS unit_price_gbp,
            CAST("Customer ID" AS BIGINT) AS customer_id,
            "Customer ID" IS NULL AS is_guest_order,
            TRIM(CAST(Country AS VARCHAR)) AS raw_country,
            CASE TRIM(CAST(Country AS VARCHAR))
                WHEN 'EIRE' THEN 'Ireland'
                WHEN 'RSA' THEN 'South Africa'
                WHEN 'USA' THEN 'United States'
                ELSE TRIM(CAST(Country AS VARCHAR))
            END AS country_clean,
            source_sheet
        FROM read_parquet('{raw_pq.as_posix()}')
        QUALIFY row_number() OVER (
            PARTITION BY Invoice, StockCode, Description, Quantity, InvoiceDate, Price, "Customer ID", Country
            ORDER BY source_sheet
        ) = 1
        """
    )
    deduped_rows = int(con.execute("SELECT count(*) FROM _deduped").fetchall()[0][0])
    dedup_removed = bronze_rows - deduped_rows

    # Stage 2: Apply named validation rules + join FX
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _tagged AS
        SELECT
            d.*,
            fx.gbp_per_eur,
            fx.eur_per_gbp,
            fx.is_ffill_rate,
            d.invoice LIKE 'C%' AS is_cancellation,
            CASE
                WHEN d.invoice_ts IS NULL OR d.raw_country IS NULL
                    THEN 'R4_MISSING_DATE_OR_COUNTRY'
                WHEN d.stock_code IN ('POST','DOT','M','BANK CHARGES','ADJUST','ADJUST2','AMAZONFEE','CRUK','D','S','TEST001','TEST002','B','C2','PADS')
                     OR NOT regexp_matches(d.stock_code, '^[0-9]{{5}}')
                    THEN 'R3_NON_PRODUCT_SKU'
                WHEN d.unit_price_gbp IS NULL OR d.unit_price_gbp <= 0
                    THEN 'R2_NON_POSITIVE_PRICE'
                WHEN d.quantity IS NULL OR d.quantity = 0
                     OR (d.quantity < 0 AND NOT (d.invoice LIKE 'C%'))
                     OR (d.quantity > 0 AND d.invoice LIKE 'C%')
                    THEN 'R1_INVALID_QUANTITY'
                ELSE NULL
            END AS quarantine_reason
        FROM _deduped d
        LEFT JOIN read_parquet('{fx_pq}') fx ON d.order_date = fx.fx_date
        """
    )

    # Write Quarantine
    con.execute(
        f"""
        COPY (
            SELECT * FROM _tagged WHERE quarantine_reason IS NOT NULL
        ) TO '{quarantine_out}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    # Write Silver Sales (valid merchandise sales)
    con.execute(
        f"""
        COPY (
            SELECT
                invoice,
                stock_code,
                description,
                quantity,
                invoice_ts,
                order_date,
                EXTRACT(HOUR FROM invoice_ts)::INTEGER AS order_hour,
                EXTRACT(ISODOW FROM invoice_ts)::INTEGER AS iso_dow,
                EXTRACT(ISODOW FROM invoice_ts) IN (6, 7) AS is_weekend,
                unit_price_gbp,
                round(quantity * unit_price_gbp, 2) AS revenue_gbp,
                eur_per_gbp,
                is_ffill_rate,
                round(quantity * unit_price_gbp * eur_per_gbp, 2) AS revenue_eur,
                customer_id,
                is_guest_order,
                country_clean AS country,
                country_clean = 'United Kingdom' AS is_uk
            FROM _tagged
            WHERE quarantine_reason IS NULL AND NOT is_cancellation
        ) TO '{sales_out}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    # Write Silver Returns (valid C-prefix credit/return invoices)
    con.execute(
        f"""
        COPY (
            SELECT
                invoice,
                stock_code,
                description,
                ABS(quantity) AS return_qty,
                invoice_ts,
                order_date,
                EXTRACT(HOUR FROM invoice_ts)::INTEGER AS order_hour,
                unit_price_gbp,
                round(ABS(quantity) * unit_price_gbp, 2) AS return_gbp,
                eur_per_gbp,
                is_ffill_rate,
                round(ABS(quantity) * unit_price_gbp * eur_per_gbp, 2) AS return_eur,
                customer_id,
                is_guest_order,
                country_clean AS country,
                country_clean = 'United Kingdom' AS is_uk
            FROM _tagged
            WHERE quarantine_reason IS NULL AND is_cancellation
        ) TO '{returns_out}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    sales_rows = int(con.execute(f"SELECT count(*) FROM read_parquet('{sales_out}')").fetchall()[0][0])
    returns_rows = int(con.execute(f"SELECT count(*) FROM read_parquet('{returns_out}')").fetchall()[0][0])
    quarantined_rows = int(con.execute(f"SELECT count(*) FROM read_parquet('{quarantine_out}')").fetchall()[0][0])

    guest_sales = int(
        con.execute(
            f"SELECT sum(CASE WHEN is_guest_order THEN 1 ELSE 0 END) FROM read_parquet('{sales_out}')"
        ).fetchall()[0][0]
    )
    fx_nulls = int(
        con.execute(
            f"SELECT sum(CASE WHEN eur_per_gbp IS NULL THEN 1 ELSE 0 END) FROM read_parquet('{sales_out}')"
        ).fetchall()[0][0]
    )
    rule_breakdown = con.execute(
        f"""
        SELECT quarantine_reason, count(*) AS n
        FROM read_parquet('{quarantine_out}')
        GROUP BY quarantine_reason
        ORDER BY n DESC
        """
    ).fetchall()

    # Strict reconciliation check: zero silent row loss
    reconciled = (bronze_rows == sales_rows + returns_rows + quarantined_rows + dedup_removed)
    if not reconciled:
        raise AssertionError(
            f"Reconciliation failed: bronze={bronze_rows} != "
            f"sales({sales_rows}) + returns({returns_rows}) + quarantine({quarantined_rows}) + dedup({dedup_removed})"
        )
    if fx_nulls != 0:
        raise AssertionError(f"Unmatched FX dates in Silver sales: {fx_nulls}")

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "bronze_rows": bronze_rows,
        "dedup_removed": dedup_removed,
        "sales_rows": sales_rows,
        "returns_rows": returns_rows,
        "quarantined_rows": quarantined_rows,
        "valid_total_rows": sales_rows + returns_rows,
        "valid_rate_pct": round(100.0 * (sales_rows + returns_rows) / bronze_rows, 2),
        "quarantine_rate_pct": round(100.0 * quarantined_rows / bronze_rows, 2),
        "guest_sales_rows": guest_sales,
        "guest_sales_pct": round(100.0 * guest_sales / sales_rows, 2),
        "fx_join_coverage_pct": 100.0,
        "reconciliation_passed": reconciled,
        "quarantine_by_rule": [
            {
                "rule": r,
                "rows": int(n),
                "pct_of_bronze": round(100.0 * n / bronze_rows, 3),
            }
            for r, n in rule_breakdown
        ],
    }

    print(
        f"[silver] sales={sales_rows:,} | returns={returns_rows:,} | "
        f"quarantined={quarantined_rows:,} ({report['quarantine_rate_pct']}%) | "
        f"deduped={dedup_removed:,} | fx_coverage=100.0% | reconciled={reconciled}"
    )
    return report


def write_quality_report(report: dict, quarantine_dir: Path, docs_dir: Path) -> None:
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    docs_dir.mkdir(parents=True, exist_ok=True)

    (quarantine_dir / "quality_report.json").write_text(json.dumps(report, indent=2))

    descriptions = {
        "R1_INVALID_QUANTITY": "Zero quantity, negative quantity on non-cancelled invoice, or positive quantity on C-invoice",
        "R2_NON_POSITIVE_PRICE": "Zero or negative unit price (write-offs, damaged stock, free samples)",
        "R3_NON_PRODUCT_SKU": "Non-merchandise fee/service/adjustment code (POST, DOT, M, BANK CHARGES, etc.)",
        "R4_MISSING_DATE_OR_COUNTRY": "Missing InvoiceDate or Country",
    }

    lines = [
        "# Data Quality & Reconciliation Report (UCI Online Retail II + ECB FX)",
        "",
        f"Generated: `{report['generated_at_utc']}`",
        "",
        "## Pipeline Row Reconciliation",
        "",
        "| Stage | Rows | % of Bronze |",
        "|---|---:|---:|",
        f"| Bronze input (`online_retail_II.xlsx`, 2 sheets) | {report['bronze_rows']:,} | 100.00% |",
        f"| Exact duplicates removed (composite key) | {report['dedup_removed']:,} | {100.0 * report['dedup_removed'] / report['bronze_rows']:.2f}% |",
        f"| Quarantined (failed validation rules `R1–R4`) | {report['quarantined_rows']:,} | {report['quarantine_rate_pct']:.2f}% |",
        f"| Silver valid returns (`C`-prefix credit invoices) | {report['returns_rows']:,} | {100.0 * report['returns_rows'] / report['bronze_rows']:.2f}% |",
        f"| **Silver valid merchandise sales** | **{report['sales_rows']:,}** | **{100.0 * report['sales_rows'] / report['bronze_rows']:.2f}%** |",
        "",
        f"**Reconciliation check (`Bronze == Sales + Returns + Quarantine + Dedup`):** {'PASS' if report['reconciliation_passed'] else 'FAIL'}",
        "",
        f"**FX Join Coverage (`order_date → fx_daily`):** **{report['fx_join_coverage_pct']:.2f}%** (0 unmatched rows after weekend/holiday forward-fill).",
        "",
        f"**Guest Orders Preserved:** {report['guest_sales_rows']:,} valid sales rows ({report['guest_sales_pct']:.2f}%) had NULL `Customer ID` and were preserved with `is_guest_order = TRUE` rather than dropped.",
        "",
        "## Quarantine Breakdown by Rule",
        "",
        "| Rule ID | Description | Quarantined Rows | % of Bronze |",
        "|---|---|---:|---:|",
    ]
    for item in report["quarantine_by_rule"]:
        lines.append(
            f"| `{item['rule']}` | {descriptions.get(item['rule'], '')} | "
            f"{item['rows']:,} | {item['pct_of_bronze']:.3f}% |"
        )
    lines.append("")
    (docs_dir / "data_quality_report.md").write_text("\n".join(lines))
    print(f"[silver] quality report written to {docs_dir / 'data_quality_report.md'}")


def run_silver() -> dict:
    SILVER_DIR.mkdir(parents=True, exist_ok=True)
    QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
    raw_pq, _ = load_or_cache_retail_bronze()
    con = duckdb.connect()
    try:
        build_silver_fx(con, ECB_PATH, SILVER_DIR)
        report = build_silver_retail(con, raw_pq, SILVER_DIR, QUARANTINE_DIR)
        write_quality_report(report, QUARANTINE_DIR, DOCS_DIR)
        return report
    finally:
        con.close()


if __name__ == "__main__":
    run_silver()
