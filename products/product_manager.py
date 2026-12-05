"""Validated product catalog operations backed by SQLite."""

from __future__ import annotations

import math
import sqlite3
import uuid
from pathlib import Path

import pandas as pd

from config.settings import DATABASE_PATH, SALES_CSV
from database.db import DatabaseError, get_connection


class DuplicateProductError(ValueError):
    """Raised when a product ID is already in use."""


class ProductInUseError(ValueError):
    """Raised when a product is still referenced by the sales CSV."""


def validate_product(
    product_name: str,
    category: str,
    supplier: str,
    unit_price: float,
    initial_stock: int,
    reorder_level: int,
) -> tuple[str, str, str, float, int, int]:
    """Validate and normalize the editable product fields."""
    name, clean_category, clean_supplier = product_name.strip(), category.strip(), supplier.strip()
    if not name or not clean_category or not clean_supplier:
        raise ValueError("Product name, category, and supplier are required.")
    try:
        price = float(unit_price)
    except (TypeError, ValueError) as error:
        raise ValueError("Unit price must be a number greater than zero.") from error
    if not math.isfinite(price) or price <= 0:
        raise ValueError("Unit price must be a finite number greater than zero.")
    if isinstance(initial_stock, bool) or not isinstance(initial_stock, int) or initial_stock < 0:
        raise ValueError("Initial stock must be a whole number of zero or more.")
    if isinstance(reorder_level, bool) or not isinstance(reorder_level, int) or reorder_level < 0:
        raise ValueError("Reorder level must be a whole number of zero or more.")
    return name, clean_category, clean_supplier, price, initial_stock, reorder_level


def list_products(
    database_path: Path = DATABASE_PATH,
    search: str = "",
    category: str | None = None,
    active_only: bool = False,
) -> pd.DataFrame:
    """Return products, optionally filtered by search text, category, or status."""
    query = "SELECT * FROM products WHERE 1 = 1"
    parameters: list[object] = []
    if search.strip():
        query += " AND (product_name LIKE ? OR product_id LIKE ?)"
        pattern = f"%{search.strip()}%"
        parameters.extend((pattern, pattern))
    if category and category != "All categories":
        query += " AND category = ?"
        parameters.append(category)
    if active_only:
        query += " AND is_active = 1"
    query += " ORDER BY product_name COLLATE NOCASE, product_id"
    with get_connection(database_path) as connection:
        rows = connection.execute(query, parameters).fetchall()
    return pd.DataFrame([dict(row) for row in rows])


def get_product(product_id: str, database_path: Path = DATABASE_PATH) -> dict[str, object] | None:
    """Return one product as a dictionary, or ``None`` if not found."""
    with get_connection(database_path) as connection:
        row = connection.execute(
            "SELECT * FROM products WHERE product_id = ?", (product_id,)
        ).fetchone()
    return dict(row) if row else None


