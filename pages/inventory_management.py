"""Streamlit interface for current stock and inventory movements."""

from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import streamlit as st

from database.db import DatabaseError
from inventory.inventory_manager import (
    InventoryOperationError,
    get_inventory,
    get_low_stock_products,
    get_out_of_stock_products,
    get_transaction_history,
    inventory_summary,
    stock_in,
    stock_out,
)
from ui.design_system import CHART_AMBER, CHART_CORAL, CHART_GREEN, page_header, style_figure


def _show_product_table(products: pd.DataFrame, show_status: bool = False) -> None:
    """Show inventory rows with readable column names and prices omitted."""
    if products.empty:
        st.info("No products in this stock group.")
        return
    display = products.rename(columns={
        "product_id": "Product ID", "product_name": "Product", "category": "Category",
        "supplier": "Supplier", "current_stock": "Current stock",
        "reorder_level": "Reorder level", "is_active": "Active", "updated_at": "Last updated",
    }).copy()
    if show_status and "Active" in display:
        display["Active"] = display["Active"].map({1: "Active", 0: "Inactive"})
    st.dataframe(display, hide_index=True, width="stretch")


def render_inventory_management(database_error: str | None = None) -> None:
    """Render the inventory overview, stock operations, and transaction history."""
    page_header(
        "Inventory Management",
        "Monitor current quantities, stock health, and movement history.",
        "Operations / Inventory",
    )
    st.caption("Confirmed stock movements are recorded in SQLite with their history.")
    if database_error:
        st.error(f"The inventory database could not be initialized: {database_error}")
        return

    try:
        summary = inventory_summary()
        inventory = get_inventory()
        active_inventory = get_inventory(active_only=True)
    except DatabaseError as error:
        st.error(f"Could not read inventory: {error}")
        return

    overview_tab, stock_in_tab, stock_out_tab, history_tab = st.tabs([
        "Inventory Overview", "Stock In", "Stock Out", "Inventory History",
    ])

    with overview_tab:
        metrics = st.columns(4)
        metrics[0].metric("Active products", summary["total_products"])
        metrics[1].metric("Units in stock", f"{summary['total_units']:,}")
        metrics[2].metric("Low-stock products", summary["low_stock"])
        metrics[3].metric("Out-of-stock products", summary["out_of_stock"])

        stock_groups = pd.DataFrame({
            "Stock status": ["Healthy", "Low stock", "Out of stock"],
            "Products": [summary["healthy_stock"], summary["low_stock"], summary["out_of_stock"]],
        })
        if int(stock_groups["Products"].sum()) > 0:
            st.markdown("#### Active stock status")
            figure = px.bar(stock_groups, x="Products", y="Stock status", orientation="h",
                            color="Stock status", color_discrete_map={
                                "Healthy": CHART_GREEN, "Low stock": CHART_AMBER, "Out of stock": CHART_CORAL,
                            })
            figure.update_layout(showlegend=False, yaxis={"categoryorder": "array", "categoryarray": ["Healthy", "Low stock", "Out of stock"]})
            figure.update_traces(hovertemplate="%{y}: %{x:,} products<extra></extra>")
            st.plotly_chart(style_figure(figure, 190), width="stretch")

        st.subheader("Current stock")
        if inventory.empty:
            st.info("There are no products in the inventory yet.")
        else:
            overview = inventory.copy()
            overview["stock_status"] = overview.apply(
                lambda row: "Out of stock" if row["current_stock"] == 0
                else "Low stock" if row["current_stock"] <= row["reorder_level"]
                else "Healthy", axis=1,
            )
            overview = overview.rename(columns={"stock_status": "Stock status"})
            _show_product_table(overview, show_status=True)

        low_stock, out_of_stock = st.columns(2)
        with low_stock:
            st.subheader("Low stock")
            st.caption("Active products with more than zero units and at or below their reorder level.")
            try:
                _show_product_table(get_low_stock_products())
            except DatabaseError as error:
                st.error(f"Could not load low-stock products: {error}")
        with out_of_stock:
            st.subheader("Out of stock")
            st.caption("Active products with zero units available.")
            try:
                _show_product_table(get_out_of_stock_products())
            except DatabaseError as error:
                st.error(f"Could not load out-of-stock products: {error}")

        st.caption(f"Healthy active products: {summary['healthy_stock']}")

    with stock_in_tab:
        st.subheader("Record received stock")
        if active_inventory.empty:
            st.info("There are no active products available for a stock-in operation.")
        else:
            product_ids = active_inventory["product_id"].tolist()
            selected_id = st.selectbox(
                "Product", product_ids,
                format_func=lambda value: _product_label(active_inventory, value),
                key="stock_in_product",
            )
            current = int(active_inventory.loc[
                active_inventory.product_id == selected_id, "current_stock"
            ].iloc[0])
            quantity = st.number_input("Quantity received", min_value=1, value=1, step=1,
                                       key="stock_in_quantity")
            reason = st.text_input("Reason or reference (optional)", key="stock_in_reason")
            st.write(f"Review: **{current} + {int(quantity)} = {current + int(quantity)} units**")
            confirm = st.checkbox("Confirm this stock addition", key="confirm_stock_in")
            if st.button("Add stock", type="primary", disabled=not confirm, key="submit_stock_in"):
                try:
                    result = stock_in(selected_id, int(quantity), reason)
                except (InventoryOperationError, DatabaseError) as error:
                    st.error(f"Stock was not added: {error}")
                else:
                    st.success(
                        f"Added {result['quantity']} units. Stock changed from "
                        f"{result['previous_stock']} to {result['new_stock']}."
                    )
                    st.rerun()

    with stock_out_tab:
        st.subheader("Record removed stock")
        if active_inventory.empty:
            st.info("There are no active products available for a stock-out operation.")
        else:
            product_ids = active_inventory["product_id"].tolist()
            selected_id = st.selectbox(
                "Product", product_ids,
                format_func=lambda value: _product_label(active_inventory, value),
                key="stock_out_product",
            )
            current = int(active_inventory.loc[
                active_inventory.product_id == selected_id, "current_stock"
            ].iloc[0])
            quantity = st.number_input("Quantity removed", min_value=1, value=1, step=1,
                                       key="stock_out_quantity")
            reason = st.text_input("Reason", key="stock_out_reason")
            if int(quantity) <= current:
                st.write(f"Review: **{current} − {int(quantity)} = {current - int(quantity)} units**")
            else:
                st.warning(f"Only {current} units are available. This operation cannot be completed.")
            confirm = st.checkbox("Confirm this stock removal", key="confirm_stock_out")
            cannot_remove = int(quantity) > current or not reason.strip()
            if st.button(
                "Remove stock", type="primary", disabled=not confirm or cannot_remove,
                key="submit_stock_out",
            ):
                try:
                    result = stock_out(selected_id, int(quantity), reason)
                except (InventoryOperationError, DatabaseError) as error:
                    st.error(f"Stock was not removed: {error}")
                else:
                    st.success(
                        f"Removed {result['quantity']} units. Stock changed from "
                        f"{result['previous_stock']} to {result['new_stock']}."
                    )
                    st.rerun()

    with history_tab:
        st.subheader("Inventory transaction history")
        history_filters = st.columns([2, 1, 2])
        product_options = ["All products"]
        if not inventory.empty:
            product_options.extend(inventory["product_id"].tolist())
        history_product = history_filters[0].selectbox(
            "Product", product_options,
            format_func=lambda value: _product_label(inventory, value)
            if value != "All products" else value,
            key="history_product_filter",
        )
        history_type = history_filters[1].selectbox(
            "Movement type", ["All types", "STOCK_IN", "STOCK_OUT"],
            key="history_type_filter",
        )
        selected_dates = history_filters[2].date_input(
            "Date range", value=(date.today() - timedelta(days=30), date.today()),
            key="history_date_filter",
        )
        has_date_range = isinstance(selected_dates, tuple) and len(selected_dates) == 2
        start_date = selected_dates[0].isoformat() if has_date_range and selected_dates[0] else None
        end_date = selected_dates[1].isoformat() if has_date_range and selected_dates[1] else None
        try:
            history = get_transaction_history(
                product_id=history_product,
                transaction_type=history_type,
                start_date=start_date,
                end_date=end_date,
            )
        except DatabaseError as error:
            st.error(f"Could not load transaction history: {error}")
        else:
            if history.empty:
                st.info("No inventory transactions match these filters.")
            else:
                display = history.rename(columns={
                    "transaction_id": "Transaction ID", "product_name": "Product",
                    "product_id": "Product ID", "transaction_type": "Type",
                    "quantity": "Quantity", "previous_stock": "Previous stock",
                    "new_stock": "New stock", "reason": "Reason",
                    "transaction_date": "Date",
                })
                st.dataframe(display, hide_index=True, width="stretch")


def _product_label(inventory: pd.DataFrame, product_id: str) -> str:
    """Format a product ID and name for a selection control."""
    product = inventory.loc[inventory.product_id == product_id]
    if product.empty:
        return product_id
    return f"{product_id} — {product.iloc[0]['product_name']}"
