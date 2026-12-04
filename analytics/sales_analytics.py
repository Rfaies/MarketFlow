"""Read-only analytics for synthetic examples and recorded SQLite sales."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

import pandas as pd

from config.settings import DATABASE_PATH, PRODUCTS_CSV, SALES_CSV
from database.db import get_connection

HISTORICAL_SYNTHETIC = "Historical Synthetic Data"
RECORDED_STORE = "Recorded Store Sales"
DATA_SOURCES = (HISTORICAL_SYNTHETIC, RECORDED_STORE)
AGGREGATIONS = ("Daily", "Weekly", "Monthly")

HEADER_COLUMNS = ["sale_key", "sale_date", "revenue_paise"]
ITEM_COLUMNS = ["sale_key", "product_id", "product_name", "category", "quantity", "subtotal_paise"]


class AnalyticsDataError(ValueError):
    """Raised when an analytics source cannot be read or normalized."""


def _as_date(value: date | str, field: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{field} must be a valid date in YYYY-MM-DD format.") from error


def _empty_source() -> tuple[pd.DataFrame, pd.DataFrame]:
    return pd.DataFrame(columns=HEADER_COLUMNS), pd.DataFrame(columns=ITEM_COLUMNS)


def _csv_money_to_paise(value: object) -> int:
    """Convert a saved CSV rupee amount to integer paise without float math."""
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as error:
        raise AnalyticsDataError(f"Synthetic sales CSV contains an invalid total amount: {value!r}.") from error
    if not amount.is_finite() or amount < 0:
        raise AnalyticsDataError("Synthetic sales CSV totals must be finite and non-negative.")
    return int(amount * 100)


def _load_synthetic_source(
    sales_csv: Path = SALES_CSV,
    products_csv: Path = PRODUCTS_CSV,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read existing CSVs only; this never generates or writes synthetic data."""
    if not sales_csv.exists():
        return _empty_source()
    required = {"sale_id", "sale_date", "product_id", "product_name", "quantity_sold", "total_amount"}
    try:
        sales = pd.read_csv(sales_csv, dtype={
            "sale_id": "string", "sale_date": "string", "product_id": "string",
            "product_name": "string", "quantity_sold": "string", "total_amount": "string",
        })
    except pd.errors.EmptyDataError:
        return _empty_source()
    except (OSError, UnicodeError, pd.errors.ParserError) as error:
        raise AnalyticsDataError(f"Could not read the historical synthetic sales CSV: {error}") from error
    if not required.issubset(sales.columns):
        missing = ", ".join(sorted(required.difference(sales.columns)))
        raise AnalyticsDataError(f"Synthetic sales CSV is missing required columns: {missing}.")
    if sales.empty:
        return _empty_source()

    try:
        sales["sale_date"] = pd.to_datetime(sales["sale_date"], errors="raise").dt.strftime("%Y-%m-%d")
        sales["quantity"] = pd.to_numeric(sales["quantity_sold"], errors="raise")
        if (sales["quantity"] <= 0).any() or (sales["quantity"] % 1 != 0).any():
            raise ValueError("quantities must be positive whole numbers")
        sales["quantity"] = sales["quantity"].astype("int64")
        if sales[["sale_id", "product_id", "product_name"]].isna().any().any():
            raise ValueError("sale and product identifiers/names cannot be blank")
        sales["subtotal_paise"] = sales["total_amount"].map(_csv_money_to_paise)
    except (TypeError, ValueError, pd.errors.OutOfBoundsDatetime) as error:
        if isinstance(error, AnalyticsDataError):
            raise
        raise AnalyticsDataError(f"Synthetic sales CSV contains invalid sales data: {error}") from error

    sales["sale_key"] = sales["sale_id"].astype(str) + "\x1f" + sales["sale_date"].astype(str)
    headers = (sales.groupby(["sale_key", "sale_date"], as_index=False)
               .agg(revenue_paise=("subtotal_paise", "sum")))
    try:
        headers["sale_date"] = pd.to_datetime(headers["sale_date"]).dt.date
    except (TypeError, ValueError) as error:
        raise AnalyticsDataError("Synthetic sales CSV contains an invalid sale date.") from error

    sales["category"] = "Uncategorized"
    if products_csv.exists():
        try:
            catalog = pd.read_csv(products_csv, usecols=["product_id", "category"], dtype="string")
            catalog = catalog.dropna(subset=["product_id"]).drop_duplicates("product_id")
            sales = sales.drop(columns="category").merge(catalog, on="product_id", how="left")
            sales["category"] = sales["category"].fillna("Uncategorized").replace("", "Uncategorized")
        except (OSError, UnicodeError, ValueError, pd.errors.ParserError) as error:
            if isinstance(error, AnalyticsDataError):
                raise
            # Product categories are supplemental to the required sales file.
            sales["category"] = "Uncategorized"
    items = sales[["sale_key", "product_id", "product_name", "category", "quantity", "subtotal_paise"]].copy()
    return headers[HEADER_COLUMNS], items[ITEM_COLUMNS]


