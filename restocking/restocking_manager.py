"""Read-only restocking recommendations from stock levels and forecasts."""
from __future__ import annotations

import math
from collections.abc import Mapping

import numpy as np
import pandas as pd


RECOMMENDATION_COLUMNS = [
    "product_id", "product_name", "category", "supplier", "current_stock",
    "reorder_level", "forecast_demand", "forecast_status", "target_stock",
    "suggested_quantity", "status",
]


def calculate_restock_recommendations(
    inventory: pd.DataFrame,
    forecast_totals: Mapping[str, float | None],
) -> pd.DataFrame:
    """Calculate a target quantity per active product without changing stock.

    The saved reorder level is treated as a buffer in addition to predicted
    demand over the chosen planning horizon. The suggested quantity
    is the non-negative gap between that target and current stock. If a
    product has no usable forecast, the reorder level alone is used as the
    target and the forecast field stays missing. Inventory inputs are expected from
    ``inventory.get_inventory(active_only=True)``.
    """
    required = {"product_id", "product_name", "category", "supplier", "current_stock", "reorder_level"}
    missing = required - set(inventory.columns)
    if missing:
        raise ValueError(f"Inventory data is missing required columns: {', '.join(sorted(missing))}.")

    rows: list[dict[str, object]] = []
    for product in inventory.to_dict("records"):
        product_id = str(product["product_id"])
        current_stock = _whole_nonnegative(product["current_stock"], "Current stock", product_id)
        reorder_level = _whole_nonnegative(product["reorder_level"], "Reorder level", product_id)
        raw_forecast = forecast_totals.get(product_id)
        if raw_forecast is None or pd.isna(raw_forecast):
            forecast_demand: float | None = None
            forecast_status = "Unavailable"
            target_stock = reorder_level
        else:
            try:
                forecast_demand = float(raw_forecast)
            except (TypeError, ValueError) as error:
                raise ValueError(f"Forecast demand for product '{product_id}' must be numeric.") from error
            if not np.isfinite(forecast_demand) or forecast_demand < 0:
                raise ValueError(f"Forecast demand for product '{product_id}' must be finite and non-negative.")
            forecast_status = "Available"
            target_stock = reorder_level + math.ceil(forecast_demand)

        quantity = max(0, target_stock - current_stock)
        if current_stock == 0:
            status = "Out of stock"
        elif quantity:
            status = "Below reorder level" if current_stock <= reorder_level else "Demand risk"
        else:
            status = "Stock sufficient"
        rows.append({
            "product_id": product_id,
            "product_name": product["product_name"],
            "category": product["category"],
            "supplier": product["supplier"],
            "current_stock": current_stock,
            "reorder_level": reorder_level,
            "forecast_demand": forecast_demand,
            "forecast_status": forecast_status,
            "target_stock": target_stock,
            "suggested_quantity": quantity,
            "status": status,
        })
    return pd.DataFrame(rows, columns=RECOMMENDATION_COLUMNS)


def _whole_nonnegative(value: object, label: str, product_id: str) -> int:
    if isinstance(value, (bool, np.bool_)):
        raise ValueError(f"{label} for product '{product_id}' must be a whole number of non-negative units.")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{label} for product '{product_id}' must be a whole number of units.") from error
    if not np.isfinite(parsed) or parsed < 0 or not parsed.is_integer():
        raise ValueError(f"{label} for product '{product_id}' must be a whole number of non-negative units.")
    return int(parsed)
