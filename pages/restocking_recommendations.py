"""Read-only Streamlit view of forecast-based reorder suggestions."""
from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from analytics.sales_analytics import DATA_SOURCES
from config.settings import DATABASE_PATH, PRODUCTS_CSV, SALES_CSV
from database.db import DatabaseError
from forecasting.demand_forecaster import METHODS, ForecastDataError, forecast_demand, load_daily_demand
from inventory.inventory_manager import get_inventory
from restocking.restocking_manager import calculate_restock_recommendations
from ui.design_system import CHART_BLUE, CHART_TEAL, page_header, style_figure


def render_restocking_recommendations(database_error: str | None = None) -> None:
    """Render read-only recommendations for active products."""
    page_header(
        "Restocking Recommendations",
        "Review forecast-based reorder suggestions alongside current stock and saved reorder levels.",
        "Insights / Restocking",
    )
    st.caption("Recommendations are informational and never change inventory or create purchase orders.")
    if database_error:
        st.error(f"Database is unavailable: {database_error}")
        return

    left, middle, right = st.columns(3)
    source = left.selectbox("Demand data source", DATA_SOURCES, key="restock_source")
    method = middle.selectbox("Forecast method", METHODS, key="restock_method")
    horizon = right.selectbox("Planning horizon", (7, 14, 30), format_func=lambda days: f"{days} days",
                              key="restock_horizon")
    window, alpha = 7, 0.3
    if method in ("Moving Average", "Weighted Moving Average"):
        window = st.number_input("Historical window (days)", min_value=1, max_value=90, value=7, step=1,
                                 key="restock_window")
    else:
        alpha = st.slider("Smoothing alpha", min_value=0.05, max_value=0.95, value=0.3, step=0.05,
                          key="restock_alpha")

    try:
        inventory = get_inventory(DATABASE_PATH, active_only=True)
        demand_panel = load_daily_demand(source, DATABASE_PATH, SALES_CSV, PRODUCTS_CSV)
    except (DatabaseError, ForecastDataError, OSError, ValueError) as error:
        st.error(f"Could not prepare restocking recommendations: {error}")
        return

    if inventory.empty:
        st.info("There are no active products to review.")
        return
    if demand_panel.empty:
        st.info(f"{source} has no sales history. Recommendations will use each product's saved reorder level only.")

    forecast_totals: dict[str, float | None] = {}
    forecast_errors: dict[str, str] = {}
    for product_id, group in demand_panel.groupby("product_id", sort=False):
        history = group.sort_values("sale_date").set_index("sale_date")["demand"].astype(float)
        try:
            future = forecast_demand(history, int(horizon), method, int(window), float(alpha))
            forecast_totals[str(product_id)] = float(future.sum())
        except ValueError as error:
            forecast_totals[str(product_id)] = None
            forecast_errors[str(product_id)] = str(error)

    try:
        recommendations = calculate_restock_recommendations(inventory, forecast_totals)
    except ValueError as error:
        st.error(f"Could not calculate recommendations: {error}")
        return

    missing_history = ~recommendations["product_id"].isin(forecast_totals)
    recommendations.loc[missing_history, "forecast_demand"] = pd.NA
    recommendations.loc[missing_history, "forecast_status"] = "Unavailable (no history)"
    if forecast_errors:
        st.warning(f"A forecast could not be calculated for {len(forecast_errors)} product(s). Their saved reorder levels are used.")
        with st.expander("Forecast details"):
            for product_id, message in forecast_errors.items():
                st.write(f"{product_id}: {message}")

    needs_restock = recommendations[recommendations["suggested_quantity"] > 0]
    out_of_stock_count = int((recommendations["current_stock"] == 0).sum())
    metrics = st.columns(3)
    metrics[0].metric("Active products", f"{len(recommendations):,}")
    metrics[1].metric("Products to review", f"{len(needs_restock):,}")
    metrics[2].metric("Out of stock", f"{out_of_stock_count:,}")

    st.subheader("Suggested reorder quantities")
    display = recommendations.sort_values(
        ["suggested_quantity", "current_stock", "product_name"], ascending=[False, True, True]
    )
    chart_rows = display.loc[display["suggested_quantity"] > 0].head(12).sort_values("suggested_quantity")
    if not chart_rows.empty:
        st.markdown("#### Current stock and target")
        chart_data = chart_rows.melt(
            id_vars=["product_name"], value_vars=["current_stock", "target_stock"],
            var_name="Stock measure", value_name="Units",
        )
        chart_data["Stock measure"] = chart_data["Stock measure"].map(
            {"current_stock": "Current stock", "target_stock": "Target stock"}
        )
        figure = px.bar(chart_data, x="Units", y="product_name", color="Stock measure", barmode="group",
                        orientation="h", color_discrete_map={"Current stock": CHART_BLUE, "Target stock": CHART_TEAL},
                        labels={"product_name": "Product", "Units": "Units"})
        figure.update_layout(legend_title_text="", yaxis={"categoryorder": "total ascending"})
        figure.update_traces(hovertemplate="%{y}<br>%{fullData.name}: %{x:,} units<extra></extra>")
        st.plotly_chart(style_figure(figure, max(300, 38 * len(chart_rows))), width="stretch")
        st.caption("Products shown are those with a positive suggested reorder quantity.")
    st.dataframe(display, width="stretch", hide_index=True,
                 column_config={
                     "forecast_demand": st.column_config.NumberColumn("Forecast demand", format="%.1f units"),
                     "forecast_status": st.column_config.TextColumn("Forecast status"),
                     "suggested_quantity": st.column_config.NumberColumn("Suggested quantity", format="%d units"),
                     "target_stock": st.column_config.NumberColumn("Target stock", format="%d units"),
                 })
    st.caption(
        f"Target stock = saved reorder level + forecast demand over {horizon} days. "
        "Suggested quantity = max(0, target stock − current stock). Forecasts are daily unit forecasts; no stock is changed."
    )

    if needs_restock.empty:
        st.success("No active products currently need a suggested reorder.")
