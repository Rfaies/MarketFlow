"""Tests for read-only restocking calculations using demand units."""
import csv
from numbers import Integral

import pandas as pd
import pytest

from database.db import initialize_database
from inventory.inventory_manager import (
    get_inventory, get_transaction_history, initialize_inventory, stock_out,
)
from restocking.restocking_manager import calculate_restock_recommendations
from sales.sales_manager import initialize_sales


@pytest.fixture
def restocking_db(tmp_path):
    database_path = tmp_path / "restocking.db"
    products_csv = tmp_path / "products.csv"
    with products_csv.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow([
            "product_id", "product_name", "category", "supplier", "unit_price",
            "initial_stock", "reorder_level",
        ])
        writer.writerows([
            ["P001", "Notebook", "Paper", "Northstar", "3.50", 10, 2],
            ["P002", "Pencil", "Writing", "Brightline", "0.75", 0, 3],
        ])
    initialize_database(database_path, products_csv)
    initialize_inventory(database_path)
    initialize_sales(database_path)
    return database_path


def _inventory_rows():
    return pd.DataFrame([
        {"product_id": "P001", "product_name": "Notebook", "category": "Paper",
         "supplier": "Northstar", "current_stock": 6, "reorder_level": 2},
        {"product_id": "P002", "product_name": "Pencil", "category": "Writing",
         "supplier": "Brightline", "current_stock": 0, "reorder_level": 3},
        {"product_id": "P003", "product_name": "Folder", "category": "Paper",
         "supplier": "Northstar", "current_stock": 20, "reorder_level": 4},
    ])


def test_formula_uses_forecast_plus_reorder_buffer_and_integer_units():
    recommendations = calculate_restock_recommendations(
        _inventory_rows(), {"P001": 5.2, "P002": 0, "P003": 1.1}
    ).set_index("product_id")

    # Reorder level is a buffer added to forecast demand; forecasted units are
    # rounded up before setting a whole-unit target stock.
    assert recommendations.loc["P001", "target_stock"] == 8
    assert recommendations.loc["P001", "suggested_quantity"] == 2
    assert recommendations.loc["P002", "target_stock"] == 3
    assert recommendations.loc["P002", "suggested_quantity"] == 3
    assert recommendations.loc["P002", "status"] == "Out of stock"
    assert recommendations.loc["P003", "target_stock"] == 6
    assert recommendations.loc["P003", "suggested_quantity"] == 0
    assert all(isinstance(value, Integral) for value in recommendations["suggested_quantity"])
    assert (recommendations["suggested_quantity"] >= 0).all()
    assert recommendations.loc["P001", "forecast_status"] == "Available"


@pytest.mark.parametrize("missing_forecast", [None, float("nan"), "missing"])
def test_unavailable_forecast_uses_reorder_level_without_inventing_demand(missing_forecast):
    forecasts = {"P001": missing_forecast} if missing_forecast is None else {}
    result = calculate_restock_recommendations(_inventory_rows().iloc[:1], forecasts).iloc[0]

    assert pd.isna(result["forecast_demand"])
    assert result["forecast_status"] == "Unavailable"
    assert result["target_stock"] == 2
    assert result["suggested_quantity"] == 0


def test_calculation_reads_live_inventory_and_does_not_mutate_it(restocking_db):
    stock_out("P001", 4, "Test sale", restocking_db)
    current = get_inventory(restocking_db, active_only=True)
    assert current.set_index("product_id").loc["P001", "current_stock"] == 6
    transactions_before = get_transaction_history(restocking_db)

    result = calculate_restock_recommendations(current, {"P001": 5})

    row = result.set_index("product_id").loc["P001"]
    assert row["target_stock"] == 7
    assert row["suggested_quantity"] == 1
    assert get_inventory(restocking_db, active_only=True).set_index("product_id").loc["P001", "current_stock"] == 6
    assert len(get_transaction_history(restocking_db)) == len(transactions_before)


@pytest.mark.parametrize("field,value", [
    ("current_stock", -1), ("current_stock", 1.5), ("current_stock", True),
    ("reorder_level", -1), ("reorder_level", 1.5),
])
def test_invalid_stock_quantities_are_rejected(field, value):
    inventory = _inventory_rows().iloc[:1].copy()
    inventory[field] = inventory[field].astype(object)
    inventory.at[inventory.index[0], field] = value
    with pytest.raises(ValueError, match="whole number"):
        calculate_restock_recommendations(inventory, {"P001": 3})


@pytest.mark.parametrize("forecast", [-1, float("inf"), "not a number"])
def test_invalid_forecast_values_are_rejected(forecast):
    with pytest.raises(ValueError):
        calculate_restock_recommendations(_inventory_rows().iloc[:1], {"P001": forecast})
