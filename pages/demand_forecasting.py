"""Streamlit demand forecasting page."""
from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from analytics.sales_analytics import DATA_SOURCES
from config.settings import DATABASE_PATH, PRODUCTS_CSV, SALES_CSV
from database.db import DatabaseError
from forecasting.demand_forecaster import (
    METHODS, ForecastDataError, backtest_demand, forecast_demand, get_demand_products,
    load_daily_demand,
)
from ui.design_system import CHART_BLUE, CHART_GREEN, page_header, style_figure


def render_demand_forecasting(database_error: str | None = None) -> None:
    """Render source, product, method, and horizon controls with forecasts."""
    page_header(
        "Demand Forecasting",
        "Explore historical daily demand and compare it with projected unit sales.",
        "Insights / Forecasting",
    )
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
    st.caption(
        f"{len(history):,} calendar days, from {history.index.min():%d %b %Y} "
        f"to {history.index.max():%d %b %Y}. Demand is measured in units per day."
    )
    try:
        prediction = forecast_demand(history, int(horizon), method, int(window), float(alpha))
    except ValueError as error:
        st.warning(f"This forecast is unavailable: {error}")
        history_frame = history.rename("Units sold").rename_axis("Date").reset_index()
        figure = px.line(history_frame, x="Date", y="Units sold", title="Historical daily demand")
        figure.update_traces(line={"color": CHART_BLUE, "width": 2.5, "shape": "spline"})
        st.plotly_chart(style_figure(figure), width="stretch")
        return

    forecast_total = float(prediction.sum())
    forecast_summary = st.columns(3)
    forecast_summary[0].metric("Forecast units", f"{forecast_total:,.1f}")
    forecast_summary[1].metric("Average per day", f"{prediction.mean():,.2f} units")
    forecast_summary[2].metric("Forecast horizon", f"{len(prediction):,} days")
    history_frame = pd.DataFrame({"Date": history.index, "Units": history.values, "Series": "Historical demand"})
    future_frame = pd.DataFrame({"Date": prediction.index, "Units": prediction.values, "Series": "Forecast"})
    chart_data = pd.concat([history_frame, future_frame], ignore_index=True)
    fig = px.line(chart_data, x="Date", y="Units", color="Series", markers=True,
                  title=f"{chosen_product['product_name']} — daily unit demand",
                  color_discrete_map={"Historical demand": CHART_BLUE, "Forecast": CHART_GREEN})
    # Forecast is visually distinct while retaining the actual forecast values.
    for trace in fig.data:
        if trace.name == "Forecast":
            trace.update(
                line={"color": CHART_GREEN, "dash": "dash", "width": 3, "shape": "spline", "smoothing": 0.8},
                marker={"color": CHART_GREEN, "line": {"color": "#FFFFFF", "width": 1}, "size": 6},
            )
        else:
            trace.update(
                line={"color": CHART_BLUE, "width": 2.5, "shape": "spline", "smoothing": 0.8},
                marker={"color": CHART_BLUE, "line": {"color": "#FFFFFF", "width": 1}, "size": 5},
                fill="tozeroy",
                fillcolor="rgba(57, 120, 232, 0.08)",
            )
    fig.update_layout(xaxis_title="Date", yaxis_title="Units per day", legend_title="",
                      hovermode="x unified")
    fig.update_xaxes(tickformat="%d %b %Y")
    fig.update_yaxes(rangemode="tozero", tickformat=",.1f")
    fig.add_vline(x=prediction.index[0], line_width=1, line_dash="dot", line_color="#9AA3AF")
    fig.add_annotation(x=prediction.index[0], y=1, yref="paper", text="Forecast starts",
                       showarrow=False, xanchor="left", yanchor="bottom", font={"size": 10, "color": "#78808D"})
    st.plotly_chart(style_figure(fig), width="stretch")
    st.caption("Forecast values are model estimates based on the selected history; actual demand can differ.")
    with st.expander("Daily forecast values"):
        daily_forecast = prediction.rename("Forecast units").rename_axis("Date").reset_index()
        daily_forecast["Date"] = pd.to_datetime(daily_forecast["Date"]).dt.strftime("%d %b %Y")
        st.dataframe(daily_forecast, hide_index=True, width="stretch",
                     column_config={"Forecast units": st.column_config.NumberColumn(format="%.2f units")})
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