def get_sales_date_bounds(
    database_path: Path = DATABASE_PATH,
    data_source: str = RECORDED_STORE,
    sales_csv: Path = SALES_CSV,
    products_csv: Path = PRODUCTS_CSV,
) -> tuple[date, date] | None:
    """Return the first and last date in the selected source, or None if empty."""
    if data_source == HISTORICAL_SYNTHETIC:
        headers, _ = _load_synthetic_source(sales_csv, products_csv)
        if headers.empty:
            return None
        return min(headers["sale_date"]), max(headers["sale_date"])
    if data_source != RECORDED_STORE:
        raise ValueError(f"Unknown sales data source: {data_source}.")
    with get_connection(database_path) as connection:
        row = connection.execute("SELECT MIN(date(sale_date)), MAX(date(sale_date)) FROM sales").fetchone()
    if row[0] is None:
        return None
    return date.fromisoformat(row[0]), date.fromisoformat(row[1])


def _load_recorded_source(
    database_path: Path, end_exclusive: date, previous_start: date
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load selected and comparison periods from saved transactions only."""
    with get_connection(database_path) as connection:
        sale_rows = connection.execute("""SELECT sale_id AS sale_key, sale_date,
                total_amount_paise AS revenue_paise FROM sales
            WHERE sale_date >= ? AND sale_date < ?""",
            (previous_start.isoformat(), end_exclusive.isoformat())).fetchall()
        item_rows = connection.execute("""SELECT si.sale_id AS sale_key, p.product_id,
                p.product_name, p.category, si.quantity, si.subtotal_paise
            FROM sale_items si JOIN sales s ON s.sale_id=si.sale_id
            JOIN products p ON p.product_id=si.product_id
            WHERE s.sale_date >= ? AND s.sale_date < ?""",
            (previous_start.isoformat(), end_exclusive.isoformat())).fetchall()
    headers = pd.DataFrame([dict(row) for row in sale_rows], columns=HEADER_COLUMNS)
    items = pd.DataFrame([dict(row) for row in item_rows], columns=ITEM_COLUMNS)
    if not headers.empty:
        headers["sale_date"] = pd.to_datetime(headers["sale_date"]).dt.date
    return headers, items


def _period_summary(headers: pd.DataFrame, items: pd.DataFrame) -> dict[str, int | float]:
    count = int(headers["sale_key"].nunique()) if not headers.empty else 0
    revenue = int(headers["revenue_paise"].sum()) if not headers.empty else 0
    units = int(items["quantity"].sum()) if not items.empty else 0
    return {"sales_count": count, "revenue_paise": revenue, "units_sold": units,
            "average_sale_paise": round(revenue / count) if count else 0}


def _change(current: int, previous: int) -> dict[str, int | float | None]:
    absolute = current - previous
    percent = round(absolute / previous * 100, 2) if previous else (0.0 if current == 0 else None)
    return {"absolute_change": absolute, "percent_change": percent}


def _period_data(
    headers: pd.DataFrame, items: pd.DataFrame, start: date, end_exclusive: date
) -> tuple[pd.DataFrame, pd.DataFrame]:
    mask = headers["sale_date"].map(lambda value: start <= value < end_exclusive) if not headers.empty else pd.Series(dtype=bool)
    period_headers = headers.loc[mask].copy()
    keys = set(period_headers["sale_key"])
    period_items = items.loc[items["sale_key"].isin(keys)].copy() if not items.empty else items.copy()
    return period_headers, period_items


def _aggregate_revenue(daily: pd.DataFrame, aggregation: str) -> pd.DataFrame:
    """Roll up only dates with saved sales; weeks start on Monday."""
    if aggregation not in AGGREGATIONS:
        raise ValueError(f"Aggregation must be one of: {', '.join(AGGREGATIONS)}.")
    columns = ["period_start", "period_label", "revenue_paise", "sales_count"]
    if daily.empty:
        return pd.DataFrame(columns=columns)
    result = daily.copy()
    dates = pd.to_datetime(result["sale_date"])
    if aggregation == "Daily":
        result["period_start"] = dates.dt.date
        result["period_label"] = dates.dt.strftime("%b %d, %Y")
    elif aggregation == "Weekly":
        starts = dates - pd.to_timedelta(dates.dt.day_of_week, unit="D")
        result["period_start"] = starts.dt.date
        result["period_label"] = "Week of " + starts.dt.strftime("%b %d, %Y")
    else:
        starts = dates.dt.to_period("M").dt.to_timestamp()
        result["period_start"] = starts.dt.date
        result["period_label"] = starts.dt.strftime("%B %Y")
    rolled = (result.groupby(["period_start", "period_label"], as_index=False)
              .agg(revenue_paise=("revenue_paise", "sum"), sales_count=("sales_count", "sum")))
    return rolled[columns].sort_values("period_start").reset_index(drop=True)


def _calculate_report(
    headers: pd.DataFrame,
    items: pd.DataFrame,
    start: date,
    end: date,
    aggregation: str,
    data_source: str,
) -> dict[str, object]:
    day_count = (end - start).days + 1
    end_exclusive = end + timedelta(days=1)
    previous_end = start
    previous_start = start - timedelta(days=day_count)
    current_headers, current_items = _period_data(headers, items, start, end_exclusive)
    previous_headers, previous_items = _period_data(headers, items, previous_start, previous_end)
    current = _period_summary(current_headers, current_items)
    previous = _period_summary(previous_headers, previous_items)
    comparison = {key: _change(int(current[key]), int(previous[key]))
                  for key in ("revenue_paise", "sales_count", "units_sold", "average_sale_paise")}

    if current_headers.empty:
        daily = pd.DataFrame(columns=["sale_date", "revenue_paise", "sales_count"])
    else:
        daily = (current_headers.groupby("sale_date", as_index=False)
                 .agg(revenue_paise=("revenue_paise", "sum"), sales_count=("sale_key", "nunique"))
                 .sort_values("sale_date").reset_index(drop=True))
    daily["sale_date"] = daily["sale_date"].map(lambda value: value.isoformat())

    if current_items.empty:
        products = pd.DataFrame(columns=["product_id", "product_name", "category", "units_sold", "revenue_paise", "sales_count"])
        categories = pd.DataFrame(columns=["category", "units_sold", "revenue_paise", "sales_count", "product_count"])
    else:
        products = (current_items.groupby(["product_id", "product_name", "category"], as_index=False)
                    .agg(units_sold=("quantity", "sum"), revenue_paise=("subtotal_paise", "sum"),
                         sales_count=("sale_key", "nunique"))
                    .sort_values(["units_sold", "product_name"], ascending=[False, True]).reset_index(drop=True))
        categories = (current_items.groupby("category", as_index=False)
                      .agg(units_sold=("quantity", "sum"), revenue_paise=("subtotal_paise", "sum"),
                           sales_count=("sale_key", "nunique"), product_count=("product_id", "nunique"))
                      .sort_values(["revenue_paise", "category"], ascending=[False, True]).reset_index(drop=True))
    best_sellers = products.sort_values(
        ["units_sold", "product_name"], ascending=[False, True]
    ).reset_index(drop=True)
    least_sellers = products.loc[products["units_sold"] > 0].sort_values(
        ["units_sold", "product_name"], ascending=[True, True]
    ).reset_index(drop=True)

    return {
        "start_date": start, "end_date": end,
        "previous_start_date": previous_start,
        "previous_end_date": previous_end - timedelta(days=1),
        "data_source": data_source,
        "aggregation": aggregation,
        "current": current, "previous": previous, "comparison": comparison,
        "daily_revenue": daily,
        "revenue_trend": _aggregate_revenue(daily, aggregation),
        "products": products,
        "best_selling_products": best_sellers,
        "least_selling_products": least_sellers,
        "categories": categories,
    }


def get_sales_analytics(
    start_date: date | str,
    end_date: date | str,
    database_path: Path = DATABASE_PATH,
    data_source: str = RECORDED_STORE,
    aggregation: str = "Daily",
    sales_csv: Path = SALES_CSV,
    products_csv: Path = PRODUCTS_CSV,
) -> dict[str, object]:
    """Return overview, comparison, trend, and breakdowns for exactly one source.

    Date boundaries are inclusive. The previous period has equal length and
    ends the day before the selected period. Weekly buckets start Monday.
    Synthetic CSV rupee totals are converted to paise from their saved totals;
    recorded revenue uses saved sale headers and line-item subtotals.
    """
    start = _as_date(start_date, "Start date")
    end = _as_date(end_date, "End date")
    if start > end:
        raise ValueError("Start date must be on or before end date.")
    if aggregation not in AGGREGATIONS:
        raise ValueError(f"Aggregation must be one of: {', '.join(AGGREGATIONS)}.")
    day_count = (end - start).days + 1
    previous_start = start - timedelta(days=day_count)
    end_exclusive = end + timedelta(days=1)

    if data_source == HISTORICAL_SYNTHETIC:
        headers, items = _load_synthetic_source(sales_csv, products_csv)
        range_start = previous_start
        headers = headers.loc[headers["sale_date"].map(lambda value: range_start <= value < end_exclusive)] if not headers.empty else headers
    elif data_source == RECORDED_STORE:
        headers, items = _load_recorded_source(database_path, end_exclusive, previous_start)
    else:
        raise ValueError(f"Unknown sales data source: {data_source}.")
    return _calculate_report(headers, items, start, end, aggregation, data_source)
