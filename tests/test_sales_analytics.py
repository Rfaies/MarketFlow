"""Read-only sales analytics and period comparison tests."""
import csv
from datetime import date

import pytest

from database.db import get_connection, initialize_database
from inventory.inventory_manager import initialize_inventory
from sales.sales_manager import create_sale, initialize_sales
from analytics.sales_analytics import (
    HISTORICAL_SYNTHETIC,
    RECORDED_STORE,
    get_sales_analytics,
    get_sales_date_bounds,
)


@pytest.fixture
def analytics_db(tmp_path):
    database_path = tmp_path / "analytics.db"
    products_csv = tmp_path / "products.csv"
    with products_csv.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(["product_id", "product_name", "category", "supplier", "unit_price", "initial_stock", "reorder_level"])
        writer.writerows([
            ["P001", "Notebook", "Paper", "Northstar", "3.50", "100", "5"],
            ["P002", "Pencil", "Writing", "Brightline", "0.75", "100", "5"],
        ])
    initialize_database(database_path, products_csv)
    initialize_inventory(database_path)
    initialize_sales(database_path)
    sale_dates = []
    sale_dates.append(create_sale([{"product_id": "P001", "quantity": 2}], database_path)["sale_id"])
    sale_dates.append(create_sale([{"product_id": "P002", "quantity": 4}], database_path)["sale_id"])
    sale_dates.append(create_sale([
        {"product_id": "P001", "quantity": 1}, {"product_id": "P002", "quantity": 2},
    ], database_path)["sale_id"])
    sale_dates.append(create_sale([{"product_id": "P001", "quantity": 3}], database_path)["sale_id"])
    dates = ["2025-03-08 09:15:00", "2025-03-09 13:30:00",
             "2025-03-10 08:00:00", "2025-03-11 19:45:00"]
    with get_connection(database_path) as connection:
        connection.executemany("UPDATE sales SET sale_date=? WHERE sale_id=?",
                               [(sale_date, sale_id) for sale_date, sale_id in zip(dates, sale_dates)])
    return database_path


def test_overview_inclusive_dates_products_categories_and_previous_period(analytics_db):
    report = get_sales_analytics(date(2025, 3, 10), date(2025, 3, 11), analytics_db)
    assert report["current"] == {
        "sales_count": 2, "revenue_paise": 1550, "units_sold": 6,
        "average_sale_paise": 775,
    }
    assert report["previous"] == {
        "sales_count": 2, "revenue_paise": 1000, "units_sold": 6,
        "average_sale_paise": 500,
    }
    assert report["comparison"]["revenue_paise"] == {
        "absolute_change": 550, "percent_change": 55.0,
    }
    assert report["previous_start_date"] == date(2025, 3, 8)
    assert report["previous_end_date"] == date(2025, 3, 9)
    products = report["products"].set_index("product_id")
    assert products.loc["P001", ["units_sold", "revenue_paise"]].tolist() == [4, 1400]
    assert products.loc["P002", ["units_sold", "revenue_paise"]].tolist() == [2, 150]
    categories = report["categories"].set_index("category")
    assert categories.loc["Paper", "revenue_paise"] == 1400
    assert categories.loc["Writing", "units_sold"] == 2
    assert report["daily_revenue"]["sale_date"].tolist() == ["2025-03-10", "2025-03-11"]


def test_analytics_empty_period_returns_zero_metrics_and_stable_columns(analytics_db):
    report = get_sales_analytics("2025-04-01", "2025-04-07", analytics_db)
    assert report["current"]["revenue_paise"] == 0
    assert report["current"]["sales_count"] == 0
    assert report["comparison"]["revenue_paise"] == {
        "absolute_change": 0, "percent_change": 0.0,
    }
    assert report["daily_revenue"].empty
    assert report["products"].empty
    assert report["categories"].empty


