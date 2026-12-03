"""SQLite connection, schema, and one-time CSV import helpers."""

from __future__ import annotations

import csv
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from config.settings import DATABASE_PATH, PRODUCTS_CSV


class DatabaseError(RuntimeError):
    """Raised when a MarketFlow database operation fails."""


class ProductImportError(DatabaseError):
    """Raised when the synthetic products CSV is missing required data."""


@contextmanager
def get_connection(database_path: Path = DATABASE_PATH) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection, commit on success, roll back on error, then close."""
    connection: sqlite3.Connection | None = None
    try:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        yield connection
        connection.commit()
    except sqlite3.Error as error:
        if connection is not None:
            connection.rollback()
        raise DatabaseError(f"Database operation failed: {error}") from error
    except Exception:
        if connection is not None:
            connection.rollback()
        raise
    finally:
        if connection is not None:
            connection.close()


def create_tables(database_path: Path = DATABASE_PATH) -> None:
    """Create the product and import-metadata tables if they do not exist."""
    with get_connection(database_path) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS products (
                product_id TEXT PRIMARY KEY,
                product_name TEXT NOT NULL CHECK (length(trim(product_name)) > 0),
                category TEXT NOT NULL CHECK (length(trim(category)) > 0),
                supplier TEXT NOT NULL CHECK (length(trim(supplier)) > 0),
                unit_price REAL NOT NULL CHECK (unit_price > 0),
                initial_stock INTEGER NOT NULL CHECK (initial_stock >= 0),
                reorder_level INTEGER NOT NULL CHECK (reorder_level >= 0),
                is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS app_metadata (
                metadata_key TEXT PRIMARY KEY,
                metadata_value TEXT NOT NULL
            )
        """)


def initialize_database(
    database_path: Path = DATABASE_PATH,
    products_csv: Path = PRODUCTS_CSV,
) -> int:
    """Create tables and import product CSV once; return the number imported.

    An import marker prevents deleted or edited database records from being
    restored from the CSV on later application starts.
    """
    create_tables(database_path)
    if not products_csv.exists():
        return 0

    try:
        with products_csv.open("r", newline="", encoding="utf-8-sig") as csv_file:
            reader = csv.DictReader(csv_file)
            required = {
                "product_id", "product_name", "category", "supplier", "unit_price",
                "initial_stock", "reorder_level",
            }
            if reader.fieldnames is None or not required.issubset(reader.fieldnames):
                raise ProductImportError(
                    "products.csv is missing one or more required product columns."
                )
            rows = list(reader)
    except (OSError, csv.Error) as error:
        raise ProductImportError(f"Could not read the products CSV: {error}") from error

    imported = 0
    try:
        with get_connection(database_path) as connection:
            marker = connection.execute(
                "SELECT metadata_value FROM app_metadata WHERE metadata_key = ?",
                ("products_csv_imported",),
            ).fetchone()
            if marker is not None:
                return 0

            # Validate every row before writing anything, so malformed CSVs do
            # not leave a partly imported catalog.
            normalized: list[tuple[str, str, str, str, float, int, int]] = []
            seen_ids: set[str] = set()
            for line_number, row in enumerate(rows, start=2):
                try:
                    product_id = row["product_id"].strip()
                    product_name = row["product_name"].strip()
                    category = row["category"].strip()
                    supplier = row["supplier"].strip()
                    unit_price = float(row["unit_price"])
                    initial_stock = int(row["initial_stock"])
                    reorder_level = int(row["reorder_level"])
                except (AttributeError, TypeError, ValueError) as error:
                    raise ProductImportError(
                        f"Invalid product data on CSV line {line_number}: {error}"
                    ) from error
                if (not product_id or not product_name or not category or not supplier
                        or unit_price <= 0 or initial_stock < 0 or reorder_level < 0):
                    raise ProductImportError(f"Invalid product values on CSV line {line_number}.")
                if product_id in seen_ids:
                    raise ProductImportError(f"Duplicate product ID '{product_id}' in the CSV.")
                seen_ids.add(product_id)
                normalized.append((product_id, product_name, category, supplier,
                                   unit_price, initial_stock, reorder_level))

            already_has_products = connection.execute(
                "SELECT EXISTS (SELECT 1 FROM products)"
            ).fetchone()[0]
            if not already_has_products:
                connection.executemany("""
                    INSERT INTO products (
                        product_id, product_name, category, supplier, unit_price,
                        initial_stock, reorder_level
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """, normalized)
                imported = len(normalized)
            connection.execute(
                "INSERT INTO app_metadata (metadata_key, metadata_value) VALUES (?, ?)",
                ("products_csv_imported", "1"),
            )
    except sqlite3.IntegrityError as error:
        raise ProductImportError(f"Could not import products: {error}") from error
    return imported
