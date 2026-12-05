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
from ui.design_system import (
    CHART_BLUE, CHART_CORAL, CHART_GREEN, CHART_TEAL, page_header,
    style_figure, style_revenue_line,
)


def _comparison_label(comparison: dict[str, int | float | None]) -> str:
    percent = comparison["percent_change"]
    if percent is None:
        return "No sales in previous period"
    return f"{percent:+.1f}% vs previous period"


def render_sales_analytics(database_error: str | None = None) -> None:
    """Render period filters, sales overview, revenue, and product/category results."""
    page_header(
        "Sales Analytics",
        "Compare sales periods, review product and category performance, and explore revenue trends.",
        "Insights / Analytics",
    )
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
        chart_data["Series"] = "Selected period"
        chart_frames = [chart_data]
        if previous["sales_count"] > 0:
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
        if aggregation == "Weekly":
            st.caption("Weeks start on Monday; only weeks with sales are shown.")
        elif aggregation == "Monthly":
            st.caption("Calendar months are used; only months with sales are shown.")
        else:
            st.caption("Daily buckets use calendar days; only days with sales are shown.")
        chart_labels = {"period_start": "Date", "revenue": "Revenue (₹)", "sales_count": "Sales"}
        figure = px.line(
            chart_data, x="period_start", y="revenue", color="Series", markers=True,
            hover_data={"sales_count": True}, labels=chart_labels,
            title=f"{aggregation} revenue",
            color_discrete_map={"Selected period": CHART_BLUE, "Previous period": CHART_GREEN},
        )
        figure.update_traces(hovertemplate="%{x|%d %b %Y}<br>%{fullData.name}: ₹%{y:,.2f}<br>Sales: %{customdata[0]}<extra></extra>")
        figure.update_xaxes(tickformat="%d %b" if aggregation != "Monthly" else "%b %Y",
                            tickangle=0, nticks=8)
        figure.update_yaxes(tickprefix="₹", tickformat=",.2f")
        figure.update_yaxes(title="Revenue")
        figure.update_layout(showlegend=len(chart_frames) > 1, legend_title_text="")
        st.plotly_chart(style_revenue_line(figure), width="stretch")

    products = report["products"]
    categories = report["categories"]
    product_tab, category_tab = st.tabs(["Product performance", "Category performance"])
    with product_tab:
        st.caption("Product names and categories use the current catalog; saved sale prices remain historical.")
        if products.empty:
            st.info("Product performance will appear when sales are recorded in this period.")
        else:
            best_sellers = report["best_selling_products"].head(10)
            least_sellers = report["least_selling_products"].head(10)
            st.caption("Product names and categories use the current catalog; saved sale prices remain historical.")

            charts = st.columns(2)
            with charts[0]:
                best_chart = best_sellers.head(10).sort_values("units_sold")
                figure = px.bar(best_chart, x="units_sold", y="product_name", orientation="h",
                    labels={"units_sold": "Units sold", "product_name": "Product"},
                    title="Best-selling by units", color_discrete_sequence=[CHART_BLUE])
                figure.update_layout(showlegend=False, yaxis={"categoryorder": "total ascending"})
                figure.update_traces(hovertemplate="%{y}<br>Units sold: %{x:,}<extra></extra>")
                st.plotly_chart(style_figure(figure, 340), width="stretch")
            with charts[1]:
                least_chart = least_sellers.head(10).sort_values("units_sold", ascending=False)
                figure = px.bar(least_chart, x="units_sold", y="product_name", orientation="h",
                    labels={"units_sold": "Units sold", "product_name": "Product"},
                    title="Least-selling by units", color_discrete_sequence=[CHART_CORAL])
                figure.update_layout(showlegend=False, yaxis={"categoryorder": "total descending"})
                figure.update_traces(marker_line_color="#FFFFFF", marker_line_width=1,
                                     hovertemplate="%{y}<br>Units sold: %{x:,}<extra></extra>")
                st.plotly_chart(style_figure(figure, 340), width="stretch")
            st.caption("The least-selling ranking excludes products with zero sales.")

            top = products.sort_values(["revenue_paise", "product_name"]).tail(10).sort_values("revenue_paise")
            chart = top.copy()
            chart["revenue"] = chart["revenue_paise"] / 100
            figure = px.bar(chart, x="revenue", y="product_name", orientation="h",
                labels={"revenue": "Revenue", "product_name": "Product"},
                title="Top 10 products by revenue", color_discrete_sequence=[CHART_BLUE])
            figure.update_xaxes(tickprefix="₹", tickformat=",.2f")
            figure.update_traces(hovertemplate="%{y}<br>Revenue: ₹%{x:,.2f}<extra></extra>")
            st.plotly_chart(style_figure(figure), width="stretch")
            with st.expander("Product sales details"):
                display = products.rename(columns={"product_id": "Product ID", "product_name": "Product",
                    "category": "Category", "units_sold": "Units sold", "revenue_paise": "Revenue (paise)",
                    "sales_count": "Sales"}).copy()
                display["Revenue"] = display.pop("Revenue (paise)").map(format_rupees)
                st.dataframe(display[["Product ID", "Product", "Category", "Units sold", "Sales", "Revenue"]],
                             hide_index=True, width="stretch")
    with category_tab:
        if categories.empty:
            st.info("Category performance will appear when sales are recorded in this period.")
        else:
            chart = categories.copy()
            chart["revenue"] = chart["revenue_paise"] / 100
            chart = chart.sort_values("revenue")
            figure = px.bar(chart, x="revenue", y="category", orientation="h",
                hover_data={"units_sold": True},
                labels={"category": "Category", "revenue": "Revenue", "units_sold": "Units sold"},
                title="Revenue by category", color_discrete_sequence=[CHART_TEAL])
            figure.update_xaxes(tickprefix="₹", tickformat=",.2f")
            figure.update_traces(hovertemplate="%{y}<br>Revenue: ₹%{x:,.2f}<br>Units sold: %{customdata[0]}<extra></extra>")
            st.plotly_chart(style_figure(figure), width="stretch")
            display = categories.rename(columns={"category": "Category", "units_sold": "Units sold",
                "revenue_paise": "Revenue (paise)", "sales_count": "Sales",
                "product_count": "Products"}).copy()
            display["Revenue"] = display.pop("Revenue (paise)").map(format_rupees)
            st.dataframe(display[["Category", "Products", "Units sold", "Sales", "Revenue"]],
                         hide_index=True, width="stretch")

    st.subheader("Period comparison")
    rows = []
    for key, label in (("revenue_paise", "Revenue"), ("sales_count", "Sales"),
                       ("units_sold", "Units sold"), ("average_sale_paise", "Average sale")):
        before, now = int(previous[key]), int(current[key])
        change = report["comparison"][key]
        if key in ("revenue_paise", "average_sale_paise"):
            before_text, now_text = format_rupees(before), format_rupees(now)
            absolute = int(change["absolute_change"])
            amount = format_rupees(abs(absolute))
            change_text = f"{'+' if absolute > 0 else '-' if absolute < 0 else ''}{amount}"
        else:
            before_text, now_text = f"{before:,}", f"{now:,}"
            change_text = f"{int(change['absolute_change']):+,}"
        rows.append({"Measure": label, "Previous period": before_text,
                     "Selected period": now_text, "Change": change_text,
                     "Change (%)": "Not defined" if change["percent_change"] is None
                     else f"{change['percent_change']:+.1f}%"})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