def add_product(
    product_name: str,
    category: str,
    supplier: str,
    unit_price: float,
    initial_stock: int,
    reorder_level: int,
    database_path: Path = DATABASE_PATH,
    product_id: str | None = None,
    supplier_id: str | None = None,
) -> str:
    """Add a product and return its ID; IDs are generated when omitted."""
    values = validate_product(product_name, category, supplier, unit_price,
                              initial_stock, reorder_level)
    new_id = product_id.strip() if product_id is not None else f"P-{uuid.uuid4().hex.upper()}"
    if not new_id:
        raise ValueError("Product ID cannot be empty.")
    try:
        with get_connection(database_path) as connection:
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(products)")}
            if "supplier_id" in columns:
                if supplier_id is None:
                    raise ValueError("Choose an active supplier.")
                supplier_row = connection.execute(
                    "SELECT supplier_name FROM suppliers WHERE supplier_id=? AND is_active=1", (supplier_id,)
                ).fetchone()
                if supplier_row is None:
                    raise ValueError("Choose an active supplier.")
                values = (*values[:2], supplier_row["supplier_name"], *values[3:])
                connection.execute("""INSERT INTO products (
                    product_id, product_name, category, supplier, unit_price,
                    initial_stock, reorder_level, supplier_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (new_id, *values, supplier_id))
            else:
                connection.execute("""INSERT INTO products (
                    product_id, product_name, category, supplier, unit_price,
                    initial_stock, reorder_level
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""", (new_id, *values))
    except DatabaseError as error:
        if isinstance(error.__cause__, sqlite3.IntegrityError):
            raise DuplicateProductError(f"Product ID '{new_id}' is already in use.") from error
        raise
    return new_id


def update_product(
    product_id: str,
    product_name: str,
    category: str,
    supplier: str,
    unit_price: float,
    initial_stock: int,
    reorder_level: int,
    database_path: Path = DATABASE_PATH,
    supplier_id: str | None = None,
) -> None:
    """Update product details without changing its ID or active status."""
    values = validate_product(product_name, category, supplier, unit_price,
                              initial_stock, reorder_level)
    with get_connection(database_path) as connection:
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(products)")}
        if "supplier_id" in columns:
            current = connection.execute("SELECT supplier_id FROM products WHERE product_id=?", (product_id,)).fetchone()
            chosen_id = supplier_id if supplier_id is not None else (current["supplier_id"] if current else None)
            supplier_row = connection.execute("SELECT supplier_name, is_active FROM suppliers WHERE supplier_id=?", (chosen_id,)).fetchone() if chosen_id else None
            if supplier_row is None:
                raise ValueError("Choose an active supplier.")
            if supplier_id is not None and not supplier_row["is_active"]:
                raise ValueError("Choose an active supplier.")
            values = (*values[:2], supplier_row["supplier_name"], *values[3:])
            result = connection.execute("""
                UPDATE products SET product_name=?, category=?, supplier=?, unit_price=?,
                    initial_stock=?, reorder_level=?, supplier_id=?, updated_at=CURRENT_TIMESTAMP
                WHERE product_id=?
            """, (*values, chosen_id, product_id))
        else:
            result = connection.execute("""
            UPDATE products
            SET product_name = ?, category = ?, supplier = ?, unit_price = ?,
                initial_stock = ?, reorder_level = ?, updated_at = CURRENT_TIMESTAMP
            WHERE product_id = ?
            """, (*values, product_id))
        if result.rowcount == 0:
            raise ValueError(f"Product '{product_id}' was not found.")


def set_product_active(
    product_id: str, is_active: bool, database_path: Path = DATABASE_PATH
) -> None:
    """Activate or deactivate a product without deleting its history."""
    with get_connection(database_path) as connection:
        result = connection.execute("""
            UPDATE products SET is_active = ?, updated_at = CURRENT_TIMESTAMP
            WHERE product_id = ?
        """, (int(is_active), product_id))
        if result.rowcount == 0:
            raise ValueError(f"Product '{product_id}' was not found.")


def delete_product(
    product_id: str,
    database_path: Path = DATABASE_PATH,
    sales_csv: Path = SALES_CSV,
) -> None:
    """Delete products without synthetic sales references or blocking DB history.

    SQLite foreign keys also prevent deletion when recorded sales or inventory
    transactions still reference the product. Deactivate products to preserve
    those historical links.
    """
    if sales_csv.exists():
        try:
            sales = pd.read_csv(sales_csv, usecols=["product_id"], dtype=str)
        except (OSError, ValueError, pd.errors.ParserError) as error:
            raise ProductInUseError(
                "The sales CSV could not be checked, so this product cannot be deleted safely."
            ) from error
        if sales["product_id"].eq(product_id).any():
            raise ProductInUseError(
                "This product appears in sales history. Deactivate it instead to preserve that history."
            )
    with get_connection(database_path) as connection:
        result = connection.execute("DELETE FROM products WHERE product_id = ?", (product_id,))
        if result.rowcount == 0:
            raise ValueError(f"Product '{product_id}' was not found.")


def product_summary(database_path: Path = DATABASE_PATH) -> tuple[int, int, int]:
    """Return total products, active products, and active categories."""
    with get_connection(database_path) as connection:
        row = connection.execute("""
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN is_active = 1 THEN 1 ELSE 0 END) AS active,
                   COUNT(DISTINCT category) AS categories
            FROM products
        """).fetchone()
    return int(row["total"]), int(row["active"] or 0), int(row["categories"])
