"""MarketFlow application startup, navigation, and dashboard."""

from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import streamlit as st

from analytics.sales_analytics import AGGREGATIONS, DATA_SOURCES, get_sales_analytics, get_sales_date_bounds
from database.db import DatabaseError, initialize_database
from inventory.inventory_manager import initialize_inventory, inventory_summary
from pages.demand_forecasting import render_demand_forecasting
from pages.inventory_management import render_inventory_management
from pages.product_management import render_product_management
from pages.restocking_recommendations import render_restocking_recommendations
from pages.sales_analytics import render_sales_analytics
from pages.sales_management import render_sales_management
from pages.supplier_management import render_supplier_management
from sales.sales_manager import format_rupees, initialize_sales
from suppliers.supplier_manager import initialize_suppliers
from ui.design_system import (
    CHART_BLUE, CHART_COLORS, CHART_GREEN, page_header, style_figure,
    style_revenue_line, apply_design_system,
)

st.set_page_config(page_title="MarketFlow", page_icon="📦", layout="wide")
apply_design_system()

st.sidebar.markdown(
    '<div class="mf-brand"><span class="mf-brand-mark">MF</span>'
    '<div><div class="mf-brand-name">MarketFlow</div>'
    '<div class="mf-brand-caption">STORE OPERATIONS</div></div></div>',
    unsafe_allow_html=True,
)

try:
    initialize_database()
    initialize_suppliers()
    initialize_inventory()
    initialize_sales()
    database_error = None
except DatabaseError as error:
    database_error = str(error)

