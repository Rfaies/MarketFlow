"""Streamlit interface for creating and reviewing sales."""

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from database.db import DatabaseError
from sales.sales_manager import (
    SaleOperationError,
    create_sale,
    format_rupees,
    get_sale_detail,
    get_saleable_products,
    get_sales,
    price_to_paise,
)
from ui.design_system import page_header

CART_KEY = "marketflow_sales_cart"


def render_sales_management(database_error: str | None = None) -> None:
    """Render a session-state cart and searchable persistent sales history."""
    page_header(
        "Sales Management",
        "Build a sale from available products, review the total, then confirm to save and update stock.",
        "Operations / Sales",
    )
    if database_error:
        st.error(f"The sales database could not be initialized: {database_error}")
        return

    st.session_state.setdefault(CART_KEY, {})
    last_sale = st.session_state.pop("marketflow_last_sale_message", None)
    if last_sale:
        st.success(last_sale)

    new_sale_tab, history_tab = st.tabs(["New Sale", "Sales History"])
    with new_sale_tab:
        _render_new_sale()
    with history_tab:
        _render_sales_history()


def _render_new_sale() -> None:
    """Add products to the in-memory cart, then confirm the complete sale."""
    try:
        active_products = get_saleable_products()
    except DatabaseError as error:
        st.error(f"Could not load products for sale: {error}")
        return
    in_stock_products = active_products.loc[active_products["current_stock"] > 0]
    st.subheader("1. Add products")
    if in_stock_products.empty:
        st.info("No active products currently have stock available for sale.")
    else:
        product_ids = in_stock_products["product_id"].tolist()
        selected_id = st.selectbox(
            "Product", product_ids,
            format_func=lambda value: _product_label(in_stock_products, value),
            key="sale_product_choice",
        )
        selected_product = in_stock_products.loc[
            in_stock_products["product_id"] == selected_id
        ].iloc[0]
        quantity = st.number_input(
            "Quantity", min_value=1, max_value=int(selected_product["current_stock"]),
            value=1, step=1, key="sale_add_quantity",
        )
        if st.button("Add to sale", type="primary", key="add_sale_item"):
            cart: dict[str, int] = st.session_state[CART_KEY]
            combined_quantity = cart.get(selected_id, 0) + int(quantity)
            available = int(selected_product["current_stock"])
            if combined_quantity > available:
                st.error(f"The cart would contain {combined_quantity}, but only {available} are available.")
            else:
                # Store identifiers and quantities only. Current price and stock
                # are loaded again by create_sale when the sale is confirmed.
                cart[selected_id] = combined_quantity
                st.rerun()

    cart = st.session_state[CART_KEY]
    st.subheader("2. Review and confirm")
    if not cart:
        st.info("The sale is empty. Add a product above to begin.")
        return

    try:
        current_products = get_saleable_products()
    except DatabaseError as error:
        st.error(f"Could not refresh current prices and stock: {error}")
        return
    products_by_id = current_products.set_index("product_id").to_dict("index") \
        if not current_products.empty else {}

    number_of_products = len(cart)
    total_units = sum(cart.values())
    total_paise = 0
    cart_is_valid = True
    for product_id, quantity_in_cart in list(cart.items()):
        product = products_by_id.get(product_id)
        if product is None:
            cart_is_valid = False
            st.warning(f"{product_id} is no longer active or available. Remove it from this sale.")
            name, price_label, stock_label, subtotal_label = product_id, "Unavailable", "—", "—"
        else:
            unit_price_paise = price_to_paise(product["unit_price"])
            available = int(product["current_stock"])
            subtotal_paise = unit_price_paise * quantity_in_cart
            total_paise += subtotal_paise
            name = str(product["product_name"])
            price_label = format_rupees(unit_price_paise)
            stock_label = str(available)
            subtotal_label = format_rupees(subtotal_paise)
            if quantity_in_cart > available:
                cart_is_valid = False
                st.warning(
                    f"{name}: cart quantity {quantity_in_cart} exceeds the current stock of {available}."
                )

        with st.container(border=True):
            row = st.columns([2.4, 1, 1.6])
            row[0].markdown(f"**{name}**")
            row[0].caption(f"{product_id} · Unit price {price_label}")
            row[1].markdown(f"**Quantity**\n\n{quantity_in_cart}")
            row[1].caption(f"{stock_label} in stock")
            row[2].markdown("**Subtotal**")
            row[2].markdown(f"### {subtotal_label}")
            actions = row[2].columns(3)
            if actions[0].button("−", key=f"decrease_{product_id}", disabled=quantity_in_cart <= 1):
                cart[product_id] -= 1
                st.rerun()
            if actions[1].button("+", key=f"increase_{product_id}", disabled=(
                    product is None or quantity_in_cart >= int(product["current_stock"]))):
                cart[product_id] += 1
                st.rerun()
            if actions[2].button("Remove", key=f"remove_{product_id}"):
                del cart[product_id]
                st.rerun()

    summary = st.columns(3)
    summary[0].metric("Different products", number_of_products)
    summary[1].metric("Total units", total_units)
    summary[2].metric("Sale total", format_rupees(total_paise))
    clear_col, confirm_col = st.columns(2)
    if clear_col.button("Clear sale", key="clear_sale_cart"):
        st.session_state[CART_KEY] = {}
        st.rerun()
    if confirm_col.button(
        "Confirm and save sale", type="primary", key="confirm_sale",
        disabled=not cart_is_valid or not cart,
    ):
        try:
            saved_sale = create_sale([
                {"product_id": product_id, "quantity": quantity_in_cart}
                for product_id, quantity_in_cart in cart.items()
            ])
        except (SaleOperationError, DatabaseError) as error:
            st.error(f"Sale was not saved. Review the latest stock and try again: {error}")
        else:
            st.session_state[CART_KEY] = {}
            st.session_state["marketflow_last_sale_message"] = (
                f"Sale #{saved_sale['sale_id']} saved for "
                f"{format_rupees(int(saved_sale['total_amount_paise']))}. Inventory was updated."
            )
            st.rerun()


