"""Streamlit demand forecasting page."""
from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from analytics.sales_analytics import DATA_SOURCES, HISTORICAL_SYNTHETIC, RECORDED_STORE
from config.settings import DATABASE_PATH, PRODUCTS_CSV, SALES_CSV
from database.db import DatabaseError
from forecasting.demand_forecaster import (
    METHODS, ForecastDataError, backtest_demand, forecast_demand, get_demand_products,
    load_daily_demand,
)


def render_demand_forecasting(database_error: str | None = None) -> None:
    st.title("Demand Forecasting")
    st.caption("Daily unit demand forecasts based on the selected sales history.")
    if database_error:
        st.error(f"Database is unavailable: {database_error}")
        return

    source = st.selectbox("Sales data source", DATA_SOURCES, key="forecast_source")
    try:
        panel = load_daily_demand(source, DATABASE_PATH, SALES_CSV, PRODUCTS_CSV)
        products = get_demand_products(source, DATABASE_PATH, PRODUCTS_CSV)
    except (ForecastDataError, DatabaseError, OSError, ValueError) as error:
        st.error(f"Could not prepare demand history: {error}")
        return
    if panel.empty:
        st.info(f"No sales are available in {source}. Choose another source or record sales first.")
        return
    if products.empty:
        st.info(f"No products are available in {source}.")
        return

    left, right = st.columns(2)
    chosen_product = left.selectbox(
        "Product", products.to_dict("records"),
        format_func=lambda product: f"{product['product_name']} ({product['product_id']})",
        key="forecast_product",
    )
    method = right.selectbox("Forecast method", METHODS, key="forecast_method")
    control_a, control_b = st.columns(2)
    horizon = control_a.selectbox("Forecast horizon", (7, 14, 30), format_func=lambda days: f"{days} days")
    window, alpha = 7, 0.3
    if method in ("Moving Average", "Weighted Moving Average"):
        window = control_b.number_input("Historical window (days)", min_value=1, max_value=90, value=7, step=1)
    else:
        alpha = control_b.slider("Smoothing alpha", min_value=0.05, max_value=0.95, value=0.3, step=0.05,
                                 help="Larger alpha gives more weight to the latest day.")

    selected = panel.loc[panel["product_id"] == chosen_product["product_id"]].sort_values("sale_date")
    history = selected.set_index("sale_date")["demand"].astype(float)
    st.subheader("Historical demand")
    st.write(f"{len(history):,} calendar days, from {history.index.min():%d %b %Y} to {history.index.max():%d %b %Y}.")
    try:
        prediction = forecast_demand(history, int(horizon), method, int(window), float(alpha))
    except ValueError as error:
        st.warning(f"This forecast is unavailable: {error}")
        st.line_chart(history.rename("Units sold"))
        return

    forecast_total = float(prediction.sum())
    st.metric("Forecast units over horizon", f"{forecast_total:,.1f}")
    history_frame = pd.DataFrame({"Date": history.index, "Units": history.values, "Series": "Historical demand"})
    future_frame = pd.DataFrame({"Date": prediction.index, "Units": prediction.values, "Series": "Forecast"})
    chart_data = pd.concat([history_frame, future_frame], ignore_index=True)
    fig = px.line(chart_data, x="Date", y="Units", color="Series", markers=True,
                  title=f"{chosen_product['product_name']} — daily unit demand",
                  color_discrete_map={"Historical demand": "#397451", "Forecast": "#e69f00"})
    fig.update_layout(xaxis_title="Date", yaxis_title="Units", legend_title="")
    st.plotly_chart(fig, use_container_width=True)
    st.caption(_method_explanation(method, int(window), float(alpha)))

    st.subheader("Chronological backtest")
    try:
        metrics = backtest_demand(history, method, int(window), float(alpha))
    except ValueError as error:
        st.info(f"Backtest unavailable: {error}")
        return
    if metrics["mae"] is None:
        st.info(str(metrics["message"]))
    else:
        metric_cols = st.columns(2)
        metric_cols[0].metric("MAE (units/day)", f"{metrics['mae']:,.2f}")
        metric_cols[1].metric("RMSE (units/day)", f"{metrics['rmse']:,.2f}")
        st.caption(f"Rolling one-day forecasts: training data ends {metrics['train_end']:%d %b %Y}; "
                   f"evaluation covers {metrics['test_start']:%d %b}–{metrics['test_end']:%d %b %Y}.")


def _method_explanation(method: str, window: int, alpha: float) -> str:
    if method == "Moving Average":
        return f"Moving Average uses the mean of the latest {window} days and carries that level across the forecast."
    if method == "Weighted Moving Average":
        return (f"Weighted Moving Average uses the latest {window} days with linearly increasing weights; "
                "weights are normalized to sum to 1, so recent days count more.")
    return f"Simple Exponential Smoothing updates the demand level with alpha {alpha:.2f}; each future day uses the final level."
