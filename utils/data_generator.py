"""Create realistic, reproducible synthetic retail data."""

from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from config.settings import (
    CATEGORY_COUNT,
    DATA_DIRECTORY,
    HISTORY_MONTHS,
    PRODUCT_COUNT,
    PRODUCTS_CSV,
    RANDOM_SEED,
    SALES_CSV,
    SUPPLIER_COUNT,
)

CATEGORIES = ["Notebooks", "Writing", "Art Supplies", "Bags", "Accessories"]
SUPPLIERS = ["Northstar Paper Co.", "Brightline Stationery", "Pioneer School Goods",
             "Cedar Supply House", "Bluebird Retail Partners"]
PRODUCT_NAMES = [
    "Notebook", "Ballpoint Pens", "Pencils", "Water Bottle", "School Bag",
    "Markers", "Eraser Set", "Document Files", "Calculator", "Highlighters",
    "Sketch Pad", "Geometry Set", "Sticky Notes", "Pencil Case", "Ruler",
    "Crayons", "Glue Stick", "Index Cards", "Binder", "Correction Tape",
    "Color Pencils", "Drawing Paper", "Scissors", "Folder", "Desk Organizer",
]


def generate_data(seed: int = RANDOM_SEED, as_of: date | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return product and six-month sales DataFrames using a repeatable seed.

    ``as_of`` is optional to make historical datasets repeatable across dates too.
    """
    if PRODUCT_COUNT <= 0 or CATEGORY_COUNT != len(CATEGORIES) or SUPPLIER_COUNT != len(SUPPLIERS):
        raise ValueError("Configured product, category, or supplier counts are inconsistent.")

    rng = np.random.default_rng(seed)
    py_rng = random.Random(seed)
    products: list[dict[str, object]] = []
    for index in range(PRODUCT_COUNT):
        category = CATEGORIES[index % CATEGORY_COUNT]
        base_name = PRODUCT_NAMES[index % len(PRODUCT_NAMES)]
        suffix = f" {index // len(PRODUCT_NAMES) + 1}" if index >= len(PRODUCT_NAMES) else ""
        products.append({
            "product_id": f"P{index + 1:03d}",
            "product_name": f"{base_name}{suffix}",
            "category": category,
            "supplier": SUPPLIERS[index % SUPPLIER_COUNT],
            "unit_price": round(float(rng.uniform(0.75, 49.99)), 2),
            "initial_stock": int(rng.integers(20, 181)),
            "reorder_level": int(rng.integers(8, 31)),
        })
    products_df = pd.DataFrame(products)

    # Give some products a larger demand rate, then vary sales by day and weekday.
    popular_ids = set(py_rng.sample(list(products_df["product_id"]), 8))
    today = as_of or date.today()
    start = today - timedelta(days=HISTORY_MONTHS * 30)
    days = (today - start).days + 1
    sales: list[dict[str, object]] = []
    sale_number = 1
    available = {row.product_id: row.initial_stock for row in products_df.itertuples()}
    lookup = products_df.set_index("product_id")
    for day_offset in range(days):
        sale_date = start + timedelta(days=day_offset)
        weekday_factor = 1.2 if sale_date.weekday() in (4, 5) else 0.85 if sale_date.weekday() == 6 else 1.0
        for product in products_df.itertuples():
            demand_rate = 2.8 if product.product_id in popular_ids else 1.15
            demand = int(rng.poisson(demand_rate * weekday_factor))
            quantity = min(demand, available[product.product_id])
            if quantity <= 0:
                continue
            available[product.product_id] -= quantity
            price = float(lookup.loc[product.product_id, "unit_price"])
            sales.append({
                "sale_id": f"S{sale_number:06d}",
                "sale_date": sale_date.isoformat(),
                "product_id": product.product_id,
                "product_name": product.product_name,
                "quantity_sold": quantity,
                "unit_price": price,
                "total_amount": round(quantity * price, 2),
            })
            sale_number += 1
    sales_df = pd.DataFrame(sales, columns=[
        "sale_id", "sale_date", "product_id", "product_name", "quantity_sold",
        "unit_price", "total_amount",
    ])
    return products_df, sales_df


def save_data(
    products: pd.DataFrame,
    sales: pd.DataFrame,
    directory: Path = DATA_DIRECTORY,
    overwrite: bool = False,
) -> tuple[Path, Path]:
    """Save both CSVs; refuse to overwrite either existing file by default."""
    products_path = directory / PRODUCTS_CSV.name
    sales_path = directory / SALES_CSV.name
    existing = [path for path in (products_path, sales_path) if path.exists()]
    if existing and not overwrite:
        names = ", ".join(str(path) for path in existing)
        raise FileExistsError(f"Refusing to overwrite existing generated data: {names}")
    directory.mkdir(parents=True, exist_ok=True)
    products.to_csv(products_path, index=False)
    sales.to_csv(sales_path, index=False)
    return products_path, sales_path


def load_or_generate_data() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load saved demo data, generating it only when neither CSV exists."""
    products_exists, sales_exists = PRODUCTS_CSV.exists(), SALES_CSV.exists()
    if products_exists and sales_exists:
        return pd.read_csv(PRODUCTS_CSV), pd.read_csv(SALES_CSV)
    if products_exists or sales_exists:
        raise FileNotFoundError(
            "Generated data is incomplete. Keep both products.csv and sales.csv, "
            "or move the existing file aside before generating a new pair."
        )
    products, sales = generate_data()
    save_data(products, sales)
    return products, sales


if __name__ == "__main__":
    generated_products, generated_sales = generate_data()
    saved_paths = save_data(generated_products, generated_sales)
    print(f"Saved {len(generated_products)} products to {saved_paths[0]}")
    print(f"Saved {len(generated_sales)} sales to {saved_paths[1]}")
