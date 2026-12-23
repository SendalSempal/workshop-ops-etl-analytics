# Workshop Operations ETL & Analytics

An end-to-end, offline-first data engineering and analytics pipeline for a simulated motorcycle repair workshop (100% synthetic data). Built with **Python (`pandas`)**, **SQLite (Star Schema)**, **Streamlit**, and **Plotly**, it demonstrates reproducible ETL with quarantine reconciliation, multi-item order modeling without double-counting, interactive KPI reporting, and a Simple Additive Weighting (SAW) spare-parts restock scoring module with weight-sensitivity testing.

## Why This Project Exists

Operational spreadsheets in small workshops often mix date formats, currency strings, duplicate submissions, invalid SKUs, and non-positive quantities. Dropping dirty rows silently hides real bookkeeping errors and distorts KPIs. This pipeline enforces three core data-engineering practices:

1. **Immutable raw storage:** Raw CSV inputs (`data/raw/`) are never manually edited so the pipeline stays reproducible from scratch (`SEED = 42`).
2. **Quarantine instead of silent deletion:** Fatal records are routed to `etl_quarantine_logs` and `data/processed/quarantine_service_logs.csv` with explicit `reject_reason` tags for administrative follow-up.
3. **Mandatory reconciliation:** Every run asserts `total_raw = clean_loaded + quarantined + duplicates_removed` before marking the load valid in `etl_run_log`.

## Architecture

```text
Synthetic Generator (src/generate_raw_data.py, SEED=42)
  └─► data/raw/
        ├── parts_catalog.csv        (12 SKUs, master reference)
        └── raw_service_logs.csv     (619 rows with injected anomalies)
                │
                ▼
Idempotent ETL Pipeline (src/etl_pipeline.py)
  ├─► Exact deduplication            (18 duplicates removed)
  ├─► Strict validation & quarantine (30 fatal rows -> etl_quarantine_logs + CSV)
  ├─► Format standardization         (dates, IDR strings, casing, payment & status labels)
  └─► SQLite Star Schema             (data/processed/workshop_ops.db)
        ├── dim_parts · dim_mechanics · dim_date
        ├── fact_service_items       (571 clean rows)
        ├── vw_order_summary         (order-level rollup preventing multi-item double-counting)
        └── etl_quarantine_logs · etl_run_log (+ data_quality_report.json)
                │
                ├──► Standalone SQL Queries (sql/analytics_queries.sql)
                ├──► SAW Restock Scoring & Sensitivity (src/restock_scoring.py)
                │      ├── data/processed/restock_priority.csv
                │      └── data/processed/restock_sensitivity_report.json
                └──► Interactive Dashboard (src/app.py — Streamlit + Plotly, 5 tabs)
```

## Project Structure

```text
workshop-ops-etl-analytics/
├── data/
│   └── raw/
│       ├── parts_catalog.csv         # 12-SKU master catalog (synthetic)
│       └── raw_service_logs.csv      # 619 raw rows with injected quality issues
├── sql/
│   └── analytics_queries.sql         # 6 standalone SQLite analytical queries (CTE, JOIN, KPI)
├── src/
│   ├── generate_raw_data.py          # Deterministic raw-data generator with ground-truth counts
│   ├── etl_pipeline.py               # Extract, dedupe, quarantine, transform & Star Schema load
│   ├── restock_scoring.py            # SAW spare-parts priority scoring + sensitivity analysis
│   └── app.py                        # 5-tab Streamlit + Plotly analytics dashboard
├── requirements.txt
├── .gitignore
└── README.md
```

_Generated runtime artifacts (`data/processed/`, `_.db`, `_.sqlite`, `.venv/`) are excluded via `.gitignore` so cloning the repository reproduces them cleanly from code and synthetic raw CSVs._

## Database Schema (SQLite Star Schema)

- **`dim_parts`**: SKU master attributes (`part_name`, `category`, `unit_cost_idr`, `unit_price_idr`, `lead_time_days`, `opening_stock`, `reorder_point`).
- **`dim_mechanics`**: Unique mechanic directory keyed by `mechanic_id`.
- **`dim_date`**: Full daily calendar dimension (`2026-07-01` to `2026-12-20`, 173 days) including `year_month` and `is_weekend`.
- **`fact_service_items`**: Grain = one service line item (`order_id` + `part_sku`), enforcing `CHECK (qty > 0)` and foreign keys to all three dimensions.
- **`vw_order_summary`**: Order-level aggregation view so order counts, `labor_fee_idr`, and `duration_min` are never double-counted on multi-part orders (38% of generated orders contain 2 distinct SKUs).
- **`etl_quarantine_logs` & `etl_run_log`**: Audit trail of rejected records and per-run reconciliation metrics.

