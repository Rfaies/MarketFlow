# MarketFlow

MarketFlow is a Python store management application built with Streamlit and
SQLite. It manages products, suppliers, stock movements, and recorded sales,
then analyzes sales, forecasts product demand, and presents read-only restocking
recommendations. Synthetic stationery-store data is available for demonstration.

## Objectives

- Maintain a product catalog and supplier relationships.
- Track current inventory and a history of stock movements.
- Record sales with saved prices and automatic stock deduction.
- Analyze sales performance and forecast demand by product.
- Review suggested reorder quantities without changing stock automatically.

## Technology stack

- Python: application and data generation
- Streamlit: dashboard interface
- SQLite: persistent catalog, supplier, inventory, and sales records
- Pandas and NumPy: tabular data and numerical calculations
- Plotly: interactive charts
- Pytest: automated checks

## Project structure

```text
MarketFlow/
|-- analytics/sales_analytics.py       # Shared sales analytics calculations
|-- config/settings.py                 # Central project paths and settings
|-- database/db.py                     # SQLite connections, schema, and import
|-- data/generated/                    # Historical synthetic product and sales CSVs
|-- forecasting/demand_forecaster.py   # Demand history, forecasts, and backtests
|-- inventory/inventory_manager.py     # Current stock and movement history
|-- pages/                             # Streamlit pages (dashboard is in app.py)
|-- products/product_manager.py        # Catalog operations
|-- restocking/restocking_manager.py   # Read-only reorder calculations
|-- sales/sales_manager.py             # Transactional sales operations
|-- suppliers/supplier_manager.py      # Supplier and product relationships
|-- tests/                             # Pytest coverage for application modules
|-- utils/data_generator.py            # Reproducible synthetic data generation
|-- app.py                             # Application startup and navigation
|-- requirements.txt                   # Application and test dependencies
`-- README.md
```

The eight navigation pages are Dashboard, Product Management, Inventory
Management, Sales Management, Supplier Management, Analytics, Demand
Forecasting, and Restocking Recommendations.

## Setup (Windows PowerShell)

From the project folder:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

If PowerShell blocks activation, run commands using `.\.venv\Scripts\python.exe` instead.

## Generate synthetic data

```powershell
python -m utils.data_generator
```

The command creates `data/generated/products.csv` and `data/generated/sales.csv`.
It refuses to overwrite existing data. The dashboard also generates the files on
first launch if neither file exists. See [data/README.md](data/README.md).

## Run the dashboard

```powershell
streamlit run app.py
```

The Dashboard section uses the synthetic CSV records. Product Management stores
catalog changes in `data/marketflow.db`; the database is created on first app
startup and imports `products.csv` once. A small metadata marker prevents a later
restart from importing those original rows again or undoing catalog edits.

Product Management supports catalog search and category filtering, adding and
editing products, and active/inactive status. Deletion requires confirmation
and is blocked when a product appears in the synthetic sales CSV. SQLite also
protects products referenced by recorded sales or inventory history. Deactivate
products to preserve those history links. The original CSV files remain unchanged.

## Inventory Management (Phase 2B)

The SQLite database has an `inventory` table for each product's current stock and
an `inventory_transactions` table for each completed stock movement. On app
startup, products that do not yet have an inventory row receive their
`initial_stock` value. `INSERT OR IGNORE` and a product-insert trigger preserve
existing stock and initialize newly added products without resetting quantities.

In Inventory Management, **Stock In** adds a positive whole-number quantity and
stores an optional delivery reason. **Stock Out** requires a reason and cannot
remove more units than are available. Each operation changes the current stock
and adds its history row in one SQLite transaction, so a database error rolls
both changes back. Inactive products are not available for regular stock
movements, but their stock and movement history remain visible.

The overview and history are calculated from SQLite. Low stock means current
stock is greater than zero and less than or equal to the product's reorder level;
out of stock means current stock is zero; healthy stock means current stock is
above the reorder level. Low and out-of-stock lists include active products only.
History can be filtered by product, movement type, and date range.

## Sales Management (Phase 3A)

Sales Management lets the manager add multiple active products to a temporary
cart, adjust quantities, review the total, and confirm the sale. The cart keeps
only product IDs and quantities in Streamlit session state; it does not change
the database. When confirmed, the sales module reloads current product prices,
active status, and inventory from SQLite and checks stock again.

The `sales` table stores each sale total as integer paise. The `sale_items` table
stores one row per product with its quantity, sale-time unit price in paise, and
subtotal in paise. This avoids relying on floating-point arithmetic for money
and preserves historical prices if a product's current price changes later.

Saving a sale is one SQLite transaction: it creates the sale and its item rows,
reduces inventory, and adds matching `STOCK_OUT` inventory transactions. If any
step fails, SQLite rolls back all of them. Sales History supports search by sale
or product and date filtering, and displays saved sale details.

The original synthetic `sales.csv` continues to power the Phase 1 dashboard and
is not imported or modified by Sales Management. Sales History lists the actual
sales recorded through this page, so it starts empty in a new database.

## Sales Analytics (Phase 4A)

Choose **Analytics** in the sidebar and select **Historical Synthetic Data** or
**Recorded Store Sales**. The page reads the existing `sales.csv` for the first
option and the SQLite `sales` / `sale_items` tables for the second. It never
combines them or creates new CSV data. Synthetic `total_amount` values are
stored as rupees and converted from their saved decimal text to integer paise;
recorded totals and line subtotals are already saved in paise. The historical
file's saved total is used as-is rather than recalculating it from a product's
unit price.

The inclusive date filter applies to the selected source. The overview shows
revenue, sale count, units sold, and average sale, compared with the immediately
previous period of the same number of calendar days. Revenue trends can group
sales by day, week, or calendar month. Weeks start on Monday. Empty calendar
periods are omitted from the chart rather than assigned made-up revenue.

Product performance includes separate best-selling and least-selling rankings
by units sold; products without sales in the selected range do not appear in the
least-selling ranking. Revenue and category views use saved sale amounts. For
recorded sales, names and categories come from the current catalog because the
sales tables do not snapshot those labels. Historical categories are mapped
from the existing products CSV. An empty source or date range gets an explicit
empty-state message.

Analytics uses shared calculations after normalizing either source into sale
headers and item rows. SQLite queries link sale headers, line items, and current
product categories using `JOIN`s and parameterized date filters. Grouping sale
headers separately from line items prevents a multi-product sale total from
being counted more than once. Analytics only reads data; it does not change
inventory or sales.

## Supplier Management (Phase 3B)

Supplier records live in a `suppliers` table with a text ID, unique
case-insensitive name, contact fields, active status, and created/updated
timestamps. `products.supplier_id` is a foreign key to that table. On startup,
`initialize_suppliers()` adds that column to an older product table when needed,
creates one supplier record for each distinct non-empty supplier name already
stored on products, and links those products. A metadata marker makes the
migration run only once; later launches do not replace edits or supplier links.
The table is extended in place so inventory, sales, and product IDs remain
intact. Original CSV files are not changed.

Supplier Management supports searching, contact edits, activation controls, and
a detail view with linked products, prices, current stock, and reorder levels.
Product Management selects from active supplier records. Deactivating a
supplier preserves its existing product links, but prevents new assignments.
Under the existing product catalog rule, each product must keep a non-empty
supplier name; the product form therefore requires an active supplier for new
products.

SQLite foreign keys connect a product to its supplier. The migration marker is
a small saved flag in `app_metadata`, so Python can tell that legacy names have
already been imported. Supplier and product SQL uses parameters (`?`) for
values, which keeps entered text separate from SQL commands.

To run the application, use `streamlit run app.py`. To run all checks, use
`python -m pytest` from the project folder.

## Run tests

```powershell
python -m pytest
```

## Current phase and roadmap

**Current phase: Phase 6B ? Code Cleanup and Documentation (completed).**

1. Phase 1: setup, structure, synthetic data, and dashboard
2. Phase 2A: SQLite database and product management (completed)
3. Phase 2B: inventory management (completed)
4. Phase 3A: Sales Management (completed)
5. Phase 3B: supplier management (completed; purchasing remains future work)
6. Phase 4A: sales analytics (completed)
7. Phase 5A: demand forecasting (completed)
8. Phase 5B: restocking recommendations (read-only suggestions)
9. Phase 6A: full application testing and bug fixing (completed)
10. Phase 6B: code cleanup and documentation (completed)

SQLite stores the product catalog, current inventory, inventory movements,
sales, supplier records, and product-supplier links.

The Demand Forecasting page keeps Historical Synthetic Data
(`data/generated/sales.csv`) separate from Recorded Store Sales in SQLite. It
aggregates quantity into daily product demand and fills gaps between the first
and last sale dates with zeroes. Moving Average and Weighted Moving Average use
a configurable lookback window; the weighted method uses linearly increasing
weights normalized to sum to one. Simple Exponential Smoothing exposes alpha,
and each method carries its final level across the selected 7, 14, or 30 day
horizon. A rolling chronological backtest reports MAE and RMSE in units per day
when enough earlier history is available. Forecasts are informational and do
not change inventory.

Restocking Recommendations combines the active catalog and current inventory
with the selected Phase 5A demand source and forecasting method. For the
selected horizon, target stock is saved reorder level plus forecast demand;
the suggested quantity is the non-negative gap between target stock and
current stock. This treats the saved reorder level as a buffer in addition to
forecast demand. If a product has no usable history, its saved reorder level is
used alone as the target and forecast status is shown as unavailable. Forecasts
and stock are unit counts; no currency values enter this calculation. The page
never updates inventory, creates purchase orders, or records stock-in transactions.

## Learning notes: SQLite and product records

SQLite is a small database stored in one local file, so product edits persist
between app runs without setting up a separate database server. The database
module handles connections, schema creation, and the one-time CSV import. The
product manager contains validation and parameterized SQL queries, while the
Streamlit page handles forms and messages. `created_at` and `updated_at` are
database timestamps; product IDs are generated independently from product names.

Inventory movements show a useful database pattern: update the stock row and
insert the matching history row inside one transaction. SQLite commits both at
once or rolls both back if an error occurs. Foreign keys connect inventory rows
and transactions to products, and the connection enables foreign-key checks.

Sales extend the same idea across several tables. A sale header groups its line
items, while a single transaction keeps those records in sync with inventory.
Integer paise values make money totals exact: 100 paise equal one rupee.
