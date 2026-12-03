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
- SQLite: planned for a later phase

## Project structure

```text
MarketFlow/
├── analytics/             # Future analytics features
├── config/settings.py     # Shared paths and settings
├── data/generated/        # Synthetic CSV files
├── forecasting/           # Future forecasting features
├── modules/               # Future application modules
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

The Dashboard section is functional. Products, Inventory, Sales, Analytics, and
Demand Forecasting are clearly marked placeholders for future phases. Dashboard
figures and metrics are calculated from the synthetic CSV records.

## Run tests

```powershell
python -m pytest
```

## Current phase and roadmap

**Current phase: Phase 1 — environment, synthetic data, and initial dashboard.**

1. Phase 1: setup, structure, synthetic data, and dashboard
2. Phase 2: product and inventory management
3. Phase 3: sales, suppliers, and purchasing
4. Phase 4: sales analytics and top-selling products
5. Phase 5: demand forecasting and restocking recommendations
6. Phase 6: testing, documentation, and deployment improvements

SQLite-backed records and the later workflows are not part of Phase 1.
