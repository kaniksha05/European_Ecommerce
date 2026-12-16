# Power BI Build Guide — European E-Commerce Revenue, Returns & FX Analytics

This guide lets you build the complete 6-panel Power BI dashboard in **Power BI Service (`app.powerbi.com` on Mac)** or **Power BI Desktop (Windows)** using our verified Gold layer.

---

## 1. Load Gold Data into Power BI

- **Power BI Service (Mac browser):**
  1. Go to `https://app.powerbi.com` → **My workspace** → **Upload** (or **New → Semantic model → Excel**).
  2. Upload `retail_project/powerbi/retail_gold_for_powerbi.xlsx`.
  3. Select all sheets (`dim_date`, `dim_fx_daily`, `dim_country`, `dim_product`, `fact_sales_daily`, `kpi_monthly_trends`, `kpi_country_performance`, `kpi_hourly_heatmap`, `kpi_product_performance`, `kpi_data_quality`).
- **Power BI Desktop (Windows):**
  1. **Home → Get Data → Text/CSV** (or **Folder**) and load `retail_project/powerbi/gold_exports/*.csv`.

---

## 2. Star Schema Relationships (Model View)

Create these `1:*` (one-to-many, single-direction) relationships:

| From (Dimension — 1) | To (Fact — *) | Join Column |
|---|---|---|
| `dim_date[order_date]` | `fact_sales_daily[order_date]` | `order_date` |
| `dim_country[country]` | `fact_sales_daily[country]` | `country` |
| `dim_fx_daily[fx_date]` | `fact_sales_daily[order_date]` | `fx_date` → `order_date` |
| `dim_product[stock_code]` | `kpi_product_performance[stock_code]` | `stock_code` |

Mark `dim_date` as your **Date Table** (`dim_date[order_date]`).

---

## 3. Copy-Paste DAX Measures (Semantic Layer — `SUM / SUM`, Never Average of Ratios)

Create a `_Measures` table (or place on `fact_sales_daily`):

```dax
Gross Sales (EUR) = SUM(fact_sales_daily[gross_sales_eur])

Returns (EUR) = SUM(fact_sales_daily[returns_eur])

Net Revenue (EUR) = SUM(fact_sales_daily[net_revenue_eur])

Total Orders = SUM(fact_sales_daily[orders])

Return Rate % =
DIVIDE(
    SUM(fact_sales_daily[returns_eur]),
    SUM(fact_sales_daily[gross_sales_eur]),
    0
)

Average Order Value (EUR) =
DIVIDE(
    SUM(fact_sales_daily[gross_sales_eur]),
    SUM(fact_sales_daily[orders]),
    0
)

Guest Revenue Share % =
DIVIDE(
    SUM(fact_sales_daily[guest_sales_eur]),
    SUM(fact_sales_daily[gross_sales_eur]),
    0
)

Avg EUR per GBP = AVERAGE(dim_fx_daily[eur_per_gbp])
```

**Expected Verification Totals (no slicers applied):**
- `Gross Sales (EUR)` = **€22,729,784**
- `Returns (EUR)` = **€835,388**
- `Net Revenue (EUR)` = **€21,894,395**
- `Return Rate %` = **3.68%**
- `Total Orders` = **39,516**

---

## 4. Exact 6-Visual Dashboard Layout (With Titles, Units & Business Explanations)

### Top KPI Row (4 Card Visuals + Market Segment Slicer)
- **Card 1:** `Net Revenue (EUR)` — **€21.89M** *(Owner: Commercial Director)*
- **Card 2:** `Total Orders` — **39,516** *(Owner: E-Commerce Ops Lead)*
- **Card 3:** `Return Rate %` — **3.68%** *(Owner: Quality & Returns Lead)*
- **Card 4:** `Average Order Value (EUR)` — **€575** *(Owner: Category Manager)*
- **Slicer:** `dim_country[market_segment]` (`UK (Home)` vs `International`) + `dim_date[year]` (`2009`, `2010`, `2011`).

