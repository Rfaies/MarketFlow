"""Checks for the Phase 1 synthetic data generator."""

from datetime import date

import pandas as pd

from utils.data_generator import generate_data


def test_expected_products_categories_and_suppliers() -> None:
    products, _ = generate_data(seed=7, as_of=date(2026, 12, 3))
    assert len(products) == 50
    assert products["category"].nunique() == 5
    assert products["supplier"].nunique() == 5


def test_required_columns_and_valid_values() -> None:
    products, sales = generate_data(seed=7, as_of=date(2026, 12, 3))
    assert set(["product_id", "product_name", "category", "supplier", "unit_price",
                "initial_stock", "reorder_level"]).issubset(products.columns)
    assert set(["sale_id", "sale_date", "product_id", "product_name", "quantity_sold",
                "unit_price", "total_amount"]).issubset(sales.columns)
    assert (products["unit_price"] > 0).all()
    assert (products["initial_stock"] >= 0).all()
    assert (sales["quantity_sold"] >= 0).all()


def test_sales_totals_and_product_references() -> None:
    products, sales = generate_data(seed=7, as_of=date(2026, 12, 3))
    expected = (sales["quantity_sold"] * sales["unit_price"]).round(2)
    assert (sales["total_amount"] == expected).all()
    assert set(sales["product_id"]).issubset(set(products["product_id"]))
    names = products.set_index("product_id")["product_name"]
    assert (sales["product_name"] == sales["product_id"].map(names)).all()


def test_same_seed_and_date_are_reproducible() -> None:
    first_products, first_sales = generate_data(seed=11, as_of=date(2026, 12, 3))
    next_products, next_sales = generate_data(seed=11, as_of=date(2026, 12, 3))
    pd.testing.assert_frame_equal(first_products, next_products)
    pd.testing.assert_frame_equal(first_sales, next_sales)
