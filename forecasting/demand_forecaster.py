"""Read-only demand preparation and simple, explainable forecasting methods."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from analytics.sales_analytics import HISTORICAL_SYNTHETIC, RECORDED_STORE
from config.settings import DATABASE_PATH, PRODUCTS_CSV, SALES_CSV
from database.db import get_connection

METHODS = ("Moving Average", "Weighted Moving Average", "Simple Exponential Smoothing")
DEMAND_COLUMNS = ["sale_date", "product_id", "product_name", "demand"]


class ForecastDataError(ValueError):
    """Raised when source demand cannot safely be interpreted."""


def get_demand_products(
    data_source: str,
    database_path: Path = DATABASE_PATH,
    products_csv: Path = PRODUCTS_CSV,
) -> pd.DataFrame:
    """Load product labels from the selected source's own catalog."""
    if data_source == HISTORICAL_SYNTHETIC:
        try:
            products = pd.read_csv(products_csv, dtype={"product_id": "string", "product_name": "string"})
        except (OSError, pd.errors.ParserError) as error:
            raise ForecastDataError(f"Could not read the synthetic product catalog: {error}") from error
        required = {"product_id", "product_name"}
        if not required.issubset(products.columns):
            raise ForecastDataError("Synthetic products CSV is missing product_id or product_name.")
        return products[["product_id", "product_name"]].dropna().drop_duplicates("product_id").reset_index(drop=True)
    if data_source == RECORDED_STORE:
        with get_connection(database_path) as connection:
            rows = connection.execute(
                "SELECT product_id, product_name FROM products ORDER BY product_name COLLATE NOCASE, product_id"
            ).fetchall()
        return pd.DataFrame([dict(row) for row in rows], columns=["product_id", "product_name"])
    raise ValueError(f"Unknown demand data source: {data_source}.")


def load_daily_demand(
    data_source: str,
    database_path: Path = DATABASE_PATH,
    sales_csv: Path = SALES_CSV,
    products_csv: Path = PRODUCTS_CSV,
) -> pd.DataFrame:
    """Return a continuous daily demand panel for exactly one source.

    Duplicate product/date rows are summed. Dates with no sales between the
    source's first and last sale dates are filled with zero demand. CSV
    quantities represent units and its rupee price fields are intentionally
    unused; SQLite quantities likewise represent units. Revenue is irrelevant
    to demand forecasting.
    """
    if data_source == HISTORICAL_SYNTHETIC:
        try:
            raw = pd.read_csv(sales_csv, dtype={"product_id": "string", "quantity_sold": "string"})
        except (OSError, pd.errors.ParserError) as error:
            raise ForecastDataError(f"Could not read synthetic sales: {error}") from error
        required = {"sale_date", "product_id", "quantity_sold"}
        if not required.issubset(raw.columns):
            raise ForecastDataError("Synthetic sales CSV is missing sale_date, product_id, or quantity_sold.")
        if raw.empty:
            return pd.DataFrame(columns=DEMAND_COLUMNS)
        names = get_demand_products(data_source, database_path, products_csv).set_index("product_id")["product_name"]
        raw["product_name"] = raw["product_id"].map(names)
    elif data_source == RECORDED_STORE:
        with get_connection(database_path) as connection:
            rows = connection.execute("""
                SELECT date(s.sale_date) AS sale_date, si.product_id, p.product_name,
                       si.quantity AS demand
                FROM sales AS s
                JOIN sale_items AS si ON si.sale_id = s.sale_id
                JOIN products AS p ON p.product_id = si.product_id
                ORDER BY date(s.sale_date), si.product_id
            """).fetchall()
        raw = pd.DataFrame([dict(row) for row in rows], columns=DEMAND_COLUMNS)
        if raw.empty:
            return pd.DataFrame(columns=DEMAND_COLUMNS)
    else:
        raise ValueError(f"Unknown demand data source: {data_source}.")

    parsed_dates = pd.to_datetime(raw["sale_date"], errors="coerce")
    if parsed_dates.isna().any():
        raise ForecastDataError("Sales contain a missing or invalid date; fix the source before forecasting.")
    raw["sale_date"] = parsed_dates.dt.normalize()
    if raw["product_id"].isna().any() or raw["product_id"].astype(str).str.strip().eq("").any():
        raise ForecastDataError("Sales contain a missing product ID.")
    quantities = pd.to_numeric(raw["quantity_sold"] if "quantity_sold" in raw else raw["demand"], errors="coerce")
    if quantities.isna().any() or not np.isfinite(quantities.to_numpy(dtype=float)).all():
        raise ForecastDataError("Sales contain a missing or invalid quantity.")
    if (quantities < 0).any():
        raise ForecastDataError("Sales quantities cannot be negative.")
    if (quantities % 1 != 0).any():
        raise ForecastDataError("Sales quantities must be whole units.")
    raw["demand"] = quantities.astype("int64")
    raw["product_id"] = raw["product_id"].astype(str)
    if "product_name" not in raw:
        raw["product_name"] = "Unknown product"
    raw["product_name"] = raw["product_name"].fillna("Unknown product")
    grouped = raw.groupby(["sale_date", "product_id", "product_name"], as_index=False)["demand"].sum()
    all_dates = pd.date_range(grouped["sale_date"].min(), grouped["sale_date"].max(), freq="D")
    product_rows = grouped[["product_id", "product_name"]].drop_duplicates("product_id")
    panel = pd.MultiIndex.from_product(
        [all_dates, product_rows["product_id"].tolist()], names=["sale_date", "product_id"]
    ).to_frame(index=False)
    panel = panel.merge(product_rows, on="product_id", how="left").merge(
        grouped, on=["sale_date", "product_id", "product_name"], how="left"
    )
    panel["demand"] = panel["demand"].fillna(0).astype("int64")
    return panel[DEMAND_COLUMNS].sort_values(["product_id", "sale_date"]).reset_index(drop=True)


