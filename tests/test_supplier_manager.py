"""Supplier storage, migration, validation, and product-link tests."""
import csv

import pytest

from database.db import get_connection, initialize_database
from inventory.inventory_manager import initialize_inventory, stock_in
from products.product_manager import add_product, update_product
from suppliers.supplier_manager import (
    SupplierInUseError, add_supplier, assign_supplier, delete_supplier,
    get_products_by_supplier, get_supplier, initialize_suppliers, list_suppliers,
    set_supplier_active, update_supplier,
)


@pytest.fixture
def supplier_db(tmp_path):
    db = tmp_path / "suppliers.db"
    csv_path = tmp_path / "products.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["product_id", "product_name", "category", "supplier", "unit_price", "initial_stock", "reorder_level"])
        writer.writerows([["P1", "Pad", "Paper", "Northstar", 2.5, 10, 3],
                          ["P2", "Pen", "Writing", " northstar ", 1, 5, 2],
                          ["P3", "Folder", "Paper", "Brightline", 4, 8, 2]])
    initialize_database(db, csv_path)
    return db


def test_supplier_migration_is_one_time_idempotent_and_keeps_product_links(supplier_db):
    assert initialize_suppliers(supplier_db) == 2
    assert initialize_suppliers(supplier_db) == 0
    records = list_suppliers(supplier_db)
    assert len(records) == 2
    north = records.loc[records.supplier_name.str.lower() == "northstar"].iloc[0]
    assert north.product_count == 2
    with get_connection(supplier_db) as conn:
        products = conn.execute("SELECT product_id, supplier, supplier_id FROM products ORDER BY product_id").fetchall()
    assert all(row["supplier_id"] for row in products)
    assert products[0]["supplier"] == "Northstar"


def test_supplier_crud_search_status_and_validation(supplier_db):
    initialize_suppliers(supplier_db)
    sid = add_supplier("Harbor Supply", "Sam Lee", "+1 (212) 555-0100", "sam@example.org", "Main St", "Notes", supplier_db)
    assert get_supplier(sid, supplier_db)["contact_person"] == "Sam Lee"
    update_supplier(sid, "Harbor Supplies", "Sam Lee", "2125550100", "new@example.org", database_path=supplier_db)
    assert list_suppliers(supplier_db, search="harbor", status="Active").iloc[0].supplier_name == "Harbor Supplies"
    set_supplier_active(sid, False, supplier_db)
    assert list_suppliers(supplier_db, status="Inactive").supplier_id.eq(sid).any()
    with pytest.raises(ValueError, match="already exists"):
        add_supplier("harbor supplies", database_path=supplier_db)
    with pytest.raises(ValueError, match="valid email"):
        add_supplier("Invalid Email Co", email="bad", database_path=supplier_db)
    with pytest.raises(ValueError, match="valid phone"):
        add_supplier("Invalid Phone Co", phone="abc", database_path=supplier_db)


def test_assignment_products_stock_and_deletion_protection(supplier_db):
    initialize_suppliers(supplier_db)
    initialize_inventory(supplier_db)
    suppliers = list_suppliers(supplier_db)
    bright = suppliers.loc[suppliers.supplier_name.str.lower() == "brightline"].iloc[0]
    stock_in("P1", 4, "delivery", supplier_db)
    assign_supplier("P1", bright.supplier_id, supplier_db)
    linked = get_products_by_supplier(bright.supplier_id, supplier_db)
    assert set(linked.product_id) == {"P1", "P3"}
    assert linked.loc[linked.product_id == "P1", "current_stock"].iloc[0] == 14
    with pytest.raises(SupplierInUseError):
        delete_supplier(bright.supplier_id, supplier_db)
    set_supplier_active(bright.supplier_id, False, supplier_db)
    with pytest.raises(ValueError, match="active supplier"):
        assign_supplier("P2", bright.supplier_id, supplier_db)
    assert set(get_products_by_supplier(bright.supplier_id, supplier_db).product_id) == {"P1", "P3"}


def test_migration_does_not_overwrite_existing_links_or_history(supplier_db):
    initialize_suppliers(supplier_db)
    initialize_inventory(supplier_db)
    suppliers = list_suppliers(supplier_db)
    bright = suppliers.loc[suppliers.supplier_name == "Brightline"].iloc[0]
    assign_supplier("P1", bright.supplier_id, supplier_db)
    stock_in("P1", 2, "delivery", supplier_db)
    with get_connection(supplier_db) as conn:
        before = (conn.execute("SELECT supplier_id FROM products WHERE product_id='P1'").fetchone()[0],
                  conn.execute("SELECT current_stock FROM inventory WHERE product_id='P1'").fetchone()[0],
                  conn.execute("SELECT COUNT(*) FROM inventory_transactions").fetchone()[0])
    initialize_suppliers(supplier_db)
    with get_connection(supplier_db) as conn:
        after = (conn.execute("SELECT supplier_id FROM products WHERE product_id='P1'").fetchone()[0],
                 conn.execute("SELECT current_stock FROM inventory WHERE product_id='P1'").fetchone()[0],
                 conn.execute("SELECT COUNT(*) FROM inventory_transactions").fetchone()[0])
    assert after == before


def test_product_manager_uses_supplier_ids_and_preserves_inactive_existing_link(supplier_db):
    initialize_suppliers(supplier_db)
    initialize_inventory(supplier_db)
    records = list_suppliers(supplier_db)
    north = records.loc[records.supplier_name == "Northstar"].iloc[0]
    bright = records.loc[records.supplier_name == "Brightline"].iloc[0]
    product_id = add_product("New Eraser", "Writing", "Brightline", 1.5, 4, 2,
                             supplier_db, supplier_id=bright.supplier_id)
    update_product(product_id, "Soft Eraser", "Writing", "Northstar", 1.75, 4, 2,
                   supplier_db, supplier_id=north.supplier_id)
    assert get_products_by_supplier(north.supplier_id, supplier_db).product_id.str.contains(product_id).any()
    set_supplier_active(north.supplier_id, False, supplier_db)
    update_product(product_id, "Soft Eraser 2", "Writing", "Northstar", 1.75, 4, 2, supplier_db)
    assert get_products_by_supplier(north.supplier_id, supplier_db).product_id.str.contains(product_id).any()
