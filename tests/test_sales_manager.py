"""Tests for sale recording, history, and atomic stock integration."""

import csv

import pytest

from database.db import DatabaseError, get_connection, initialize_database
from inventory.inventory_manager import (
    get_current_stock,
    get_transaction_history,
    initialize_inventory,
    stock_out,
)
from products.product_manager import set_product_active, update_product
from sales.sales_manager import (
    SaleOperationError,
    create_sale,
    get_sale_detail,
    get_sales,
    initialize_sales,
    price_to_paise,
)


@pytest.fixture
def sales_db(tmp_path):
    database_path = tmp_path / "sales_test.db"
    products_csv = tmp_path / "products.csv"
    with products_csv.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow([
            "product_id", "product_name", "category", "supplier", "unit_price",
            "initial_stock", "reorder_level",
        ])
        writer.writerows([
            ["P001", "Notebook", "Paper", "Northstar", "3.50", "20", "5"],
            ["P002", "Pencil", "Writing", "Brightline", "0.75", "12", "3"],
        ])
    initialize_database(database_path, products_csv)
    initialize_inventory(database_path)
    initialize_sales(database_path)
    return database_path


def test_multi_product_sale_uses_exact_paise_and_reduces_inventory(sales_db):
    sale = create_sale([
        # Any client-supplied price is deliberately ignored by the backend.
        {"product_id": "P001", "quantity": 2, "unit_price_paise": 1},
        {"product_id": "P002", "quantity": 1},
    ], sales_db)

    assert sale["total_amount_paise"] == 775
    assert sale["product_count"] == 2
    assert sale["total_units"] == 3
    assert get_current_stock("P001", sales_db) == 18
    assert get_current_stock("P002", sales_db) == 11
    detail = get_sale_detail(sale["sale_id"], sales_db)
    assert detail["sale"]["total_amount_paise"] == 775
    assert detail["items"]["unit_price_paise"].tolist() == [350, 75]
    assert detail["items"]["subtotal_paise"].tolist() == [700, 75]
    movements = get_transaction_history(sales_db)
    assert len(movements) == 2
    assert set(movements["transaction_type"]) == {"STOCK_OUT"}
    assert set(movements["reason"]) == {f"Sale #{sale['sale_id']}"}


def test_duplicate_cart_product_ids_are_combined(sales_db):
    sale = create_sale([
        {"product_id": "P001", "quantity": 1},
        {"product_id": "P001", "quantity": 2},
    ], sales_db)

    detail = get_sale_detail(sale["sale_id"], sales_db)
    assert len(detail["items"]) == 1
    assert detail["items"].iloc[0]["quantity"] == 3
    assert detail["items"].iloc[0]["subtotal_paise"] == 1050
    assert get_current_stock("P001", sales_db) == 17


def test_sale_rechecks_stock_and_active_status(sales_db):
    stock_out("P001", 18, "Other checkout", sales_db)
    with pytest.raises(SaleOperationError, match="Only 2 units"):
        create_sale([{"product_id": "P001", "quantity": 3}], sales_db)
    assert get_sales(sales_db).empty

    set_product_active("P002", False, sales_db)
    with pytest.raises(SaleOperationError, match="inactive"):
        create_sale([{"product_id": "P002", "quantity": 1}], sales_db)
    assert get_current_stock("P002", sales_db) == 12
    assert get_sales(sales_db).empty


def test_prices_are_read_from_database_and_snapshotted(sales_db):
    update_product("P001", "Notebook", "Paper", "Northstar", 4.25, 20, 5, sales_db)
    sale = create_sale([{"product_id": "P001", "quantity": 2}], sales_db)
    update_product("P001", "Notebook", "Paper", "Northstar", 99.99, 18, 5, sales_db)

    detail = get_sale_detail(sale["sale_id"], sales_db)
    assert detail["items"].iloc[0]["unit_price_paise"] == 425
    assert detail["items"].iloc[0]["subtotal_paise"] == 850
    assert detail["sale"]["total_amount_paise"] == 850


@pytest.mark.parametrize("quantity", [0, -1, 1.5, True])
def test_invalid_sale_quantities_are_rejected_without_database_changes(sales_db, quantity):
    with pytest.raises(SaleOperationError, match="positive whole numbers"):
        create_sale([{"product_id": "P001", "quantity": quantity}], sales_db)
    assert get_current_stock("P001", sales_db) == 20
    assert get_sales(sales_db).empty


def test_empty_and_unknown_product_sales_are_rejected(sales_db):
    with pytest.raises(SaleOperationError, match="at least one"):
        create_sale([], sales_db)
    with pytest.raises(SaleOperationError, match="no longer available"):
        create_sale([{"product_id": "MISSING", "quantity": 1}], sales_db)
    assert get_sales(sales_db).empty


def test_database_failure_rolls_back_sale_items_stock_and_movement_history(sales_db):
    with get_connection(sales_db) as connection:
        connection.execute("""
            CREATE TRIGGER reject_sale_movement
            BEFORE INSERT ON inventory_transactions
            WHEN NEW.product_id = 'P002' AND NEW.reason LIKE 'Sale #%'
            BEGIN
                SELECT RAISE(ABORT, 'forced sale movement failure');
            END
        """)

    with pytest.raises(DatabaseError, match="forced sale movement failure"):
        create_sale([
            {"product_id": "P001", "quantity": 2},
            {"product_id": "P002", "quantity": 1},
        ], sales_db)

    assert get_sales(sales_db).empty
    assert get_current_stock("P001", sales_db) == 20
    assert get_current_stock("P002", sales_db) == 12
    assert get_transaction_history(sales_db).empty
    with get_connection(sales_db) as connection:
        item_count = connection.execute("SELECT COUNT(*) FROM sale_items").fetchone()[0]
    assert item_count == 0


def test_sales_history_search_and_detail(sales_db):
    first_sale = create_sale([{"product_id": "P001", "quantity": 1}], sales_db)
    second_sale = create_sale([{"product_id": "P002", "quantity": 2}], sales_db)

    assert get_sales(sales_db).sale_id.tolist() == [second_sale["sale_id"], first_sale["sale_id"]]
    assert get_sales(sales_db, search="Pencil").sale_id.tolist() == [second_sale["sale_id"]]
    assert get_sales(sales_db, search=str(first_sale["sale_id"])).sale_id.tolist() == [first_sale["sale_id"]]
    assert get_sale_detail(-1, sales_db) is None


@pytest.mark.parametrize(("amount", "expected"), [("1.00", 100), ("3.50", 350), ("1.235", 124)])
def test_price_conversion_rounds_to_integer_paise(amount, expected):
    assert price_to_paise(amount) == expected
