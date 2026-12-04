"""Persistent sales operations integrated atomically with inventory."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Iterable

import pandas as pd

from config.settings import DATABASE_PATH
from database.db import get_connection

MAX_SQLITE_INTEGER = 2**63 - 1
SALE_COLUMNS = ["sale_id", "sale_date", "total_amount_paise", "created_at",
                "product_count", "total_units"]
SALE_ITEM_COLUMNS = ["sale_item_id", "sale_id", "product_id", "product_name",
                     "quantity", "unit_price_paise", "subtotal_paise"]


class SaleOperationError(ValueError):
    """Raised when sale details fail validation or inventory checks."""


def price_to_paise(unit_price: object) -> int:
    """Convert a decimal rupee price to integer paise without binary float math."""
    try:
        price = Decimal(str(unit_price))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise SaleOperationError("Product price is not a valid monetary amount.") from error
    if not price.is_finite() or price <= 0:
        raise SaleOperationError("Product price must be a finite amount greater than zero.")
    try:
        rounded = price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation as error:
        raise SaleOperationError("Product price is too large to process.") from error
    paise = int(rounded * 100)
    if paise <= 0:
        raise SaleOperationError("Product price must be at least one paisa.")
    if paise > MAX_SQLITE_INTEGER:
        raise SaleOperationError("Product price is too large to store as paise.")
    return paise


def format_rupees(amount_paise: int) -> str:
    """Format an integer paise amount for the user interface."""
    sign = "-" if amount_paise < 0 else ""
    rupees, paise = divmod(abs(amount_paise), 100)
    return f"₹{sign}{rupees:,}.{paise:02d}"


def initialize_sales(database_path: Path = DATABASE_PATH) -> None:
    """Create sales tables without changing existing product or inventory tables."""
    with get_connection(database_path) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS sales (
                sale_id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_date TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                total_amount_paise INTEGER NOT NULL CHECK (total_amount_paise > 0),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS sale_items (
                sale_item_id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id INTEGER NOT NULL REFERENCES sales(sale_id) ON DELETE RESTRICT,
                product_id TEXT NOT NULL REFERENCES products(product_id) ON DELETE RESTRICT,
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                unit_price_paise INTEGER NOT NULL CHECK (unit_price_paise > 0),
                subtotal_paise INTEGER NOT NULL CHECK (
                    subtotal_paise = quantity * unit_price_paise AND subtotal_paise > 0
                ),
                UNIQUE (sale_id, product_id)
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_sales_date
            ON sales (sale_date DESC, sale_id DESC)
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_sale_items_product
            ON sale_items (product_id, sale_id)
        """)


def get_saleable_products(database_path: Path = DATABASE_PATH) -> pd.DataFrame:
    """Return active products and current stock for sale selection."""
    with get_connection(database_path) as connection:
        rows = connection.execute("""
            SELECT p.product_id, p.product_name, p.unit_price, i.current_stock
            FROM products AS p
            JOIN inventory AS i ON i.product_id = p.product_id
            WHERE p.is_active = 1
            ORDER BY p.product_name COLLATE NOCASE, p.product_id
        """).fetchall()
    return pd.DataFrame([dict(row) for row in rows],
                        columns=["product_id", "product_name", "unit_price", "current_stock"])


