# MarketFlow

MarketFlow is a beginner-friendly Python project for exploring store management,
sales analysis, inventory, and demand forecasting. Phase 1 sets up a small
Streamlit dashboard powered by synthetic stationery-store data.

## Objectives

- Practice Python, modular programming, Git, and data analysis.
- Generate reusable product and sales data for a fictional retail store.
- Build a first dashboard with useful store metrics and charts.
- Add inventory management, sales workflows, analytics, and forecasting in later phases.

## Technology stack

- Python: application and data generation
- Streamlit: dashboard interface
- Pandas and NumPy: tabular data and numerical generation
- Plotly: interactive charts
- Pytest: automated checks
- SQLite: persistent product catalog

## Project structure

```text
MarketFlow/
├── analytics/             # Future analytics features
├── config/settings.py     # Shared paths and settings
├── database/db.py         # SQLite setup and CSV import
├── data/generated/        # Synthetic CSV files
├── forecasting/           # Future forecasting features
├── inventory/inventory_manager.py
├── modules/               # Future application modules
├── pages/inventory_management.py
├── pages/product_management.py
├── products/product_manager.py
├── tests/                 # Pytest checks
├── utils/data_generator.py
├── app.py
├── requirements.txt
└── README.md
```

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
editing products, and active/inactive status. Deletion requires confirmation and
is blocked when the product appears in the existing sales CSV; deactivate it to
keep the sales reference safe. The original CSV files remain unchanged.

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

## Run tests

```powershell
python -m pytest
```

## Current phase and roadmap

**Current phase: Phase 2B — SQLite inventory tracking.**

1. Phase 1: setup, structure, synthetic data, and dashboard
2. Phase 2A: SQLite database and product management (completed)
3. Phase 2B: inventory management (completed)
4. Phase 3: sales, suppliers, and purchasing
5. Phase 4: sales analytics and top-selling products
6. Phase 5: demand forecasting and restocking recommendations
7. Phase 6: testing, documentation, and deployment improvements

SQLite stores the product catalog and current inventory. Sales recording,
supplier management, and the later analytics and forecasting workflows are not
included in Phase 2B.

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
