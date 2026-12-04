"""Tests for source-separated daily demand forecasting."""
import csv

import numpy as np
import pandas as pd
import pytest

from analytics.sales_analytics import HISTORICAL_SYNTHETIC, RECORDED_STORE
from database.db import get_connection, initialize_database
from sales.sales_manager import initialize_sales
from forecasting.demand_forecaster import (
    ForecastDataError, backtest_demand, forecast_demand, load_daily_demand,
    moving_average, simple_exponential_smoothing, weighted_moving_average,
)


@pytest.fixture
def sources(tmp_path):
    db = tmp_path / "market.db"
    products = tmp_path / "products.csv"
    sales_csv = tmp_path / "sales.csv"
    with products.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["product_id", "product_name", "category", "supplier", "unit_price", "initial_stock", "reorder_level"])
        writer.writerows([["P1", "Notebook", "Paper", "S", "2.50", 10, 2], ["P2", "Pen", "Writing", "S", "1.25", 10, 2]])
    with sales_csv.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["sale_id", "sale_date", "product_id", "product_name", "quantity_sold", "unit_price", "total_amount"])
        writer.writerows([[1, "2025-01-01", "P1", "Notebook", 2, 2.50, 5.00],
                          [2, "2025-01-01", "P1", "Notebook", 3, 2.50, 7.50],
                          [3, "2025-01-03", "P1", "Notebook", 1, 99.00, 99.00]])
    initialize_database(db, products)
    initialize_sales(db)
    with get_connection(db) as connection:
        connection.execute("INSERT INTO sales (sale_id, sale_date, total_amount_paise) VALUES (1, '2025-02-01', 999)")
        connection.execute("INSERT INTO sales (sale_id, sale_date, total_amount_paise) VALUES (2, '2025-02-03', 999)")
        connection.execute("INSERT INTO sale_items (sale_id, product_id, quantity, unit_price_paise, subtotal_paise) VALUES (1, 'P1', 3, 100, 300)")
        connection.execute("INSERT INTO sale_items (sale_id, product_id, quantity, unit_price_paise, subtotal_paise) VALUES (2, 'P1', 4, 100, 400)")
    return db, products, sales_csv


def test_sources_are_independent_and_zero_filled(sources):
    db, products, sales_csv = sources
    synthetic = load_daily_demand(HISTORICAL_SYNTHETIC, db, sales_csv, products)
    recorded = load_daily_demand(RECORDED_STORE, db, sales_csv, products)
    assert synthetic[synthetic.product_id == "P1"].demand.tolist() == [5, 0, 1]
    assert recorded[recorded.product_id == "P1"].demand.tolist() == [3, 0, 4]
    assert recorded.sale_date.min() == pd.Timestamp("2025-02-01")
    assert recorded.sale_date.max() == pd.Timestamp("2025-02-03")


def test_empty_synthetic_and_recorded_sources(sources, tmp_path):
    db, products, _ = sources
    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_text("sale_id,sale_date,product_id,product_name,quantity_sold,unit_price,total_amount\n", encoding="utf-8")
    assert load_daily_demand(HISTORICAL_SYNTHETIC, db, empty_csv, products).empty
    empty_db = tmp_path / "empty.db"
    initialize_database(empty_db, products)
    initialize_sales(empty_db)
    assert load_daily_demand(RECORDED_STORE, empty_db, empty_csv, products).empty


def test_forecasting_methods_and_horizon():
    assert moving_average([1, 3, 5], 3, 2).tolist() == [4, 4, 4]
    assert weighted_moving_average([1, 3, 5], 2, 2).tolist() == pytest.approx([13 / 3, 13 / 3])
    assert simple_exponential_smoothing([10, 0], 2, .5).tolist() == [5.0, 5.0]
    history = pd.Series([2, 4], index=pd.date_range("2025-01-01", periods=2))
    future = forecast_demand(history, 7, "Moving Average", 2)
    assert len(future) == 7 and future.index[0] == pd.Timestamp("2025-01-03")
    assert (future >= 0).all()


def test_insufficient_history_invalid_values_and_chronological_backtest():
    with pytest.raises(ValueError, match="at least 4"):
        moving_average([1, 2], 2, 4)
    with pytest.raises(ValueError, match="non-negative"):
        moving_average([1, -1], 2, 1)
    with pytest.raises(ValueError, match="less than 1"):
        simple_exponential_smoothing([1, 2], 2, 1)
    dates = pd.date_range("2025-01-01", periods=12)
    series = pd.Series([1] * 11 + [1000], index=dates)
    metrics = backtest_demand(series, "Moving Average", window=2, test_size=3)
    assert metrics["train_end"] < metrics["test_start"]
    assert metrics["test_end"] == dates[-1]
    assert metrics["evaluations"] == 3 and metrics["mae"] > 0
    short = backtest_demand(pd.Series([1, 2], index=dates[:2]), "Moving Average", window=7)
    assert short["mae"] is None and short["evaluations"] == 0


def test_source_rejects_invalid_quantity(sources):
    db, products, sales_csv = sources
    with sales_csv.open("a", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerow([4, "2025-01-04", "P1", "Notebook", -2, 2.5, -5])
    with pytest.raises(ForecastDataError, match="negative"):
        load_daily_demand(HISTORICAL_SYNTHETIC, db, sales_csv, products)


def test_backtest_metrics_are_units_based():
    dates = pd.date_range("2025-01-01", periods=6)
    result = backtest_demand(pd.Series([2] * 6, index=dates), "Moving Average", window=2, test_size=2)
    assert result["mae"] == 0 and result["rmse"] == 0