def _values(series: pd.Series | list[float] | tuple[float, ...]) -> np.ndarray:
    values = np.asarray(series, dtype=float).reshape(-1)
    if not len(values):
        raise ValueError("At least one historical demand observation is required.")
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("Historical demand must contain only finite, non-negative values.")
    return values


def moving_average(history: pd.Series | list[float], horizon: int, window: int = 7) -> np.ndarray:
    """Repeat the mean of the most recent ``window`` daily observations."""
    values = _values(history)
    _validate_horizon(horizon)
    if window < 1 or len(values) < window:
        raise ValueError(f"Moving Average needs at least {window} historical days.")
    return np.full(horizon, values[-window:].mean(), dtype=float)


def weighted_moving_average(
    history: pd.Series | list[float], horizon: int, window: int = 7,
    weights: list[float] | tuple[float, ...] | None = None,
) -> np.ndarray:
    """Repeat a weighted average; default weights rise linearly toward recent days.

    Supplied weights are ordered oldest to newest, must be non-negative, and
    must sum to one. The default weights are normalized to sum to one.
    """
    values = _values(history)
    _validate_horizon(horizon)
    if window < 1 or len(values) < window:
        raise ValueError(f"Weighted Moving Average needs at least {window} historical days.")
    normalized = np.asarray(weights if weights is not None else np.arange(1, window + 1), dtype=float)
    if len(normalized) != window or not np.isfinite(normalized).all() or (normalized < 0).any():
        raise ValueError("Weights must be finite, non-negative, and match the selected window.")
    if normalized.sum() <= 0:
        raise ValueError("At least one weight must be positive.")
    if weights is not None and not np.isclose(normalized.sum(), 1.0):
        raise ValueError("Supplied weights must sum to 1.")
    normalized = normalized / normalized.sum()
    return np.full(horizon, np.dot(values[-window:], normalized), dtype=float)


def simple_exponential_smoothing(
    history: pd.Series | list[float], horizon: int, alpha: float = 0.3
) -> np.ndarray:
    """Forecast each future day from the final exponentially smoothed level."""
    values = _values(history)
    _validate_horizon(horizon)
    if not 0 < alpha < 1:
        raise ValueError("Alpha must be greater than 0 and less than 1.")
    level = values[0]
    for actual in values[1:]:
        level = alpha * actual + (1 - alpha) * level
    return np.full(horizon, max(float(level), 0.0), dtype=float)


def _validate_horizon(horizon: int) -> None:
    if not isinstance(horizon, (int, np.integer)) or horizon < 1:
        raise ValueError("Forecast horizon must be a positive whole number of days.")


def forecast_demand(
    history: pd.Series,
    horizon: int,
    method: str = "Moving Average",
    window: int = 7,
    alpha: float = 0.3,
) -> pd.Series:
    """Return future daily predictions indexed immediately after dated history."""
    values = _values(history)
    if not isinstance(history.index, pd.DatetimeIndex) or history.index.empty:
        raise ValueError("Historical demand must use a non-empty DatetimeIndex.")
    if not history.index.is_monotonic_increasing:
        raise ValueError("Historical demand dates must be in chronological order.")
    if method == "Moving Average":
        predictions = moving_average(values, horizon, window)
    elif method == "Weighted Moving Average":
        predictions = weighted_moving_average(values, horizon, window)
    elif method == "Simple Exponential Smoothing":
        predictions = simple_exponential_smoothing(values, horizon, alpha)
    else:
        raise ValueError(f"Unknown forecasting method: {method}.")
    start = history.index[-1].normalize() + pd.Timedelta(days=1)
    return pd.Series(predictions, index=pd.date_range(start, periods=horizon, freq="D"), name="forecast_demand")


def backtest_demand(
    history: pd.Series,
    method: str = "Moving Average",
    window: int = 7,
    alpha: float = 0.3,
    test_size: int = 7,
) -> dict[str, object]:
    """Evaluate later dates by rolling one-step forecasts using only prior days."""
    result: dict[str, object] = {"mae": None, "rmse": None, "evaluations": 0, "message": ""}
    if not isinstance(history.index, pd.DatetimeIndex) or not history.index.is_monotonic_increasing:
        raise ValueError("Backtesting requires chronologically sorted, dated history.")
    values = _values(history)
    if not isinstance(test_size, int) or test_size < 1:
        raise ValueError("Test size must be a positive whole number of days.")
    test_size = min(test_size, max(1, len(values) // 3))
    first_test = len(values) - test_size
    min_train = window if method in ("Moving Average", "Weighted Moving Average") else 1
    if method not in METHODS:
        raise ValueError(f"Unknown forecasting method: {method}.")
    if first_test < min_train:
        result["message"] = f"Not enough earlier observations to backtest {method}."
        return result
    predictions: list[float] = []
    actuals: list[float] = []
    for position in range(first_test, len(values)):
        train = values[:position]
        if method == "Moving Average":
            prediction = moving_average(train, 1, window)[0]
        elif method == "Weighted Moving Average":
            prediction = weighted_moving_average(train, 1, window)[0]
        else:
            prediction = simple_exponential_smoothing(train, 1, alpha)[0]
        predictions.append(float(prediction))
        actuals.append(float(values[position]))
    errors = np.asarray(predictions) - np.asarray(actuals)
    result.update({"mae": float(np.abs(errors).mean()), "rmse": float(np.sqrt(np.square(errors).mean())),
                   "evaluations": len(errors), "train_end": history.index[first_test - 1],
                   "test_start": history.index[first_test], "test_end": history.index[-1], "message": ""})
    return result
