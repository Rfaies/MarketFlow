"""SQLite-backed supplier management and product association operations."""
from __future__ import annotations

import re
import sqlite3
import uuid
from pathlib import Path

import pandas as pd

from config.settings import DATABASE_PATH
from database.db import DatabaseError, get_connection


class SupplierInUseError(ValueError):
    """Raised when a supplier linked to products is deleted."""


def initialize_suppliers(database_path: Path = DATABASE_PATH) -> int:
    """Create supplier storage and safely migrate existing product supplier names."""
    imported = 0
    with get_connection(database_path) as connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS suppliers (
            supplier_id TEXT PRIMARY KEY,
            supplier_name TEXT NOT NULL COLLATE NOCASE UNIQUE
                CHECK (length(trim(supplier_name)) > 0),
            contact_person TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '',
            email TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '', is_active INTEGER NOT NULL DEFAULT 1
                CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(products)")}
        if "supplier_id" not in columns:
            connection.execute("ALTER TABLE products ADD COLUMN supplier_id TEXT REFERENCES suppliers(supplier_id) ON DELETE RESTRICT")
        marker = connection.execute("SELECT 1 FROM app_metadata WHERE metadata_key = 'suppliers_migrated'").fetchone()
        if not marker:
            rows = connection.execute("SELECT product_id, supplier, supplier_id FROM products").fetchall()
            for row in rows:
                name = (row["supplier"] or "").strip()
                if not name:
                    continue
                supplier = connection.execute("SELECT supplier_id FROM suppliers WHERE supplier_name = ?", (name,)).fetchone()
                if supplier is None:
                    supplier_id = f"SUP-{uuid.uuid4().hex[:12].upper()}"
                    connection.execute("INSERT INTO suppliers (supplier_id, supplier_name) VALUES (?, ?)", (supplier_id, name))
                    imported += 1
                else:
                    supplier_id = supplier["supplier_id"]
                if not row["supplier_id"]:
                    connection.execute("UPDATE products SET supplier_id = ? WHERE product_id = ?", (supplier_id, row["product_id"]))
            connection.execute("INSERT INTO app_metadata (metadata_key, metadata_value) VALUES ('suppliers_migrated', '1')")
    return imported


def _clean_fields(supplier_name: str, contact_person: str, phone: str, email: str,
                  address: str, notes: str) -> tuple[str, ...]:
    name = supplier_name.strip()
    if not name:
        raise ValueError("Supplier name is required.")
    if len(name) > 150:
        raise ValueError("Supplier name must be 150 characters or fewer.")
    clean_email = email.strip()
    if clean_email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", clean_email):
        raise ValueError("Enter a valid email address or leave it blank.")
    clean_phone = phone.strip()
    digits = sum(character.isdigit() for character in clean_phone)
    if clean_phone and (digits < 5 or len(clean_phone) > 40 or not re.fullmatch(r"[+\d().\-\s]+", clean_phone)):
        raise ValueError("Enter a valid phone number, including its country code if needed.")
    return (name, contact_person.strip(), clean_phone, clean_email,
            address.strip(), notes.strip())


def list_suppliers(database_path: Path = DATABASE_PATH, search: str = "", status: str = "All") -> pd.DataFrame:
    """Return supplier records with linked-product counts and optional filters."""
    query = """SELECT s.*, COUNT(p.product_id) AS product_count FROM suppliers s
        LEFT JOIN products p ON p.supplier_id = s.supplier_id WHERE 1=1"""
    args: list[object] = []
    if search.strip():
        query += " AND s.supplier_name LIKE ?"
        args.append(f"%{search.strip()}%")
    if status in ("Active", "Inactive"):
        query += " AND s.is_active = ?"
        args.append(1 if status == "Active" else 0)
    query += " GROUP BY s.supplier_id ORDER BY s.supplier_name COLLATE NOCASE"
    with get_connection(database_path) as connection:
        rows = connection.execute(query, args).fetchall()
    return pd.DataFrame([dict(row) for row in rows])


def get_supplier(supplier_id: str, database_path: Path = DATABASE_PATH) -> dict[str, object] | None:
    """Return one supplier's saved fields, or ``None`` if it does not exist."""
    with get_connection(database_path) as connection:
        row = connection.execute("SELECT * FROM suppliers WHERE supplier_id=?", (supplier_id,)).fetchone()
    return dict(row) if row else None


def add_supplier(supplier_name: str, contact_person: str = "", phone: str = "", email: str = "",
                 address: str = "", notes: str = "", database_path: Path = DATABASE_PATH) -> str:
    """Validate and save a supplier, returning its generated ID."""
    values = _clean_fields(supplier_name, contact_person, phone, email, address, notes)
    supplier_id = f"SUP-{uuid.uuid4().hex[:12].upper()}"
    try:
        with get_connection(database_path) as connection:
            connection.execute("""INSERT INTO suppliers
                (supplier_id, supplier_name, contact_person, phone, email, address, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?)""", (supplier_id, *values))
    except DatabaseError as error:
        if isinstance(error.__cause__, sqlite3.IntegrityError):
            raise ValueError("A supplier with this name already exists.") from error
        raise
    return supplier_id


def update_supplier(supplier_id: str, supplier_name: str, contact_person: str = "", phone: str = "",
                    email: str = "", address: str = "", notes: str = "",
                    database_path: Path = DATABASE_PATH) -> None:
    """Update a supplier's contact details and linked product name labels."""
    values = _clean_fields(supplier_name, contact_person, phone, email, address, notes)
    try:
        with get_connection(database_path) as connection:
            result = connection.execute("""UPDATE suppliers SET supplier_name=?, contact_person=?, phone=?,
                email=?, address=?, notes=?, updated_at=CURRENT_TIMESTAMP WHERE supplier_id=?""", (*values, supplier_id))
            if not result.rowcount:
                raise ValueError("Supplier was not found.")
            connection.execute("UPDATE products SET supplier=? WHERE supplier_id=?", (values[0], supplier_id))
    except DatabaseError as error:
        if isinstance(error.__cause__, sqlite3.IntegrityError):
            raise ValueError("A supplier with this name already exists.") from error
        raise


def set_supplier_active(supplier_id: str, is_active: bool, database_path: Path = DATABASE_PATH) -> None:
    """Change a supplier's active state without removing product links."""
    with get_connection(database_path) as connection:
        result = connection.execute("UPDATE suppliers SET is_active=?, updated_at=CURRENT_TIMESTAMP WHERE supplier_id=?", (int(is_active), supplier_id))
        if not result.rowcount:
            raise ValueError("Supplier was not found.")


def delete_supplier(supplier_id: str, database_path: Path = DATABASE_PATH) -> None:
    """Delete an unlinked supplier; linked suppliers must be deactivated."""
    with get_connection(database_path) as connection:
        if connection.execute("SELECT 1 FROM products WHERE supplier_id=?", (supplier_id,)).fetchone():
            raise SupplierInUseError("This supplier is associated with products. Deactivate it to keep those links.")
        result = connection.execute("DELETE FROM suppliers WHERE supplier_id=?", (supplier_id,))
        if not result.rowcount:
            raise ValueError("Supplier was not found.")


def assign_supplier(product_id: str, supplier_id: str | None, database_path: Path = DATABASE_PATH) -> None:
    """Assign an active supplier; passing None keeps the existing required supplier label intact."""
    if supplier_id is None:
        raise ValueError("Products require a supplier under the current catalog rules.")
    with get_connection(database_path) as connection:
        row = connection.execute("SELECT supplier_name, is_active FROM suppliers WHERE supplier_id=?", (supplier_id,)).fetchone()
        if row is None or not row["is_active"]:
            raise ValueError("Choose an active supplier.")
        result = connection.execute("UPDATE products SET supplier_id=?, supplier=?, updated_at=CURRENT_TIMESTAMP WHERE product_id=?",
                                    (supplier_id, row["supplier_name"], product_id))
        if not result.rowcount:
            raise ValueError(f"Product '{product_id}' was not found.")


def get_products_by_supplier(supplier_id: str, database_path: Path = DATABASE_PATH) -> pd.DataFrame:
    """Return products linked to a supplier, including current stock details."""
    with get_connection(database_path) as connection:
        rows = connection.execute("""SELECT p.product_id, p.product_name, p.category, p.unit_price,
                i.current_stock, p.reorder_level, p.is_active FROM products p
            LEFT JOIN inventory i ON i.product_id=p.product_id WHERE p.supplier_id=?
            ORDER BY p.product_name COLLATE NOCASE""", (supplier_id,)).fetchall()
    return pd.DataFrame([dict(row) for row in rows])