def _render_dashboard() -> None:
    """Render a sales overview from one selected source and live stock levels."""
    page_header("Dashboard", "Review sales performance and current inventory at a glance.", "Overview")
    source_col, range_col, aggregation_col = st.columns([1.25, 2, 1])
    data_source = source_col.selectbox("Sales data source", DATA_SOURCES, key="dashboard_data_source")
    try:
        bounds = get_sales_date_bounds(data_source=data_source)
    except (ValueError, OSError, pd.errors.ParserError, DatabaseError) as error:
        st.error(f"Could not read {data_source}: {error}")
        bounds = None
    today = date.today()
    default_range = bounds or (today - timedelta(days=29), today)
    selected_dates = range_col.date_input("Sales date range", value=default_range, key="dashboard_date_range")
    aggregation = aggregation_col.selectbox("Trend interval", AGGREGATIONS, key="dashboard_aggregation")
    if not isinstance(selected_dates, tuple) or len(selected_dates) != 2:
        st.info("Choose both a start date and an end date to view the dashboard sales summary.")
        return
    start_date, end_date = selected_dates
    if start_date > end_date:
        st.error("Start date must be on or before end date.")
        return
    try:
        report = get_sales_analytics(start_date, end_date, data_source=data_source, aggregation=aggregation)
    except (ValueError, OSError, pd.errors.ParserError, DatabaseError) as error:
        st.error(f"Could not calculate the sales overview: {error}")
        return

    current = report["current"]
    st.caption(
        f"Sales figures use {data_source} for {start_date:%b %d, %Y} to {end_date:%b %d, %Y}. "
        "Inventory figures use live SQLite stock."
    )
    sales_metrics = st.columns(4)
    sales_metrics[0].metric("Total revenue", format_rupees(int(current["revenue_paise"])))
    sales_metrics[1].metric("Recorded sales", f"{current['sales_count']:,}")
    sales_metrics[2].metric("Units sold", f"{current['units_sold']:,}")
    sales_metrics[3].metric("Average sale value", format_rupees(int(current["average_sale_paise"])))

    st.subheader("Inventory overview")
    try:
        stock = inventory_summary()
    except DatabaseError as error:
        st.error(f"Could not load the live inventory overview: {error}")
    else:
        stock_metrics = st.columns(4)
        stock_metrics[0].metric("Units in stock", f"{stock['total_units']:,}")
        stock_metrics[1].metric("Healthy stock", f"{stock['healthy_stock']:,}")
        stock_metrics[2].metric("Low stock", f"{stock['low_stock']:,}")
        stock_metrics[3].metric("Out of stock", f"{stock['out_of_stock']:,}")

    trend = report["revenue_trend"]
    categories = report["categories"]
    if trend.empty:
        st.info(f"No sales were found in {data_source} for the selected date range.")
    else:
        chart_data = trend.copy()
        chart_data["revenue"] = chart_data["revenue_paise"] / 100
        chart_data["Series"] = "Selected period"
        chart_frames = [chart_data]
        if report["previous"]["sales_count"] > 0:
            previous_report = get_sales_analytics(
                report["previous_start_date"], report["previous_end_date"],
                data_source=data_source, aggregation=aggregation,
            )
            previous_trend = previous_report["revenue_trend"].copy()
            if not previous_trend.empty:
                previous_trend["revenue"] = previous_trend["revenue_paise"] / 100
                previous_trend["Series"] = "Previous period"
                chart_frames.append(previous_trend)
        chart_data = pd.concat(chart_frames, ignore_index=True).sort_values("period_start")
        st.subheader("Revenue over time")
        chart_labels = {"period_start": "Date", "revenue": "Revenue (₹)", "sales_count": "Sales"}
        figure = px.line(
            chart_data, x="period_start", y="revenue", color="Series", markers=True,
            hover_data={"sales_count": True}, labels=chart_labels,
            color_discrete_map={"Selected period": CHART_BLUE, "Previous period": CHART_GREEN},
        )
        figure.update_traces(hovertemplate="%{x|%d %b %Y}<br>%{fullData.name}: ₹%{y:,.2f}<br>Sales: %{customdata[0]}<extra></extra>")
        figure.update_xaxes(tickformat="%d %b", tickangle=0, nticks=8)
        figure.update_yaxes(tickprefix="₹", tickformat=",.2f", title="Revenue")
        figure.update_layout(showlegend=len(chart_frames) > 1, legend_title_text="")
        st.plotly_chart(style_revenue_line(figure), width="stretch")
        if aggregation == "Weekly":
            st.caption("Weeks start on Monday; only weeks with sales are shown.")
        elif aggregation == "Monthly":
            st.caption("Calendar months are used; only months with sales are shown.")

    product_column, category_column = st.columns(2)
    with product_column:
        st.subheader("Top products by units")
        best_sellers = report["best_selling_products"].head(8).sort_values("units_sold")
        if best_sellers.empty:
            st.info("Product performance will appear when sales are recorded in this period.")
        else:
            figure = px.bar(best_sellers, x="units_sold", y="product_name", orientation="h",
                            labels={"units_sold": "Units sold", "product_name": "Product"},
                            color_discrete_sequence=[CHART_BLUE])
            figure.update_layout(showlegend=False, yaxis={"categoryorder": "total ascending"})
            figure.update_traces(hovertemplate="%{y}<br>Units sold: %{x:,}<extra></extra>")
            st.plotly_chart(style_figure(figure, 340), width="stretch")
    with category_column:
        st.subheader("Sales mix by category")
        if categories.empty:
            st.info("Category performance will appear when sales are recorded in this period.")
        else:
            category_chart = categories.loc[categories["revenue_paise"] > 0].copy()
            category_chart["revenue"] = category_chart["revenue_paise"] / 100
            if len(category_chart) > 1:
                figure = px.pie(category_chart, values="revenue", names="category", hole=.68,
                                color_discrete_sequence=list(CHART_COLORS),
                                hover_data={"units_sold": True}, labels={"revenue": "Revenue (₹)"})
                figure.update_traces(textinfo="none", hovertemplate="%{label}<br>Revenue: ₹%{value:,.2f}<br>Share: %{percent}<extra></extra>")
                figure.update_traces(marker={"line": {"color": "#FFFFFF", "width": 1}})
                figure.update_layout(showlegend=True, legend={"orientation": "h", "y": -.08, "x": 0},
                                     margin={"l": 12, "r": 12, "t": 16, "b": 40})
                styled = style_figure(figure, 340)
                styled.update_layout(legend={"orientation": "h", "yanchor": "bottom", "y": -0.1, "x": 0})
                st.plotly_chart(styled, width="stretch")
                category_display = category_chart.sort_values("revenue_paise", ascending=False)
                st.caption("Revenue share for the selected source and date range.")
                st.dataframe(category_display.assign(Revenue=category_display["revenue_paise"].map(format_rupees))[
                    ["category", "units_sold", "Revenue"]].rename(columns={"category": "Category", "units_sold": "Units"}),
                    hide_index=True, width="stretch")
            else:
                st.info("Category contribution appears when sales include multiple categories.")


def _render_product_management() -> None:
    render_product_management(database_error)


def _render_inventory_management() -> None:
    render_inventory_management(database_error)


def _render_sales_management() -> None:
    render_sales_management(database_error)


def _render_supplier_management() -> None:
    render_supplier_management(database_error)


def _render_sales_analytics() -> None:
    render_sales_analytics(database_error)


def _render_demand_forecasting() -> None:
    render_demand_forecasting(database_error)


def _render_restocking_recommendations() -> None:
    render_restocking_recommendations(database_error)


pages = {
    "Overview": [
        st.Page(_render_dashboard, title="Dashboard", icon=":material/dashboard:", default=True),
    ],
    "Operations": [
        st.Page(_render_product_management, title="Product Management", icon=":material/inventory_2:"),
        st.Page(_render_inventory_management, title="Inventory Management", icon=":material/warehouse:"),
        st.Page(_render_sales_management, title="Sales Management", icon=":material/point_of_sale:"),
        st.Page(_render_supplier_management, title="Supplier Management", icon=":material/local_shipping:"),
    ],
    "Insights": [
        st.Page(_render_sales_analytics, title="Sales Analytics", icon=":material/analytics:"),
        st.Page(_render_demand_forecasting, title="Demand Forecasting", icon=":material/trending_up:"),
        st.Page(_render_restocking_recommendations, title="Restocking Recommendations", icon=":material/restart_alt:"),
    ],
}

current_page = st.navigation(pages, position="sidebar")
current_page.run()