## Prerequisites & Quickstart

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 1. (Optional) Regenerate synthetic raw data deterministically (SEED = 42)
.\.venv\Scripts\python.exe src/generate_raw_data.py

# 2. Run idempotent ETL pipeline & generate SQLite Star Schema + DQ report
.\.venv\Scripts\python.exe src/etl_pipeline.py

# 3. Run SAW restock scoring & weight-sensitivity report (CLI export)
.\.venv\Scripts\python.exe src/restock_scoring.py

# 4. Launch the interactive Streamlit dashboard
.\.venv\Scripts\streamlit.exe run src/app.py
```

_(If PowerShell blocks `Activate.ps1`, invoke `.\.venv\Scripts\pip.exe`, `.\.venv\Scripts\python.exe`, and `.\.venv\Scripts\streamlit.exe` directly.)_

## ETL Verification & Data Quality Findings

Reconciliation matched 100% of the generator's injected ground-truth counts:

| Metric                                   | Ground Truth | ETL Result  | Notes                                                                                     |
| :--------------------------------------- | :----------: | :---------: | :---------------------------------------------------------------------------------------- |
| Raw rows (`raw_service_logs.csv`)        |    `619`     |    `619`    | Generated from `450` orders (`2026-07-01`–`2026-12-20`)                                   |
| Exact duplicates removed                 |     `18`     |    `18`     | Admin double-entry records                                                                |
| Quarantined (fatal rows)                 |     `30`     |    `30`     | `invalid_qty_non_positive`: `12` · `orphan_sku_not_in_catalog`: `10` · `missing_sku`: `8` |
| Clean rows loaded (`fact_service_items`) |    `571`     |    `571`    | `571 + 30 + 18 = 619` (**Reconciliation: OK**)                                            |
| Date format standardized                 |     `45`     |    `45`     | Mixed `DD/MM/YYYY` and `D Mon YYYY` → ISO `YYYY-MM-DD`                                    |
| Price format standardized                |     `40`     |    `40`     | `Rp 55.000`, `55,000`, `55000.0` → integer IDR                                            |
| Mechanic & status casing/whitespace      |     `60`     | `60` / `60` | e.g., `"selesai"`, `"DONE"`, `"batal"`, `"PROSES"`                                        |
| Payment label standardized               |     `30`     |    `30`     | e.g., `"CASH "` → `Tunai`, `"tf"` / `"Transfer Bank"` → `Transfer`                        |

**Notable edge case caught by the pipeline:**

- Because `labor_fee` and `duration_min` are stored on the first line item of each order, quarantining that first item leaves **`10` partial orders** in `fact_service_items` with `0` labor fee/duration (and **`16` orders** removed completely because all their items failed validation, leaving **`434`** orders in `vw_order_summary`).
- To avoid pulling mechanic duration estimates artificially downward, duration averages explicitly exclude `duration_min = 0` rows in both `sql/analytics_queries.sql` and `src/app.py`.

## Operational KPI Snapshot (`2026-07-01` to `2026-12-20`)

Revenue, profit, and AOV metrics are computed strictly from **`Completed`** orders via `vw_order_summary`:

| KPI                       |      Value      | Notes                                               |
| :------------------------ | :-------------: | :-------------------------------------------------- |
| Realized Revenue          | `Rp 56.540.000` | Spare parts `Rp 41.610.000` + Labor `Rp 14.930.000` |
| Spare-Parts Gross Profit  | `Rp 14.387.000` | `34.6%` gross margin on parts                       |
| Total Orders              |      `434`      | `378` Completed (`87.1%` realization)               |
| Average Order Value (AOV) |  `Rp 149.577`   | Realized revenue ÷ `378` Completed orders           |
| Cancellation Rate         |     `7.4%`      | Share of total orders with `status = 'Cancelled'`   |
| Avg Service Duration      |   `46.2 min`    | `Completed` orders excluding `duration_min = 0`     |

_Note: December (`2026-12`) covers **1–20 Dec 2026** (20 days), so lower December totals on monthly charts reflect a partial month rather than a performance drop._

## Restock Priority Scoring (SAW) & Sensitivity Analysis

`src/restock_scoring.py` ranks all 12 SKUs (0–100 scale) using **Simple Additive Weighting (SAW)** across four normalized criteria computed over the **173-day** observation window:

- **Demand velocity** (`35%`, benefit): average units sold per day.
- **Gross profit impact** (`30%`, benefit): total realized gross profit (captures revenue-weighted importance better than raw margin %).
- **Supplier lead time** (`20%`, benefit): longer `lead_time_days` raises stockout exposure.
- **Buffer urgency** (`15%`, cost): `buffer_days = reorder_point / daily_demand` (tighter coverage yields a higher score).

### Top 6 Priority SKUs (Baseline Weights)

| Rank | SKU       | Part Name                |  Tier  | SAW Score | Est. Demand | Buffer Coverage | Suggested Order (`30d + LT`) |
| :--: | :-------- | :----------------------- | :----: | :-------: | :---------: | :-------------: | :--------------------------: |
|  1   | `OLI-001` | Oli Mesin 0.8L MPX       |  High  |  `77.88`  | `16.8 / mo` |   `44.6 days`   |          `18` units          |
|  2   | `CVT-001` | V-Belt Matic             |  High  |  `76.37`  | `7.3 / mo`  |   `33.0 days`   |          `9` units           |
|  3   | `OLI-002` | Oli Mesin 1.0L Synthetic |  High  |  `75.42`  | `12.3 / mo` |   `43.9 days`   |          `14` units          |
|  4   | `SPK-001` | Busi Standar             |  High  |  `73.41`  | `17.3 / mo` |   `34.6 days`   |          `19` units          |
|  5   | `FLT-001` | Filter Udara             | Medium |  `60.04`  | `8.5 / mo`  |   `35.3 days`   |          `10` units          |
|  6   | `BRK-001` | Kampas Rem Depan         | Medium |  `58.04`  | `9.7 / mo`  |   `46.3 days`   |          `11` units          |

### Weight-Sensitivity Results

| Scenario / Test                                  | Spearman `ρ` vs. Baseline | Key Finding                                            |
| :----------------------------------------------- | :-----------------------: | :----------------------------------------------------- |
| Turnover Focus (`55 / 20 / 10 / 15`)             |          `0.916`          | Strongly consistent ordering                           |
| Margin / Profit Focus (`20 / 55 / 10 / 15`)      |          `0.881`          | Minor swaps between high-turnover vs. high-profit SKUs |
| Conservative Anti-Stockout (`20 / 15 / 40 / 25`) |          `0.720`          | Long lead-time & tight-buffer parts climb sharply      |
| One-At-a-Time (`±10 pp` per criterion)           |      `min ρ = 0.951`      | Average Top-3 overlap: **`2.62 / 3`**                  |

**SKUs consistently ranked Top 4 across all 4 scenarios:** `CVT-001` (tightest buffer coverage among the Top 6 at `33.0` days) and `OLI-002` (balanced velocity and profit impact).

## Dashboard Tabs (`src/app.py`)

1. **Overview & Trends:** KPI strip, monthly stacked revenue (parts vs. labor), monthly order volume, status breakdown, and payment-method mix.
2. **Mechanics & Service Types:** Completed revenue, order counts, cancellation rate, and duration metrics per mechanic and service category.
3. **Parts & Margin:** Gross profit ranking, volume-vs-margin bubble chart, and SKU detail table.
4. **Restock Priority (DSS):** Interactive criterion-weight sliders (auto-normalized to 100%), tier bar chart, downloadable `restock_priority.csv`, and live 4-scenario sensitivity table.
5. **Data Quality & Quarantine:** ETL reconciliation KPIs, partial-order warning list, rejection/standardization charts, and downloadable `quarantine_service_logs.csv`.

Sidebar filters (Month, Mechanic, Service Type) use parameterized SQLite queries (`?`) and automatically invalidate cache whenever `workshop_ops.db` changes.

## Known Limitations & Possible Next Steps

- **No inbound PO / restock ledger:** `opening_stock` does not reflect replenishment deliveries, so SAW outputs prioritize _monitoring & replenishment focus_ rather than estimating physical stock on hand. Adding a `fact_stock_receipts` table would enable real-time reorder alerts.
- **Order-level vs. item-level labor allocation:** Separating `fact_orders` (header: `labor_fee`, `duration_min`, `payment_method`, `status`) from `fact_order_items` (line items: `part_sku`, `qty`, `unit_price`) in a future schema revision would prevent item-level quarantining from hiding order-level labor fees.
- **Automated unit tests (`pytest`):** Adding tests for `parse_idr_amount()`, `parse_date_iso()`, reconciliation checks, and `compute_saw_scores()` normalization.
- **Optional R/Shiny frontend or visual screenshots:** The SQLite Star Schema can be read directly by BI tools (Power BI, Metabase, or R/Shiny) without changing the ETL pipeline.

## Data Privacy

All records, names, prices, and transactions are **100% synthetically generated** for portfolio demonstration. No real workshop, customer, or financial records are included.