def create_sale(
    items: Iterable[dict[str, object]],
    database_path: Path = DATABASE_PATH,
) -> dict[str, object]:
    """Create a sale and reduce inventory atomically using current DB prices/stock.

    Cart entries intentionally contain only product IDs and quantities. Prices,
    product status, and stock are re-read from SQLite inside the transaction.
    """
    requested: dict[str, int] = {}
    for item in items:
        if not isinstance(item, dict):
            raise SaleOperationError("Sale items must include a product ID and quantity.")
        product_id = item.get("product_id")
        quantity = item.get("quantity")
        if not isinstance(product_id, str) or not product_id.strip():
            raise SaleOperationError("Every sale item needs a valid product ID.")
        if (isinstance(quantity, bool) or not isinstance(quantity, int)
                or quantity <= 0 or quantity > MAX_SQLITE_INTEGER):
            raise SaleOperationError("Sale quantities must be positive whole numbers.")
        clean_id = product_id.strip()
        requested[clean_id] = requested.get(clean_id, 0) + quantity
        if requested[clean_id] > MAX_SQLITE_INTEGER:
            raise SaleOperationError("Combined sale quantity is too large.")
    if not requested:
        raise SaleOperationError("Add at least one product before confirming a sale.")

    with get_connection(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        current_items: list[dict[str, object]] = []
        for product_id, quantity in requested.items():
            row = connection.execute("""
                SELECT p.product_name, p.unit_price, p.is_active, i.current_stock
                FROM products AS p
                JOIN inventory AS i ON i.product_id = p.product_id
                WHERE p.product_id = ?
            """, (product_id,)).fetchone()
            if row is None:
                raise SaleOperationError(f"Product '{product_id}' is no longer available.")
            if not row["is_active"]:
                raise SaleOperationError(f"Product '{product_id}' is inactive and cannot be sold.")
            available = int(row["current_stock"])
            if quantity > available:
                raise SaleOperationError(
                    f"Only {available} units of '{row['product_name']}' are available; "
                    f"the cart requests {quantity}."
                )
            unit_price_paise = price_to_paise(row["unit_price"])
            current_items.append({
                "product_id": product_id,
                "product_name": row["product_name"],
                "quantity": quantity,
                "available_stock": available,
                "unit_price_paise": unit_price_paise,
                "subtotal_paise": unit_price_paise * quantity,
            })
            if current_items[-1]["subtotal_paise"] > MAX_SQLITE_INTEGER:
                raise SaleOperationError("A sale item total is too large to store.")

        total_paise = sum(int(item["subtotal_paise"]) for item in current_items)
        if total_paise > MAX_SQLITE_INTEGER:
            raise SaleOperationError("The sale total is too large to store.")
        sale_cursor = connection.execute(
            "INSERT INTO sales (total_amount_paise) VALUES (?)", (total_paise,)
        )
        sale_id = int(sale_cursor.lastrowid)
        reason = f"Sale #{sale_id}"

        for item in current_items:
            product_id = str(item["product_id"])
            quantity = int(item["quantity"])
            previous_stock = int(item["available_stock"])
            new_stock = previous_stock - quantity
            update = connection.execute("""
                UPDATE inventory
                SET current_stock = ?, updated_at = CURRENT_TIMESTAMP
                WHERE product_id = ? AND current_stock >= ?
            """, (new_stock, product_id, quantity))
            if update.rowcount != 1:
                raise SaleOperationError(
                    f"Stock for '{item['product_name']}' changed while the sale was being saved."
                )
            connection.execute("""
                INSERT INTO sale_items (
                    sale_id, product_id, quantity, unit_price_paise, subtotal_paise
                ) VALUES (?, ?, ?, ?, ?)
            """, (sale_id, product_id, quantity, item["unit_price_paise"],
                  item["subtotal_paise"]))
            connection.execute("""
                INSERT INTO inventory_transactions (
                    product_id, transaction_type, quantity, previous_stock,
                    new_stock, reason
                ) VALUES (?, 'STOCK_OUT', ?, ?, ?, ?)
            """, (product_id, quantity, previous_stock, new_stock, reason))

        return {
            "sale_id": sale_id,
            "total_amount_paise": total_paise,
            "items": current_items,
            "product_count": len(current_items),
            "total_units": sum(int(item["quantity"]) for item in current_items),
        }


def get_sales(
    database_path: Path = DATABASE_PATH,
    search: str = "",
    start_date: str | None = None,
    end_date: str | None = None,
) -> pd.DataFrame:
    """Return recent sales, optionally searched by sale ID or product name/ID."""
    query = """
        SELECT s.sale_id, s.sale_date, s.total_amount_paise, s.created_at,
               COUNT(DISTINCT si.product_id) AS product_count,
               COALESCE(SUM(si.quantity), 0) AS total_units
        FROM sales AS s
        LEFT JOIN sale_items AS si ON si.sale_id = s.sale_id
        WHERE 1 = 1
    """
    parameters: list[object] = []
    clean_search = search.strip()
    if clean_search:
        query += " AND (CAST(s.sale_id AS TEXT) LIKE ? OR EXISTS (" \
                 "SELECT 1 FROM sale_items sx JOIN products px " \
                 "ON px.product_id = sx.product_id WHERE sx.sale_id = s.sale_id " \
                 "AND (px.product_name LIKE ? OR sx.product_id LIKE ?)))"
        pattern = f"%{clean_search}%"
        parameters.extend((pattern, pattern, pattern))
    if start_date:
        query += " AND date(s.sale_date) >= date(?)"
        parameters.append(start_date)
    if end_date:
        query += " AND date(s.sale_date) <= date(?)"
        parameters.append(end_date)
    query += " GROUP BY s.sale_id ORDER BY s.sale_id DESC"
    with get_connection(database_path) as connection:
        rows = connection.execute(query, parameters).fetchall()
    return pd.DataFrame([dict(row) for row in rows], columns=SALE_COLUMNS)


def get_sale_detail(sale_id: int, database_path: Path = DATABASE_PATH) -> dict[str, object] | None:
    """Return a sale header and its item rows, or ``None`` when it does not exist."""
    with get_connection(database_path) as connection:
        sale = connection.execute("""
            SELECT s.sale_id, s.sale_date, s.total_amount_paise, s.created_at,
                   COUNT(DISTINCT si.product_id) AS product_count,
                   COALESCE(SUM(si.quantity), 0) AS total_units
            FROM sales AS s
            LEFT JOIN sale_items AS si ON si.sale_id = s.sale_id
            WHERE s.sale_id = ?
            GROUP BY s.sale_id
        """, (sale_id,)).fetchone()
        if sale is None:
            return None
        rows = connection.execute("""
            SELECT si.sale_item_id, si.sale_id, si.product_id, p.product_name,
                   si.quantity, si.unit_price_paise, si.subtotal_paise
            FROM sale_items AS si
            JOIN products AS p ON p.product_id = si.product_id
            WHERE si.sale_id = ? ORDER BY si.sale_item_id
        """, (sale_id,)).fetchall()
    return {
        "sale": dict(sale),
        "items": pd.DataFrame([dict(row) for row in rows], columns=SALE_ITEM_COLUMNS),
    }