### Visual 1 · Country Market Comparison (Clustered Bar Chart)
- **Data:** `kpi_country_performance` (filter `market_segment = "International"`, Top N = 8 by `net_revenue_eur`)
- **Axis:** `country` · **Values:** `net_revenue_eur` (EUR) · **Tooltips:** `return_rate_pct`, `aov_eur`, `orders`
- **Title:** *"1. International Markets: Ireland (€696K) & Netherlands (€633K, 0.68% returns) lead EU net revenue"*
- **Subtitle / Text Box:** *"Netherlands delivers €2,950 AOV with <1% returns (high-value B2B), while France (5.72% returns) is the #1 return-reduction target."*

### Visual 2 · Day-of-Week × Hour-of-Day Order Heatmap (Matrix with Conditional Formatting)
- **Data:** `kpi_hourly_heatmap`
- **Rows:** `day_name` (sort by `iso_dow`) · **Columns:** `order_hour` · **Values:** `avg_orders_per_hour` (Orders/hr)
- **Formatting:** Background color scale (light cream → deep teal `#0f6e6e`)
- **Title:** *"2. Order Demand Heatmap (Orders / Hour): Weekday 10:00–15:00 drives peak B2B & retail checkout"*
- **Subtitle / Text Box:** *"Schedule email campaigns and warehouse staffing ahead of Tuesday–Thursday 10:00–15:00 peak windows."*

### Visual 3 · Monthly Revenue & ECB FX Trend (Line & Clustered Column Chart)
- **Data:** `kpi_monthly_trends`
- **X-Axis:** `year_month` · **Column Y-Axis:** `net_revenue_eur` (EUR) · **Line Y-Axis:** `avg_eur_per_gbp` (EUR/GBP)
- **Title:** *"3. Seasonal Revenue (EUR) & ECB FX Rate: Q4 Oct–Nov surges >2× baseline while GBP/EUR swings 12.5%"*
- **Subtitle / Text Box:** *"Front-load inventory and EU promotions in September ahead of the Oct–Nov holiday peak; monitor GBP/EUR FX exposure."*

### Visual 4 · Return Rate % by Top Markets (Horizontal Bar Chart)
- **Data:** `kpi_country_performance` (Top 10 countries by `gross_sales_eur`)
- **Axis:** `country` · **Values:** `return_rate_pct` (%)
- **Title:** *"4. Return Rate % by Market (SUM/SUM): France (5.72%) & UK (3.8%) exceed Netherlands (0.68%)"*
- **Subtitle / Text Box:** *"Investigate packaging and product-description accuracy in France and UK to recover high-margin EUR revenue."*

### Visual 5 · Top Products & High-Return SKUs (Table or Bar Chart with Top-10 Filter)
- **Data:** `kpi_product_performance`
- **Columns:** `description`, `net_revenue_eur` (EUR), `units_sold`, `return_rate_pct` (%)
- **Title:** *"5. Top Merchandise SKUs (EUR): Best-sellers & High-Return Risk Items"*
- **Subtitle / Text Box:** *"Protect stock availability on top-10 EUR generators while auditing SKUs with >10% return rates."*

### Visual 6 · Data Quality & Pipeline Reconciliation (Horizontal Bar Chart)
- **Data:** `kpi_data_quality`
- **Axis:** `stage` · **Values:** `rows` (Rows) · **Legend:** `category` (`Valid`, `Cleaned`, `Quarantined`)
- **Title:** *"6. Data Quality Evidence: 1,067,371 Bronze rows → 95.7% valid sales/returns, 1.12% quarantined, 100% FX matched"*
- **Subtitle / Text Box:** *"All 34,335 duplicate lines and 11,908 non-product/zero-price rows are accounted for with zero silent loss; 22.6% guest orders preserved."*
