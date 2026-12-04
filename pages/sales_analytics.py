"""Streamlit reports for completed SQLite sales."""
from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import streamlit as st

from analytics.sales_analytics import (
    AGGREGATIONS,
    AnalyticsDataError,
    DATA_SOURCES,
    HISTORICAL_SYNTHETIC,
    get_sales_analytics,
    get_sales_date_bounds,
)
from database.db import DatabaseError
from sales.sales_manager import format_rupees


def _comparison_label(comparison: dict[str, int | float | None]) -> str:
    percent = comparison["percent_change"]
    if percent is None:
        return "No sales in previous period"
    return f"{percent:+.1f}% vs previous period"


def render_sales_analytics(database_error: str | None = None) -> None:
    """Render period filters, sales overview, revenue, and product/category results."""
    st.title("Sales Analytics")
    st.write("Review historical examples or completed sales recorded through Sales Management.")
    if database_error:
        st.error(f"The sales database could not be initialized: {database_error}")
        return

    data_source = st.selectbox("Sales data source", DATA_SOURCES, key="analytics_data_source")
    try:
        bounds = get_sales_date_bounds(data_source=data_source)
    except (AnalyticsDataError, DatabaseError) as error:
        st.error(f"Could not read the sales database: {error}")
        return
    today = date.today()
    default_range = bounds or (today - timedelta(days=29), today)
    st.subheader("Date range and trend grouping")
    selectors = st.columns([2, 1])
    selected = selectors[0].date_input("Include sales from these dates", value=default_range,
                                       key="analytics_date_range")
    aggregation = selectors[1].selectbox("Revenue trend grouping", AGGREGATIONS,
                                          key="analytics_revenue_aggregation")
    if not isinstance(selected, tuple) or len(selected) != 2:
        st.info("Choose both a start date and an end date to view analytics.")
        return
    start_date, end_date = selected
    if start_date > end_date:
        st.error("Start date must be on or before end date.")
        return

    try:
        report = get_sales_analytics(start_date, end_date, data_source=data_source,
                                     aggregation=aggregation)
    except (AnalyticsDataError, DatabaseError, ValueError) as error:
        st.error(f"Could not calculate sales analytics: {error}")
        return

    current, previous = report["current"], report["previous"]
    st.caption(
        f"Source: {data_source}. Comparing {start_date:%b %d, %Y}–{end_date:%b %d, %Y} with the previous "
        f"{(end_date - start_date).days + 1} days "
        f"({report['previous_start_date']:%b %d, %Y}–{report['previous_end_date']:%b %d, %Y})."
    )
    metrics = st.columns(4)
    metrics[0].metric("Revenue", format_rupees(int(current["revenue_paise"])),
                      _comparison_label(report["comparison"]["revenue_paise"]))
    metrics[1].metric("Sales", f"{current['sales_count']:,}",
                      _comparison_label(report["comparison"]["sales_count"]))
    metrics[2].metric("Units sold", f"{current['units_sold']:,}",
                      _comparison_label(report["comparison"]["units_sold"]))
    metrics[3].metric("Average sale", format_rupees(int(current["average_sale_paise"])),
                      _comparison_label(report["comparison"]["average_sale_paise"]))

    st.subheader("Revenue trend")
    trend = report["revenue_trend"]
    if trend.empty:
        if data_source == HISTORICAL_SYNTHETIC and bounds is None:
            st.info("The historical synthetic sales CSV is missing or contains no sales.")
        else:
            st.info(f"No sales were found in {data_source} for this date range.")
    else:
        chart_data = trend.copy()
        chart_data["revenue"] = chart_data["revenue_paise"] / 100
        if aggregation == "Weekly":
            st.caption("Weekly buckets use Monday as the week start; only weeks with sales are shown.")
        elif aggregation == "Monthly":
            st.caption("Monthly buckets use calendar months; only months with sales are shown.")
        else:
            st.caption("Daily buckets use calendar days; only days with sales are shown.")
        st.plotly_chart(px.line(chart_data, x="period_label", y="revenue", markers=True,
            labels={"period_label": aggregation, "revenue": "Revenue"},
            title=f"{aggregation} revenue"), use_container_width=True)

    products = report["products"]
    categories = report["categories"]
    product_tab, category_tab = st.tabs(["Product performance", "Category performance"])
    with product_tab:
        st.caption("Product names and categories use the current catalog; saved sale prices remain historical.")
        if products.empty:
            st.info("Product performance will appear when sales are recorded in this period.")
        else:
            ranking_cols = st.columns(2)
            best_sellers = report["best_selling_products"].head(10)
            least_sellers = report["least_selling_products"].head(10)
            with ranking_cols[0]:
                st.markdown("**Best-selling products by units**")
                st.dataframe(best_sellers[["product_name", "units_sold"]].rename(columns={
                    "product_name": "Product", "units_sold": "Units sold"}),
                    hide_index=True, use_container_width=True)
            with ranking_cols[1]:
                st.markdown("**Least-selling products by units**")
                st.dataframe(least_sellers[["product_name", "units_sold"]].rename(columns={
                    "product_name": "Product", "units_sold": "Units sold"}),
                    hide_index=True, use_container_width=True)
                st.caption("Products with zero sales are excluded from this ranking.")

            top = products.sort_values(["revenue_paise", "product_name"]).tail(10).sort_values("revenue_paise")
            chart = top.copy()
            chart["revenue"] = chart["revenue_paise"] / 100
            st.plotly_chart(px.bar(chart, x="revenue", y="product_name", orientation="h",
                labels={"revenue": "Revenue", "product_name": "Product"},
                title="Top 10 products by revenue", color_discrete_sequence=["#397451"]),
                use_container_width=True)
            display = products.rename(columns={"product_id": "Product ID", "product_name": "Product",
                "category": "Category", "units_sold": "Units sold", "revenue_paise": "Revenue (paise)",
                "sales_count": "Sales"}).copy()
            display["Revenue"] = display.pop("Revenue (paise)").map(format_rupees)
            st.dataframe(display[["Product ID", "Product", "Category", "Units sold", "Sales", "Revenue"]],
                         hide_index=True, use_container_width=True)
    with category_tab:
        if categories.empty:
            st.info("Category performance will appear when sales are recorded in this period.")
        else:
            chart = categories.copy()
            chart["revenue"] = chart["revenue_paise"] / 100
            st.plotly_chart(px.bar(chart, x="category", y="revenue",
                labels={"category": "Category", "revenue": "Revenue"},
                title="Revenue by category", color_discrete_sequence=["#397451"]),
                use_container_width=True)
            display = categories.rename(columns={"category": "Category", "units_sold": "Units sold",
                "revenue_paise": "Revenue (paise)", "sales_count": "Sales",
                "product_count": "Products"}).copy()
            display["Revenue"] = display.pop("Revenue (paise)").map(format_rupees)
            st.dataframe(display[["Category", "Products", "Units sold", "Sales", "Revenue"]],
                         hide_index=True, use_container_width=True)

    with st.expander("Period comparison details"):
        rows = []
        for key, label in (("revenue_paise", "Revenue"), ("sales_count", "Sales"),
                           ("units_sold", "Units sold"), ("average_sale_paise", "Average sale")):
            before, now = int(previous[key]), int(current[key])
            change = report["comparison"][key]
            if key in ("revenue_paise", "average_sale_paise"):
                before_text, now_text, change_text = map(format_rupees,
                    (before, now, int(change["absolute_change"])))
            else:
                before_text, now_text, change_text = f"{before:,}", f"{now:,}", f"{int(change['absolute_change']):+,}"
            rows.append({"Measure": label, "Previous period": before_text,
                         "Selected period": now_text, "Change": change_text,
                         "Change (%)": "—" if change["percent_change"] is None else f"{change['percent_change']:+.1f}%"})
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