def _render_sales_history() -> None:
    """Show searchable sales and the saved line items for a selected sale."""
    st.subheader("Previous sales")
    filters = st.columns([2, 2])
    search = filters[0].text_input("Search sale ID, product name, or product ID", key="sales_search")
    selected_dates = filters[1].date_input(
        "Date range", value=(date.today() - timedelta(days=30), date.today()),
        key="sales_date_range",
    )
    has_date_range = isinstance(selected_dates, tuple) and len(selected_dates) == 2
    start_date = selected_dates[0].isoformat() if has_date_range and selected_dates[0] else None
    end_date = selected_dates[1].isoformat() if has_date_range and selected_dates[1] else None
    try:
        sales = get_sales(search=search, start_date=start_date, end_date=end_date)
    except DatabaseError as error:
        st.error(f"Could not load sales history: {error}")
        return
    if sales.empty:
        st.info("No sales match those filters yet.")
        return

    display = sales.rename(columns={
        "sale_id": "Sale ID", "sale_date": "Sale date", "total_amount_paise": "Total (paise)",
        "created_at": "Created", "product_count": "Products", "total_units": "Units",
    }).copy()
    display["Total"] = display.pop("Total (paise)").map(format_rupees)
    st.dataframe(display[["Sale ID", "Sale date", "Products", "Units", "Total"]],
                 hide_index=True, width="stretch")

    sale_ids = [int(value) for value in sales["sale_id"].tolist()]
    selected_sale_id = st.selectbox(
        "View sale details", sale_ids,
        format_func=lambda value: f"Sale #{value}", key="sale_detail_choice",
    )
    try:
        detail = get_sale_detail(selected_sale_id)
    except DatabaseError as error:
        st.error(f"Could not load sale details: {error}")
        return
    if detail is None:
        st.info("That sale is no longer available.")
        return

    sale = detail["sale"]
    header = st.columns(3)
    header[0].metric("Sale total", format_rupees(int(sale["total_amount_paise"])))
    header[1].metric("Different products", int(sale["product_count"]))
    header[2].metric("Total units", int(sale["total_units"]))
    item_display = detail["items"].rename(columns={
        "product_id": "Product ID", "product_name": "Product", "quantity": "Quantity",
        "unit_price_paise": "Unit price", "subtotal_paise": "Subtotal",
    }).copy()
    item_display["Unit price"] = item_display.pop("Unit price").map(format_rupees)
    item_display["Subtotal"] = item_display.pop("Subtotal").map(format_rupees)
    st.dataframe(item_display[["Product ID", "Product", "Quantity", "Unit price", "Subtotal"]],
                 hide_index=True, width="stretch")


def _product_label(products: pd.DataFrame, product_id: str) -> str:
    """Format an active product with its current price and available stock."""
    product = products.loc[products["product_id"] == product_id].iloc[0]
    return (f"{product_id} — {product['product_name']} · "
            f"{format_rupees(price_to_paise(product['unit_price']))} · "
            f"{int(product['current_stock'])} in stock")
