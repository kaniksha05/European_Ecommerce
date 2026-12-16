"""Step 3: Gold layer — Kimball star schema dimensions, daily fact table, and BI KPI marts."""

from __future__ import annotations

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
SILVER_DIR = ROOT / "data" / "silver"
GOLD_DIR = ROOT / "data" / "gold"


def run_gold(silver_dir: Path = SILVER_DIR, gold_dir: Path = GOLD_DIR) -> dict[str, int]:
    """Build Gold dimensions, fact table, and pre-aggregated KPI marts from Silver Parquet."""
    gold_dir.mkdir(parents=True, exist_ok=True)
    sales = (silver_dir / "sales.parquet").as_posix()
    returns = (silver_dir / "returns.parquet").as_posix()
    fx = (silver_dir / "fx_daily.parquet").as_posix()

    con = duckdb.connect()
    counts: dict[str, int] = {}
    try:
        # 1. dim_date (739 calendar days)
        p = (gold_dir / "dim_date.parquet").as_posix()
        con.execute(
            f"""
            COPY (
                SELECT
                    CAST(strftime(d, '%Y%m%d') AS INTEGER) AS date_key,
                    d AS order_date,
                    EXTRACT(YEAR FROM d)::INTEGER AS year,
                    'Q' || EXTRACT(QUARTER FROM d)::VARCHAR AS quarter,
                    EXTRACT(MONTH FROM d)::INTEGER AS month,
                    strftime(d, '%Y-%m') AS year_month,
                    EXTRACT(ISODOW FROM d)::INTEGER AS iso_dow,
                    strftime(d, '%a') AS day_name,
                    CASE WHEN EXTRACT(ISODOW FROM d) IN (6, 7) THEN 'Weekend' ELSE 'Weekday' END AS day_type
                FROM (
                    SELECT CAST(gs AS DATE) AS d
                    FROM generate_series(DATE '2009-12-01', DATE '2011-12-09', INTERVAL 1 DAY) AS t(gs)
                )
                ORDER BY order_date
            ) TO '{p}' (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )
        counts["dim_date"] = int(con.execute(f"SELECT count(*) FROM read_parquet('{p}')").fetchall()[0][0])

        # 2. dim_fx_daily
        p = (gold_dir / "dim_fx_daily.parquet").as_posix()
        con.execute(
            f"COPY (SELECT * FROM read_parquet('{fx}') ORDER BY fx_date) "
            f"TO '{p}' (FORMAT PARQUET, COMPRESSION ZSTD)"
        )
        counts["dim_fx_daily"] = int(con.execute(f"SELECT count(*) FROM read_parquet('{p}')").fetchall()[0][0])

        # 3. dim_country
        p = (gold_dir / "dim_country.parquet").as_posix()
        con.execute(
            f"""
            COPY (
                WITH c AS (
                    SELECT DISTINCT country FROM read_parquet('{sales}')
                    UNION
                    SELECT DISTINCT country FROM read_parquet('{returns}')
                )
                SELECT
                    row_number() OVER (ORDER BY country) AS country_key,
                    country,
                    CASE WHEN country = 'United Kingdom' THEN 'UK (Home)' ELSE 'International' END AS market_segment
                FROM c
                ORDER BY country_key
            ) TO '{p}' (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )
        counts["dim_country"] = int(con.execute(f"SELECT count(*) FROM read_parquet('{p}')").fetchall()[0][0])

        # 4. dim_product (canonical most-frequent description per stock_code)
        p = (gold_dir / "dim_product.parquet").as_posix()
        con.execute(
            f"""
            COPY (
                WITH desc_freq AS (
                    SELECT stock_code, description, count(*) AS cnt
                    FROM read_parquet('{sales}')
                    GROUP BY 1, 2
                )
                SELECT stock_code, description AS canonical_description
                FROM desc_freq
                QUALIFY row_number() OVER (PARTITION BY stock_code ORDER BY cnt DESC, description) = 1
                ORDER BY stock_code
            ) TO '{p}' (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )
        counts["dim_product"] = int(con.execute(f"SELECT count(*) FROM read_parquet('{p}')").fetchall()[0][0])

        # 5. fact_sales_daily (Grain: order_date x country; fully additive for SUM/SUM ratios)
        fact_p = (gold_dir / "fact_sales_daily.parquet").as_posix()
        con.execute(
            f"""
            COPY (
                WITH s AS (
                    SELECT
                        order_date,
                        country,
                        count(*) AS sales_lines,
                        count(DISTINCT invoice) AS orders,
                        sum(quantity) AS units_sold,
                        round(sum(revenue_gbp), 2) AS gross_sales_gbp,
                        round(sum(revenue_eur), 2) AS gross_sales_eur,
                        round(sum(CASE WHEN is_guest_order THEN revenue_eur ELSE 0.0 END), 2) AS guest_sales_eur
                    FROM read_parquet('{sales}')
                    GROUP BY 1, 2
                ),
                r AS (
                    SELECT
                        order_date,
                        country,
                        count(*) AS return_lines,
                        count(DISTINCT invoice) AS return_orders,
                        sum(return_qty) AS units_returned,
                        round(sum(return_gbp), 2) AS returns_gbp,
                        round(sum(return_eur), 2) AS returns_eur
                    FROM read_parquet('{returns}')
                    GROUP BY 1, 2
                ),
                keys AS (
                    SELECT order_date, country FROM s
                    UNION
                    SELECT order_date, country FROM r
                )
                SELECT
                    k.order_date,
                    strftime(k.order_date, '%Y-%m') AS year_month,
                    k.country,
                    CASE WHEN k.country = 'United Kingdom' THEN 'UK (Home)' ELSE 'International' END AS market_segment,
                    COALESCE(s.sales_lines, 0) AS sales_lines,
                    COALESCE(s.orders, 0) AS orders,
                    COALESCE(s.units_sold, 0) AS units_sold,
                    COALESCE(s.gross_sales_gbp, 0.0) AS gross_sales_gbp,
                    COALESCE(s.gross_sales_eur, 0.0) AS gross_sales_eur,
                    COALESCE(s.guest_sales_eur, 0.0) AS guest_sales_eur,
                    COALESCE(r.return_lines, 0) AS return_lines,
                    COALESCE(r.return_orders, 0) AS return_orders,
                    COALESCE(r.units_returned, 0) AS units_returned,
                    COALESCE(r.returns_gbp, 0.0) AS returns_gbp,
                    COALESCE(r.returns_eur, 0.0) AS returns_eur,
                    round(COALESCE(s.gross_sales_eur, 0.0) - COALESCE(r.returns_eur, 0.0), 2) AS net_revenue_eur,
                    fx.gbp_per_eur,
                    fx.eur_per_gbp,
                    fx.is_ffill_rate
                FROM keys k
                LEFT JOIN s ON k.order_date = s.order_date AND k.country = s.country
                LEFT JOIN r ON k.order_date = r.order_date AND k.country = r.country
                LEFT JOIN read_parquet('{fx}') fx ON k.order_date = fx.fx_date
                ORDER BY k.order_date, k.country
            ) TO '{fact_p}' (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )
        counts["fact_sales_daily"] = int(con.execute(f"SELECT count(*) FROM read_parquet('{fact_p}')").fetchall()[0][0])

        # 6. kpi_monthly_trends (Grain: year_month x market_segment)
        p = (gold_dir / "kpi_monthly_trends.parquet").as_posix()
        con.execute(
            f"""
            COPY (
                SELECT
                    year_month,
                    market_segment,
                    sum(orders) AS orders,
                    sum(units_sold) AS units_sold,
                    round(sum(gross_sales_eur), 2) AS gross_sales_eur,
                    round(sum(returns_eur), 2) AS returns_eur,
                    round(sum(net_revenue_eur), 2) AS net_revenue_eur,
                    round(100.0 * sum(returns_eur) / NULLIF(sum(gross_sales_eur), 0), 2) AS return_rate_pct,
                    round(sum(gross_sales_eur) / NULLIF(sum(orders), 0), 2) AS aov_eur,
                    round(avg(eur_per_gbp), 4) AS avg_eur_per_gbp
                FROM read_parquet('{fact_p}')
                GROUP BY 1, 2
                ORDER BY 1, 2
            ) TO '{p}' (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )
        counts["kpi_monthly_trends"] = int(con.execute(f"SELECT count(*) FROM read_parquet('{p}')").fetchall()[0][0])

        # 7. kpi_country_performance (Grain: country)
        p = (gold_dir / "kpi_country_performance.parquet").as_posix()
        con.execute(
            f"""
            COPY (
                SELECT
                    country,
                    market_segment,
                    sum(orders) AS orders,
                    sum(units_sold) AS units_sold,
                    round(sum(gross_sales_eur), 2) AS gross_sales_eur,
                    round(sum(returns_eur), 2) AS returns_eur,
                    round(sum(net_revenue_eur), 2) AS net_revenue_eur,
                    round(100.0 * sum(returns_eur) / NULLIF(sum(gross_sales_eur), 0), 2) AS return_rate_pct,
                    round(sum(gross_sales_eur) / NULLIF(sum(orders), 0), 2) AS aov_eur
                FROM read_parquet('{fact_p}')
                GROUP BY 1, 2
                ORDER BY net_revenue_eur DESC
            ) TO '{p}' (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )
        counts["kpi_country_performance"] = int(con.execute(f"SELECT count(*) FROM read_parquet('{p}')").fetchall()[0][0])

        # 8. kpi_hourly_heatmap (Grain: iso_dow x day_name x order_hour)
        p = (gold_dir / "kpi_hourly_heatmap.parquet").as_posix()
        con.execute(
            f"""
            COPY (
                WITH per_day_hr AS (
                    SELECT
                        order_date,
                        iso_dow,
                        strftime(order_date, '%a') AS day_name,
                        order_hour,
                        count(DISTINCT invoice) AS orders,
                        sum(revenue_eur) AS rev_eur
                    FROM read_parquet('{sales}')
                    GROUP BY 1, 2, 3, 4
                )
                SELECT
                    iso_dow,
                    day_name,
                    order_hour,
                    count(*) AS observed_days,
                    sum(orders) AS total_orders,
                    round(avg(orders), 1) AS avg_orders_per_hour,
                    round(sum(rev_eur), 2) AS total_rev_eur,
                    round(avg(rev_eur), 0) AS avg_rev_eur_per_hour
                FROM per_day_hr
                GROUP BY 1, 2, 3
                ORDER BY 1, 3
            ) TO '{p}' (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )
        counts["kpi_hourly_heatmap"] = int(con.execute(f"SELECT count(*) FROM read_parquet('{p}')").fetchall()[0][0])

        # 9. kpi_product_performance (Grain: stock_code)
        p = (gold_dir / "kpi_product_performance.parquet").as_posix()
        dim_prod = (gold_dir / "dim_product.parquet").as_posix()
        con.execute(
            f"""
            COPY (
                WITH s AS (
                    SELECT
                        stock_code,
                        count(DISTINCT invoice) AS orders,
                        sum(quantity) AS units_sold,
                        round(sum(revenue_eur), 2) AS gross_sales_eur
                    FROM read_parquet('{sales}')
                    GROUP BY 1
                ),
                r AS (
                    SELECT
                        stock_code,
                        sum(return_qty) AS units_returned,
                        round(sum(return_eur), 2) AS returns_eur
                    FROM read_parquet('{returns}')
                    GROUP BY 1
                )
                SELECT
                    s.stock_code,
                    dp.canonical_description AS description,
                    s.orders,
                    s.units_sold,
                    COALESCE(r.units_returned, 0) AS units_returned,
                    s.gross_sales_eur,
                    COALESCE(r.returns_eur, 0.0) AS returns_eur,
                    round(s.gross_sales_eur - COALESCE(r.returns_eur, 0.0), 2) AS net_revenue_eur,
                    round(100.0 * COALESCE(r.returns_eur, 0.0) / NULLIF(s.gross_sales_eur, 0), 2) AS return_rate_pct
                FROM s
                LEFT JOIN r ON s.stock_code = r.stock_code
                LEFT JOIN read_parquet('{dim_prod}') dp ON s.stock_code = dp.stock_code
                ORDER BY net_revenue_eur DESC
            ) TO '{p}' (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )
        counts["kpi_product_performance"] = int(con.execute(f"SELECT count(*) FROM read_parquet('{p}')").fetchall()[0][0])

        for name, n in counts.items():
            print(f"[gold] {name}.parquet: {n:,} rows")
        return counts
    finally:
        con.close()


if __name__ == "__main__":
    run_gold()
