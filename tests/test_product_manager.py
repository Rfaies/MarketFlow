"""Tests for SQLite initialization and product catalog operations."""

import csv

import pytest

from database.db import DatabaseError, create_tables, initialize_database
from products.product_manager import (
    DuplicateProductError,
    ProductInUseError,
    add_product,
    delete_product,
    get_product,
    list_products,
    product_summary,
    set_product_active,
    update_product,
)


PRODUCT_COLUMNS = [
    "product_id", "product_name", "category", "supplier", "unit_price",
    "initial_stock", "reorder_level",
]


def write_products_csv(path, rows=None):
    """Write a small isolated import CSV for database tests."""
    rows = rows or [
        ["P001", "Notebook", "Notebooks", "Northstar", "3.50", "40", "10"],
        ["P002", "Pencil", "Writing", "Brightline", "0.75", "80", "20"],
    ]
    with path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(PRODUCT_COLUMNS)
        writer.writerows(rows)


@pytest.fixture
def catalog(tmp_path):
    database_path = tmp_path / "test_marketflow.db"
    products_csv = tmp_path / "products.csv"
    write_products_csv(products_csv)
    assert initialize_database(database_path, products_csv) == 2
    return database_path, products_csv


def test_database_initialization_imports_once_and_preserves_changes(catalog):
    database_path, products_csv = catalog
    assert len(list_products(database_path)) == 2

    update_product("P001", "Updated Notebook", "Notebooks", "Northstar", 4.25,
                   35, 9, database_path)
    assert initialize_database(database_path, products_csv) == 0
    assert get_product("P001", database_path)["product_name"] == "Updated Notebook"


def test_csv_import_marker_prevents_reimport_after_catalog_is_emptied(catalog):
    database_path, products_csv = catalog
    delete_product("P001", database_path, sales_csv=database_path.parent / "no_sales.csv")
    delete_product("P002", database_path, sales_csv=database_path.parent / "no_sales.csv")

    assert initialize_database(database_path, products_csv) == 0
    assert list_products(database_path).empty


def test_existing_database_products_are_not_overwritten_by_csv(tmp_path):
    database_path = tmp_path / "existing.db"
    products_csv = tmp_path / "products.csv"
    write_products_csv(products_csv)
    create_tables(database_path)
    add_product("My edited item", "Custom", "Local supplier", 7.0, 3, 1,
                database_path, product_id="P900")

    assert initialize_database(database_path, products_csv) == 0
    products = list_products(database_path)
    assert products["product_id"].tolist() == ["P900"]
    assert products.iloc[0]["product_name"] == "My edited item"


def test_malformed_csv_does_not_partially_import(tmp_path):
    database_path = tmp_path / "broken.db"
    products_csv = tmp_path / "products.csv"
    write_products_csv(products_csv, [
        ["P001", "Okay", "Writing", "Supplier", "2.00", "10", "2"],
        ["P002", "Broken", "Writing", "Supplier", "not-a-price", "10", "2"],
    ])

    with pytest.raises(DatabaseError, match="Invalid product data"):
        initialize_database(database_path, products_csv)
    assert list_products(database_path).empty


def test_add_retrieve_update_and_summary(catalog):
    database_path, _ = catalog
    product_id = add_product("Marker Set", "Art Supplies", "Cedar", 5.50, 12, 4,
                             database_path)
    created = get_product(product_id, database_path)
    assert created["product_name"] == "Marker Set"
    assert created["is_active"] == 1

    update_product(product_id, "Fine Markers", "Art Supplies", "Cedar", 6.00,
                   10, 3, database_path)
    assert get_product(product_id, database_path)["unit_price"] == 6.00
    assert product_summary(database_path) == (3, 3, 3)


def test_search_and_category_filter(catalog):
    database_path, _ = catalog
    results = list_products(database_path, search="P00", category="Writing")
    assert results["product_id"].tolist() == ["P002"]
    assert list_products(database_path, search="missing").empty


def test_duplicate_ids_and_invalid_values_are_rejected(catalog):
    database_path, _ = catalog
    with pytest.raises(DuplicateProductError):
        add_product("Another notebook", "Notebooks", "Northstar", 2.0, 2, 1,
                    database_path, product_id="P001")
    with pytest.raises(ValueError, match="required"):
        add_product("  ", "Writing", "Brightline", 2.0, 2, 1, database_path)
    with pytest.raises(ValueError, match="greater than zero"):
        add_product("Bad price", "Writing", "Brightline", 0, 2, 1, database_path)
    with pytest.raises(ValueError, match="Initial stock"):
        add_product("Bad stock", "Writing", "Brightline", 1.0, -1, 1, database_path)
    with pytest.raises(ValueError, match="Reorder level"):
        add_product("Bad reorder", "Writing", "Brightline", 1.0, 2, -1, database_path)


def test_deletion_is_blocked_for_sales_references_and_deactivation_is_safe(catalog, tmp_path):
    database_path, _ = catalog
    sales_csv = tmp_path / "sales.csv"
    sales_csv.write_text("sale_id,product_id\nS000001,P001\n", encoding="utf-8")

    with pytest.raises(ProductInUseError, match="Deactivate it instead"):
        delete_product("P001", database_path, sales_csv)

    set_product_active("P001", False, database_path)
    assert get_product("P001", database_path)["is_active"] == 0
    assert product_summary(database_path) == (2, 1, 2)


def test_unavailable_database_is_reported(tmp_path):
    database_path = tmp_path / "folder.db"
    database_path.mkdir()
    with pytest.raises(DatabaseError, match="Database operation failed"):
        initialize_database(database_path, tmp_path / "missing.csv")
