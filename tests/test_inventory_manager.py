"""Tests for current stock, stock movements, history, and stock alerts."""

import csv
import pytest

from database.db import DatabaseError, get_connection, initialize_database
from inventory.inventory_manager import (
    InventoryOperationError,
    get_current_stock,
    get_inventory,
    get_low_stock_products,
    get_out_of_stock_products,
    get_transaction_history,
    initialize_inventory,
    inventory_summary,
    stock_in,
    stock_out,
)
from products.product_manager import add_product, set_product_active


PRODUCT_COLUMNS = [
    "product_id", "product_name", "category", "supplier", "unit_price",
    "initial_stock", "reorder_level",
]


@pytest.fixture
def inventory_db(tmp_path):
    database_path = tmp_path / "inventory_test.db"
    products_csv = tmp_path / "products.csv"
    with products_csv.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(PRODUCT_COLUMNS)
        writer.writerows([
            ["P001", "Healthy Notebook", "Notebooks", "Northstar", 3.5, 20, 5],
            ["P002", "Low Pencil", "Writing", "Brightline", 0.75, 2, 5],
            ["P003", "Empty Folder", "Writing", "Brightline", 1.25, 0, 0],
        ])
    initialize_database(database_path, products_csv)
    assert initialize_inventory(database_path) == 3
    return database_path


def test_initialization_uses_initial_stock_once(inventory_db):
    assert get_current_stock("P001", inventory_db) == 20
    assert get_current_stock("P002", inventory_db) == 2
    assert initialize_inventory(inventory_db) == 0

    stock_in("P001", 4, "Delivery", inventory_db)
    assert initialize_inventory(inventory_db) == 0
    assert get_current_stock("P001", inventory_db) == 24


def test_new_products_receive_initial_inventory(inventory_db):
    product_id = add_product("New Marker", "Art", "Cedar", 2.5, 17, 4, inventory_db)
    assert get_current_stock(product_id, inventory_db) == 17


def test_stock_in_updates_stock_and_records_previous_and_new_values(inventory_db):
    result = stock_in("P001", 7, "Delivery note 42", inventory_db)

    assert result["previous_stock"] == 20
    assert result["new_stock"] == 27
    assert get_current_stock("P001", inventory_db) == 27
    history = get_transaction_history(inventory_db)
    assert len(history) == 1
    assert history.iloc[0]["transaction_type"] == "STOCK_IN"
    assert history.iloc[0]["quantity"] == 7
    assert history.iloc[0]["reason"] == "Delivery note 42"


def test_stock_out_updates_stock_and_prevents_negative_quantity(inventory_db):
    result = stock_out("P001", 6, "Damaged items", inventory_db)
    assert result["previous_stock"] == 20
    assert result["new_stock"] == 14
    assert get_current_stock("P001", inventory_db) == 14

    with pytest.raises(InventoryOperationError, match="cannot become negative"):
        stock_out("P001", 15, "Too many", inventory_db)
    assert get_current_stock("P001", inventory_db) == 14
    assert len(get_transaction_history(inventory_db)) == 1


@pytest.mark.parametrize("quantity", [0, -1, 1.5, True])
def test_non_positive_or_non_integer_quantities_are_rejected(inventory_db, quantity):
    with pytest.raises(InventoryOperationError, match="positive whole number"):
        stock_in("P001", quantity, database_path=inventory_db)


def test_stock_out_requires_reason(inventory_db):
    with pytest.raises(InventoryOperationError, match="reason is required"):
        stock_out("P001", 1, "  ", inventory_db)
    assert get_current_stock("P001", inventory_db) == 20
    assert get_transaction_history(inventory_db).empty


def test_low_out_and_healthy_classifications_use_reorder_level(inventory_db):
    summary = inventory_summary(inventory_db)
    assert summary == {
        "total_products": 3,
        "total_units": 22,
        "low_stock": 1,
        "out_of_stock": 1,
        "healthy_stock": 1,
    }
    assert get_low_stock_products(inventory_db)["product_id"].tolist() == ["P002"]
    assert get_out_of_stock_products(inventory_db)["product_id"].tolist() == ["P003"]


def test_inactive_products_are_excluded_from_alerts_and_operations(inventory_db):
    stock_in("P003", 3, "Restock", inventory_db)
    set_product_active("P003", False, inventory_db)

    assert "P003" not in set(get_out_of_stock_products(inventory_db)["product_id"])
    with pytest.raises(InventoryOperationError, match="Inactive products"):
        stock_out("P003", 1, "Should not happen", inventory_db)
    assert get_current_stock("P003", inventory_db) == 3

    # Deactivation preserves both the stock row and transaction history.
    assert len(get_transaction_history(inventory_db, product_id="P003")) == 1
    assert "P003" in set(get_inventory(inventory_db)["product_id"])
    assert "P003" not in set(get_inventory(inventory_db, active_only=True)["product_id"])


def test_transaction_history_filters_and_newest_first(inventory_db):
    stock_in("P001", 2, "First", inventory_db)
    stock_out("P001", 1, "Second", inventory_db)
    stock_in("P002", 5, "Third", inventory_db)

    history = get_transaction_history(inventory_db)
    assert history["transaction_type"].tolist() == ["STOCK_IN", "STOCK_OUT", "STOCK_IN"]
    assert history.iloc[0]["new_stock"] == 7
    filtered = get_transaction_history(inventory_db, product_id="P001", transaction_type="STOCK_OUT")
    assert len(filtered) == 1
    assert filtered.iloc[0]["reason"] == "Second"


def test_failed_history_insert_rolls_back_stock_update(inventory_db):
    with get_connection(inventory_db) as connection:
        connection.execute("""
            CREATE TRIGGER reject_inventory_history
            BEFORE INSERT ON inventory_transactions
            BEGIN
                SELECT RAISE(ABORT, 'forced history failure');
            END
        """)

    with pytest.raises(DatabaseError, match="forced history failure"):
        stock_in("P001", 5, "Should roll back", inventory_db)

    assert get_current_stock("P001", inventory_db) == 20
    assert get_transaction_history(inventory_db).empty


def test_unknown_product_and_foreign_key_are_rejected(inventory_db):
    with pytest.raises(InventoryOperationError, match="was not found"):
        stock_in("NO-SUCH-PRODUCT", 1, database_path=inventory_db)

    with pytest.raises(DatabaseError):
        with get_connection(inventory_db) as connection:
            connection.execute("""
                INSERT INTO inventory_transactions (
                    product_id, transaction_type, quantity, previous_stock, new_stock
                ) VALUES (?, ?, ?, ?, ?)
            """, ("NO-SUCH-PRODUCT", "STOCK_IN", 1, 0, 1))
