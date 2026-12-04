"""SQLite operations for current stock and inventory movement history."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from config.settings import DATABASE_PATH
from database.db import get_connection

INVENTORY_COLUMNS = [
    "product_id", "product_name", "category", "supplier", "current_stock",
    "reorder_level", "is_active", "updated_at",
]
HISTORY_COLUMNS = [
    "transaction_id", "product_name", "product_id", "transaction_type", "quantity",
    "previous_stock", "new_stock", "reason", "transaction_date",
]
ALERT_COLUMNS = [
    "product_id", "product_name", "current_stock", "reorder_level", "category", "supplier",
]


class InventoryOperationError(ValueError):
    """Raised when a requested stock movement cannot be completed."""


def initialize_inventory(database_path: Path = DATABASE_PATH) -> int:
    """Create inventory tables and initialize only products missing a stock row.

    An insert trigger gives products added later their initial stock as well.
    Existing current-stock values are never overwritten.
    """
    with get_connection(database_path) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS inventory (
                product_id TEXT PRIMARY KEY
                    REFERENCES products(product_id) ON DELETE CASCADE,
                current_stock INTEGER NOT NULL CHECK (current_stock >= 0),
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS inventory_transactions (
                transaction_id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id TEXT NOT NULL
                    REFERENCES products(product_id) ON DELETE RESTRICT,
                transaction_type TEXT NOT NULL
                    CHECK (transaction_type IN ('STOCK_IN', 'STOCK_OUT')),
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                previous_stock INTEGER NOT NULL CHECK (previous_stock >= 0),
                new_stock INTEGER NOT NULL CHECK (new_stock >= 0),
                reason TEXT NOT NULL DEFAULT '',
                transaction_date TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CHECK (
                    (transaction_type = 'STOCK_IN' AND new_stock = previous_stock + quantity)
                    OR
                    (transaction_type = 'STOCK_OUT' AND previous_stock >= quantity
                     AND new_stock = previous_stock - quantity)
                )
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_inventory_transactions_product_date
            ON inventory_transactions (product_id, transaction_id DESC)
        """)
        connection.execute("""
            CREATE TRIGGER IF NOT EXISTS initialize_new_product_inventory
            AFTER INSERT ON products
            BEGIN
                INSERT OR IGNORE INTO inventory (product_id, current_stock)
                VALUES (NEW.product_id, NEW.initial_stock);
            END
        """)
        result = connection.execute("""
            INSERT OR IGNORE INTO inventory (product_id, current_stock)
            SELECT product_id, initial_stock FROM products
        """)
        return max(result.rowcount, 0)


def get_inventory(database_path: Path = DATABASE_PATH, active_only: bool = False) -> pd.DataFrame:
    """Return each product with its current stock and reorder level."""
    query = """
        SELECT p.product_id, p.product_name, p.category, p.supplier,
               i.current_stock, p.reorder_level, p.is_active, i.updated_at
        FROM products AS p
        JOIN inventory AS i ON i.product_id = p.product_id
    """
    if active_only:
        query += " WHERE p.is_active = 1"
    query += " ORDER BY p.product_name COLLATE NOCASE, p.product_id"
    with get_connection(database_path) as connection:
        rows = connection.execute(query).fetchall()
    return pd.DataFrame([dict(row) for row in rows], columns=INVENTORY_COLUMNS)


def get_current_stock(product_id: str, database_path: Path = DATABASE_PATH) -> int | None:
    """Return current stock for a product, or ``None`` if it is not found."""
    with get_connection(database_path) as connection:
        row = connection.execute(
            "SELECT current_stock FROM inventory WHERE product_id = ?", (product_id,)
        ).fetchone()
    return int(row["current_stock"]) if row else None


def _validate_quantity(quantity: int) -> None:
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise InventoryOperationError("Quantity must be a positive whole number.")


def _record_stock_change(
    product_id: str,
    quantity: int,
    transaction_type: str,
    reason: str,
    database_path: Path,
) -> dict[str, object]:
    """Update stock and write its history row in one immediate transaction."""
    _validate_quantity(quantity)
    clean_reason = reason.strip()
    if transaction_type == "STOCK_OUT" and not clean_reason:
        raise InventoryOperationError("A reason is required for stock-out operations.")

    with get_connection(database_path) as connection:
        # Reserve the write lock before reading stock, so two operations
        # cannot both make decisions using the same old quantity.
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("""
            SELECT p.is_active, i.current_stock
            FROM products AS p
            JOIN inventory AS i ON i.product_id = p.product_id
            WHERE p.product_id = ?
        """, (product_id,)).fetchone()
        if row is None:
            raise InventoryOperationError(f"Product '{product_id}' was not found.")
        if not row["is_active"]:
            raise InventoryOperationError("Inactive products cannot have stock movements.")

        previous_stock = int(row["current_stock"])
        if transaction_type == "STOCK_OUT" and quantity > previous_stock:
            raise InventoryOperationError(
                f"Only {previous_stock} units are available; stock cannot become negative."
            )
        new_stock = (previous_stock + quantity if transaction_type == "STOCK_IN"
                     else previous_stock - quantity)
        connection.execute("""
            UPDATE inventory
            SET current_stock = ?, updated_at = CURRENT_TIMESTAMP
            WHERE product_id = ?
        """, (new_stock, product_id))
        cursor = connection.execute("""
            INSERT INTO inventory_transactions (
                product_id, transaction_type, quantity, previous_stock, new_stock, reason
            ) VALUES (?, ?, ?, ?, ?, ?)
        """, (product_id, transaction_type, quantity, previous_stock, new_stock,
              clean_reason))
        return {
            "transaction_id": int(cursor.lastrowid),
            "product_id": product_id,
            "transaction_type": transaction_type,
            "quantity": quantity,
            "previous_stock": previous_stock,
            "new_stock": new_stock,
            "reason": clean_reason,
        }


