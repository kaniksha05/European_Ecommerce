"""Automated data-quality, FX join coverage, grain uniqueness, and reconciliation tests."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
BRONZE = ROOT / "data" / "bronze"
SILVER = ROOT / "data" / "silver"
QUARANTINE = ROOT / "data" / "quarantine"
GOLD = ROOT / "data" / "gold"


def test_bronze_manifest_and_files_exist():
    manifest = json.loads((BRONZE / "_manifest.json").read_text())
    assert len(manifest["sources"]) == 2
    for meta in manifest["sources"].values():
        assert (BRONZE / meta["file"]).exists()
        assert meta["size_bytes"] > 0


def test_silver_reconciliation_no_silent_loss():
    report = json.loads((QUARANTINE / "quality_report.json").read_text())
    assert report["reconciliation_passed"] is True
    assert (
        report["bronze_rows"]
        == report["sales_rows"]
        + report["returns_rows"]
        + report["quarantined_rows"]
        + report["dedup_removed"]
    )
    assert report["valid_rate_pct"] > 90.0


def test_silver_sales_and_returns_contracts():
    con = duckdb.connect()
    try:
        bad_sales = con.execute(
            f"""
            SELECT
                sum(CASE WHEN quantity <= 0 THEN 1 ELSE 0 END),
                sum(CASE WHEN unit_price_gbp <= 0 THEN 1 ELSE 0 END),
                sum(CASE WHEN revenue_eur <= 0 THEN 1 ELSE 0 END),
                sum(CASE WHEN invoice LIKE 'C%' THEN 1 ELSE 0 END)
            FROM read_parquet('{(SILVER / "sales.parquet").as_posix()}')
            """
        ).fetchall()[0]
        bad_returns = con.execute(
            f"""
            SELECT
                sum(CASE WHEN return_qty <= 0 THEN 1 ELSE 0 END),
                sum(CASE WHEN unit_price_gbp <= 0 THEN 1 ELSE 0 END),
                sum(CASE WHEN NOT (invoice LIKE 'C%') THEN 1 ELSE 0 END)
            FROM read_parquet('{(SILVER / "returns.parquet").as_posix()}')
            """
        ).fetchall()[0]
    finally:
        con.close()
    assert bad_sales == (0, 0, 0, 0), f"Silver sales contract violated: {bad_sales}"
    assert bad_returns == (0, 0, 0), f"Silver returns contract violated: {bad_returns}"


def test_fx_forward_fill_100_percent_coverage():
    con = duckdb.connect()
    try:
        fx_days, fx_nulls = con.execute(
            f"SELECT count(*), sum(CASE WHEN eur_per_gbp IS NULL THEN 1 ELSE 0 END) "
            f"FROM read_parquet('{(SILVER / 'fx_daily.parquet').as_posix()}')"
        ).fetchall()[0]
        s_null = con.execute(
            f"SELECT sum(CASE WHEN eur_per_gbp IS NULL THEN 1 ELSE 0 END) "
            f"FROM read_parquet('{(SILVER / 'sales.parquet').as_posix()}')"
        ).fetchall()[0][0]
        r_null = con.execute(
            f"SELECT sum(CASE WHEN eur_per_gbp IS NULL THEN 1 ELSE 0 END) "
            f"FROM read_parquet('{(SILVER / 'returns.parquet').as_posix()}')"
        ).fetchall()[0][0]
    finally:
        con.close()
    assert fx_days == 739 and fx_nulls == 0
    assert s_null == 0 and r_null == 0


def test_gold_grain_uniqueness():
    con = duckdb.connect()
    try:
        checks = [
            ("dim_date.parquet", "date_key"),
            ("dim_fx_daily.parquet", "fx_date"),
            ("dim_country.parquet", "country_key"),
            ("dim_product.parquet", "stock_code"),
            ("fact_sales_daily.parquet", "order_date, country"),
            ("kpi_monthly_trends.parquet", "year_month, market_segment"),
            ("kpi_country_performance.parquet", "country"),
            ("kpi_hourly_heatmap.parquet", "iso_dow, order_hour"),
            ("kpi_product_performance.parquet", "stock_code"),
        ]
        for fname, keys in checks:
            p = (GOLD / fname).as_posix()
            total, distinct = con.execute(
                f"SELECT count(*), count(DISTINCT ({keys})) FROM read_parquet('{p}')"
            ).fetchall()[0]
            assert total == distinct and total > 0, f"Grain violation in {fname}: {total} != {distinct}"
    finally:
        con.close()


def test_gold_reconciles_to_silver():
    con = duckdb.connect()
    try:
        s_lines, s_eur = con.execute(
            f"SELECT count(*), round(sum(revenue_eur), 2) FROM read_parquet('{(SILVER / 'sales.parquet').as_posix()}')"
        ).fetchall()[0]
        r_lines, r_eur = con.execute(
            f"SELECT count(*), round(sum(return_eur), 2) FROM read_parquet('{(SILVER / 'returns.parquet').as_posix()}')"
        ).fetchall()[0]
        g_s_lines, g_s_eur, g_r_lines, g_r_eur = con.execute(
            f"SELECT sum(sales_lines), round(sum(gross_sales_eur), 2), sum(return_lines), round(sum(returns_eur), 2) "
            f"FROM read_parquet('{(GOLD / 'fact_sales_daily.parquet').as_posix()}')"
        ).fetchall()[0]
    finally:
        con.close()

    assert s_lines == g_s_lines
    assert r_lines == g_r_lines
    assert abs(s_eur - g_s_eur) < 1.0, f"Sales EUR mismatch: {s_eur} != {g_s_eur}"
    assert abs(r_eur - g_r_eur) < 1.0, f"Returns EUR mismatch: {r_eur} != {g_r_eur}"


def test_semantic_return_rate_matches_silver():
    con = duckdb.connect()
    try:
        s_eur = con.execute(
            f"SELECT sum(revenue_eur) FROM read_parquet('{(SILVER / 'sales.parquet').as_posix()}')"
        ).fetchall()[0][0]
        r_eur = con.execute(
            f"SELECT sum(return_eur) FROM read_parquet('{(SILVER / 'returns.parquet').as_posix()}')"
        ).fetchall()[0][0]
        silver_rate = 100.0 * r_eur / s_eur

        gold_rate = con.execute(
            f"SELECT 100.0 * sum(returns_eur) / sum(gross_sales_eur) "
            f"FROM read_parquet('{(GOLD / 'fact_sales_daily.parquet').as_posix()}')"
        ).fetchall()[0][0]
    finally:
        con.close()
    assert abs(silver_rate - gold_rate) < 0.001