def test_sales_date_bounds_and_invalid_ranges(analytics_db):
    assert get_sales_date_bounds(analytics_db) == (date(2025, 3, 8), date(2025, 3, 11))
    with pytest.raises(ValueError, match="on or before"):
        get_sales_analytics("2025-03-12", "2025-03-11", analytics_db)
    with pytest.raises(ValueError, match="valid date"):
        get_sales_analytics("not-a-date", "2025-03-11", analytics_db)


def test_analytics_on_empty_database_reports_no_sales_bounds(tmp_path):
    database_path = tmp_path / "empty.db"
    products_csv = tmp_path / "empty_products.csv"
    with products_csv.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(["product_id", "product_name", "category", "supplier", "unit_price", "initial_stock", "reorder_level"])
    initialize_database(database_path, products_csv)
    initialize_sales(database_path)
    assert get_sales_date_bounds(database_path) is None


@pytest.fixture
def synthetic_source(tmp_path):
    sales_csv = tmp_path / "sales.csv"
    products_csv = tmp_path / "products.csv"
    with products_csv.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["product_id", "product_name", "category", "supplier", "unit_price",
                         "initial_stock", "reorder_level"])
        writer.writerows([
            ["P001", "Notebook", "Paper", "Northstar", "100.00", 100, 5],
            ["P002", "Pencil", "Writing", "Brightline", "0.50", 100, 5],
            ["P003", "Folder", "Storage", "Cedar", "10.00", 100, 5],
            ["P004", "Ruler", "Tools", "Cedar", "1.00", 100, 5],
        ])
    rows = [
        ["S001", "2025-03-02", "P001", "Notebook", 99, "999.00", "999.00"],
        ["S002", "2025-03-03", "P001", "Notebook", 5, "100.00", "5.00"],
        ["S003", "2025-03-09", "P002", "Pencil", 4, "0.75", "3.00"],
        ["S004", "2025-03-10", "P001", "Notebook", 2, "100.00", "7.00"],
        ["S005", "2025-03-10", "P002", "Pencil", 10, "0.75", "2.50"],
        ["S006", "2025-03-12", "P003", "Folder", 1, "10.00", "1.235"],
        ["S007", "2025-03-16", "P002", "Pencil", 1, "0.75", "0.75"],
        ["S008", "2025-03-17", "P003", "Folder", 30, "10.00", "5.00"],
        ["S009", "2025-04-01", "P001", "Notebook", 1, "100.00", "1.00"],
    ]
    with sales_csv.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["sale_id", "sale_date", "product_id", "product_name", "quantity_sold",
                         "unit_price", "total_amount"])
        writer.writerows(rows)
    return sales_csv, products_csv


def test_synthetic_source_currency_date_filter_and_quantity_rankings(synthetic_source, tmp_path):
    sales_csv, products_csv = synthetic_source
    empty_db = tmp_path / "separate_recorded.db"
    initialize_database(empty_db, tmp_path / "missing_catalog.csv")
    initialize_sales(empty_db)

    report = get_sales_analytics(
        "2025-03-10", "2025-03-16", empty_db,
        data_source=HISTORICAL_SYNTHETIC,
        sales_csv=sales_csv,
        products_csv=products_csv,
    )
    assert report["current"] == {
        "sales_count": 4, "revenue_paise": 1149, "units_sold": 14,
        "average_sale_paise": 287,
    }
    assert report["previous"] == {
        "sales_count": 2, "revenue_paise": 800, "units_sold": 9,
        "average_sale_paise": 400,
    }
    assert report["data_source"] == HISTORICAL_SYNTHETIC
    assert report["categories"].set_index("category").loc["Paper", "revenue_paise"] == 700
    # P2 leads by units despite lower historical revenue; price is not used to recalculate it.
    assert report["best_selling_products"]["product_id"].tolist() == ["P002", "P001", "P003"]
    assert report["least_selling_products"]["product_id"].tolist() == ["P003", "P001", "P002"]
    # P3 has zero sales in this range and therefore is not ranked at all.
    assert "P004" not in report["least_selling_products"]["product_id"].tolist()
    assert report["products"].set_index("product_id").loc["P003", "revenue_paise"] == 124
    assert get_sales_date_bounds(data_source=HISTORICAL_SYNTHETIC,
                                sales_csv=sales_csv, products_csv=products_csv) == (
                                    date(2025, 3, 2), date(2025, 4, 1))


