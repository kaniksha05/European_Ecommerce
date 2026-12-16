# Google Looker Studio Build Guide — European E-Commerce Analytics

This guide walks through building the complete 6-panel BI dashboard in **Google Looker Studio** (`https://lookerstudio.google.com`) using your verified Gold CSV exports.

---

## 1. Upload Gold CSV Data Sources (File Upload Connector)

In Looker Studio → **Create** → **Data source** → **File Upload**, upload these 6 clean Gold CSVs from `retail_project/powerbi/gold_exports/`:

1. `fact_sales_daily.csv` (3,160 rows — powers KPI Scorecards, Slicers, Monthly/Daily Revenue & FX)
2. `kpi_country_performance.csv` (43 rows — powers International Market Comparison & Return Rate by Country)
3. `kpi_hourly_heatmap.csv` (85 rows — powers Day-of-Week × Hour-of-Day Order Demand Heatmap)
4. `kpi_monthly_trends.csv` (50 rows — powers Monthly Net EUR Revenue + ECB FX Rate Combo Chart)
5. `kpi_product_performance.csv` (4,707 rows — powers Top Revenue Products & High-Return SKUs)
6. `kpi_data_quality.csv` (5 rows — powers Data Quality & Reconciliation Bar Chart)

---

## 2. Calculated Fields (Semantic Layer — `SUM / SUM`, Never Average of Ratios)

On the `fact_sales_daily` data source, click **Add a field**:

- **Return Rate %** *(Display as Percent)*:
  ```
  SUM(returns_eur) / SUM(gross_sales_eur)
  ```
- **Average Order Value (EUR)** *(Display as Currency EUR)*:
  ```
  SUM(gross_sales_eur) / SUM(orders)
  ```
- **Guest Revenue Share %** *(Display as Percent)*:
  ```
  SUM(guest_sales_eur) / SUM(gross_sales_eur)
  ```

**Verification Totals (no filters):**
- Net Revenue (EUR): **€21,894,395**
- Gross Sales (EUR): **€22,729,784**
- Returns (EUR): **€835,388**
- Return Rate %: **3.68%**
- Total Orders: **39,516**

---

## 3. Exact 6-Panel Looker Studio Page Layout

### Top Controls & KPI Scorecards (Source: `fact_sales_daily`)
- **Controls:** Drop-down list on `market_segment` (`UK (Home)` / `International`) + Date Range Control on `order_date`.
- **4 Scorecards:**
  1. `net_revenue_eur` (EUR · Owner: Commercial Director)
  2. `orders` (Orders · Owner: E-Commerce Ops Lead)
  3. `Return Rate %` (% · Owner: Quality & Returns Lead)
  4. `Average Order Value (EUR)` (EUR · Owner: Category Manager)

### Chart 1 · International Country Comparison (Bar Chart · Source: `kpi_country_performance`)
- **Filter:** `market_segment = "International"` · Sort by `net_revenue_eur` DESC · Show Top 8.
- **Dimension:** `country` · **Metric:** `net_revenue_eur` (EUR).
- **Title:** `1. International Markets (Net EUR): Ireland (€696K) & Netherlands (€633K) lead EU revenue`
- **Business Explanation:** Netherlands delivers €2,950 AOV with only 0.68% returns (strong B2B wholesale), while Germany leads international order count (753 orders).

### Chart 2 · Order Demand Heatmap (Pivot Table with Heatmap · Source: `kpi_hourly_heatmap`)
- **Row Dimension:** `day_name` (sort by `iso_dow`) · **Column Dimension:** `order_hour` · **Metric:** `avg_orders_per_hour` (Orders/hr).
- **Title:** `2. Hourly Demand Heatmap (Orders / Hour): Weekday 10:00–15:00 drives peak checkout`
- **Business Explanation:** Schedule promotions and warehouse picking shifts ahead of Tuesday–Thursday 10:00–15:00 peaks.

### Chart 3 · Monthly Revenue & ECB FX Trend (Combo Chart · Source: `kpi_monthly_trends`)
- **Dimension:** `year_month` · **Bar Metric (Left Axis):** `net_revenue_eur` (EUR) · **Line Metric (Right Axis):** `avg_eur_per_gbp` (EUR/GBP).
- **Title:** `3. Seasonal Net Revenue (EUR) & ECB FX Rate: Q4 Oct–Nov surges >2× baseline`
- **Business Explanation:** Front-load inventory in September ahead of Q4 holiday peaks; daily ECB conversion captures the 12.5% GBP/EUR swing across 2009–2011.

### Chart 4 · Return Rate % by Top Markets (Horizontal Bar Chart · Source: `kpi_country_performance`)
- **Filter:** `gross_sales_eur >= 100000` · Sort by `return_rate_pct` DESC.
- **Dimension:** `country` · **Metric:** `return_rate_pct` (%).
- **Title:** `4. Return Rate % by Top Market (SUM/SUM): France (5.72%) & UK (3.8%) exceed Netherlands (0.68%)`
- **Business Explanation:** Prioritize packaging and listing-accuracy reviews in France and the UK to recover high-margin EUR revenue.

### Chart 5 · Top Products & Return Risk (Table · Source: `kpi_product_performance`)
- **Dimensions:** `stock_code`, `description` · **Metrics:** `net_revenue_eur` (EUR), `units_sold`, `return_rate_pct` (%).
- **Title:** `5. Top Merchandise SKUs (Net EUR & Return Rate %)`
- **Business Explanation:** Protect stock availability on top-10 EUR generators while auditing high-return items.

### Chart 6 · Data Quality & Pipeline Reconciliation (Horizontal Bar Chart · Source: `kpi_data_quality`)
- **Dimension:** `stage` · **Breakdown:** `category` · **Metric:** `rows` (Rows).
- **Title:** `6. Data Quality Evidence: 1,067,371 Bronze rows → 95.7% valid, 1.12% quarantined, 100% FX matched`
- **Business Explanation:** All 34,335 duplicate lines and 11,908 invalid/fee rows are reconciled with zero silent loss; 22.6% guest orders are preserved with explicit flags.