def stock_in(
    product_id: str,
    quantity: int,
    reason: str = "",
    database_path: Path = DATABASE_PATH,
) -> dict[str, object]:
    """Add stock and record a STOCK_IN transaction atomically."""
    return _record_stock_change(product_id, quantity, "STOCK_IN", reason, database_path)


def stock_out(
    product_id: str,
    quantity: int,
    reason: str,
    database_path: Path = DATABASE_PATH,
) -> dict[str, object]:
    """Remove available stock and record a STOCK_OUT transaction atomically."""
    return _record_stock_change(product_id, quantity, "STOCK_OUT", reason, database_path)


def get_transaction_history(
    database_path: Path = DATABASE_PATH,
    product_id: str | None = None,
    transaction_type: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> pd.DataFrame:
    """Return transaction rows, newest first, with optional product/type/date filters."""
    query = """
        SELECT t.transaction_id, p.product_name, t.product_id, t.transaction_type,
               t.quantity, t.previous_stock, t.new_stock, t.reason, t.transaction_date
        FROM inventory_transactions AS t
        JOIN products AS p ON p.product_id = t.product_id
        WHERE 1 = 1
    """
    parameters: list[object] = []
    if product_id and product_id != "All products":
        query += " AND t.product_id = ?"
        parameters.append(product_id)
    if transaction_type and transaction_type != "All types":
        query += " AND t.transaction_type = ?"
        parameters.append(transaction_type)
    if start_date:
        query += " AND date(t.transaction_date) >= date(?)"
        parameters.append(start_date)
    if end_date:
        query += " AND date(t.transaction_date) <= date(?)"
        parameters.append(end_date)
    query += " ORDER BY t.transaction_id DESC"
    with get_connection(database_path) as connection:
        rows = connection.execute(query, parameters).fetchall()
    return pd.DataFrame([dict(row) for row in rows], columns=HISTORY_COLUMNS)


def inventory_summary(database_path: Path = DATABASE_PATH) -> dict[str, int]:
    """Summarize active products and their healthy, low, or zero stock."""
    with get_connection(database_path) as connection:
        row = connection.execute("""
            SELECT COUNT(*) AS total_products,
                   COALESCE(SUM(i.current_stock), 0) AS total_units,
                   SUM(CASE WHEN i.current_stock > 0
                                 AND i.current_stock <= p.reorder_level THEN 1 ELSE 0 END) AS low_stock,
                   SUM(CASE WHEN i.current_stock = 0 THEN 1 ELSE 0 END) AS out_of_stock,
                   SUM(CASE WHEN i.current_stock > p.reorder_level THEN 1 ELSE 0 END) AS healthy_stock
            FROM products AS p
            JOIN inventory AS i ON i.product_id = p.product_id
            WHERE p.is_active = 1
        """).fetchone()
    return {key: int(row[key] or 0) for key in
            ("total_products", "total_units", "low_stock", "out_of_stock", "healthy_stock")}


def get_low_stock_products(database_path: Path = DATABASE_PATH) -> pd.DataFrame:
    """Return active products with stock above zero and at or below reorder level."""
    return _get_stock_alerts(database_path, "i.current_stock > 0 AND i.current_stock <= p.reorder_level")


def get_out_of_stock_products(database_path: Path = DATABASE_PATH) -> pd.DataFrame:
    """Return active products whose current stock is zero."""
    return _get_stock_alerts(database_path, "i.current_stock = 0")


def _get_stock_alerts(database_path: Path, condition: str) -> pd.DataFrame:
    """Return selected product fields for a fixed internal stock condition."""
    with get_connection(database_path) as connection:
        rows = connection.execute(f"""
            SELECT p.product_id, p.product_name, i.current_stock,
                   p.reorder_level, p.category, p.supplier
            FROM products AS p
            JOIN inventory AS i ON i.product_id = p.product_id
            WHERE p.is_active = 1 AND {condition}
            ORDER BY p.product_name COLLATE NOCASE
        """).fetchall()
    return pd.DataFrame([dict(row) for row in rows], columns=ALERT_COLUMNS)