def test_synthetic_empty_source_and_empty_recorded_source_are_independent(tmp_path):
    sales_csv = tmp_path / "empty_sales.csv"
    products_csv = tmp_path / "empty_products.csv"
    with sales_csv.open("w", newline="", encoding="utf-8") as file:
        csv.writer(file).writerow(["sale_id", "sale_date", "product_id", "product_name",
                                   "quantity_sold", "unit_price", "total_amount"])
    with products_csv.open("w", newline="", encoding="utf-8") as file:
        csv.writer(file).writerow(["product_id", "product_name", "category", "supplier",
                                   "unit_price", "initial_stock", "reorder_level"])
    database_path = tmp_path / "empty_recorded.db"
    initialize_database(database_path, tmp_path / "missing.csv")
    initialize_sales(database_path)

    historical = get_sales_analytics("2025-01-01", "2025-01-07", database_path,
        data_source=HISTORICAL_SYNTHETIC, sales_csv=sales_csv, products_csv=products_csv)
    recorded = get_sales_analytics("2025-01-01", "2025-01-07", database_path,
        data_source=RECORDED_STORE, sales_csv=sales_csv, products_csv=products_csv)
    assert get_sales_date_bounds(data_source=HISTORICAL_SYNTHETIC,
                                 sales_csv=sales_csv, products_csv=products_csv) is None
    for result in (historical, recorded):
        assert result["current"]["revenue_paise"] == 0
        assert result["daily_revenue"].empty
        assert result["products"].empty
        assert result["categories"].empty


def test_revenue_aggregations_daily_weekly_monday_and_monthly(synthetic_source, tmp_path):
    sales_csv, products_csv = synthetic_source
    database_path = tmp_path / "empty.db"
    initialize_database(database_path, tmp_path / "missing_catalog.csv")
    initialize_sales(database_path)

    daily = get_sales_analytics("2025-03-09", "2025-03-17", database_path,
        data_source=HISTORICAL_SYNTHETIC, aggregation="Daily",
        sales_csv=sales_csv, products_csv=products_csv)["revenue_trend"]
    weekly = get_sales_analytics("2025-03-09", "2025-03-17", database_path,
        data_source=HISTORICAL_SYNTHETIC, aggregation="Weekly",
        sales_csv=sales_csv, products_csv=products_csv)["revenue_trend"]
    monthly = get_sales_analytics("2025-03-09", "2025-04-01", database_path,
        data_source=HISTORICAL_SYNTHETIC, aggregation="Monthly",
        sales_csv=sales_csv, products_csv=products_csv)["revenue_trend"]

    assert daily["period_label"].tolist() == [
        "Mar 09, 2025", "Mar 10, 2025", "Mar 12, 2025", "Mar 16, 2025", "Mar 17, 2025",
    ]
    assert weekly["period_label"].tolist() == ["Week of Mar 03, 2025", "Week of Mar 10, 2025", "Week of Mar 17, 2025"]
    assert weekly["revenue_paise"].tolist() == [300, 1149, 500]
    assert monthly["period_label"].tolist() == ["March 2025", "April 2025"]
    assert monthly["revenue_paise"].tolist() == [1949, 100]


def test_recorded_product_rankings_and_weekly_boundary(analytics_db):
    report = get_sales_analytics("2025-03-09", "2025-03-10", analytics_db,
                                 data_source=RECORDED_STORE, aggregation="Weekly")
    assert report["current"]["revenue_paise"] == 800
    assert report["revenue_trend"]["period_label"].tolist() == [
        "Week of Mar 03, 2025", "Week of Mar 10, 2025",
    ]
    assert report["revenue_trend"]["revenue_paise"].tolist() == [300, 500]
    assert report["best_selling_products"]["product_id"].tolist() == ["P002", "P001"]
    assert report["least_selling_products"]["product_id"].tolist() == ["P001", "P002"]
