"""Project-wide settings and filesystem paths."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIRECTORY = PROJECT_ROOT / "data" / "generated"
PRODUCTS_CSV = DATA_DIRECTORY / "products.csv"
SALES_CSV = DATA_DIRECTORY / "sales.csv"
DATABASE_PATH = PROJECT_ROOT / "data" / "marketflow.db"
RANDOM_SEED = 42
PRODUCT_COUNT = 50
CATEGORY_COUNT = 5
SUPPLIER_COUNT = 5
HISTORY_MONTHS = 6
