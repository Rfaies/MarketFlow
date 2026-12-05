"""Streamlit interface for SQLite-backed product management."""

import pandas as pd
import streamlit as st

from config.settings import PRODUCTS_CSV, SALES_CSV
from database.db import DatabaseError
from products.product_manager import (
    ProductInUseError,
    add_product,
    delete_product,
    list_products,
    product_summary,
    set_product_active,
    update_product,
)
from suppliers.supplier_manager import list_suppliers
from ui.design_system import page_header


def render_product_management(database_error: str | None = None) -> None:
    """Render the overview, catalog filters, and product CRUD forms."""
    page_header(
        "Product Management",
        "Maintain the catalog, supplier links, pricing, and product status.",
        "Operations / Catalog",
    )
    st.caption("Catalog changes are saved in SQLite. The synthetic CSV is imported once during database initialization.")

    if database_error:
        st.error(f"The product database could not be initialized: {database_error}")
        return
    if not PRODUCTS_CSV.exists():
        st.warning("The synthetic products CSV is missing. Add it before initializing the catalog.")
    if not SALES_CSV.exists():
        st.caption("The sales CSV is unavailable, so deletion checks cannot find sales references.")

    try:
        total, active, categories = product_summary()
        products = list_products()
        suppliers = list_suppliers()
    except DatabaseError as error:
        st.error(f"Could not read the product database: {error}")
        return

    metrics = st.columns(3)
    metrics[0].metric("Total products", total)
    metrics[1].metric("Active products", active)
    metrics[2].metric("Active categories", categories)

    st.subheader("Product catalog")
    filters = st.columns([2, 1])
    search = filters[0].text_input("Search by product name or ID", key="product_search")
    category_options = ["All categories", *sorted(products["category"].unique())] if not products.empty else ["All categories"]
    category = filters[1].selectbox("Category", category_options, key="product_category_filter")
    try:
        visible_products = list_products(search=search, category=category)
    except DatabaseError as error:
        st.error(f"Could not search products: {error}")
        visible_products = pd.DataFrame()

    if visible_products.empty:
        st.info("No products match those filters.")
    else:
        display = visible_products.rename(columns={
            "product_id": "Product ID", "product_name": "Name", "category": "Category",
            "supplier": "Supplier", "unit_price": "Unit price", "initial_stock": "Initial stock",
            "reorder_level": "Reorder level", "is_active": "Active",
        })[["Product ID", "Name", "Category", "Supplier", "Unit price",
            "Initial stock", "Reorder level", "Active"]].copy()
        display["Active"] = display["Active"].map({1: "Active", 0: "Inactive"})
        display["Unit price"] = display["Unit price"].map(lambda value: f"₹{value:,.2f}")
        st.dataframe(display, hide_index=True, width="stretch")

    st.divider()
    add_tab, edit_tab, delete_tab = st.tabs(["Add product", "Edit product", "Delete product"])

    with add_tab:
        with st.form("add_product_form", clear_on_submit=True):
            name = st.text_input("Product name")
            category_name = st.text_input("Category")
            supplier_options = suppliers[suppliers["is_active"] == 1] if not suppliers.empty else suppliers
            if supplier_options.empty:
                supplier = ""
                st.text_input("Supplier", value="No active supplier available", disabled=True)
                supplier_id = None
            else:
                supplier_id = st.selectbox("Supplier", supplier_options["supplier_id"].tolist(),
                    format_func=lambda sid: suppliers.loc[suppliers.supplier_id == sid, "supplier_name"].iloc[0],
                    key="add_product_supplier")
                supplier = suppliers.loc[suppliers.supplier_id == supplier_id, "supplier_name"].iloc[0]
            price = st.number_input("Unit price (₹)", min_value=0.01, value=1.00, step=0.25)
            stock = st.number_input("Initial stock", min_value=0, value=0, step=1)
            reorder = st.number_input("Reorder level", min_value=0, value=5, step=1)
            submitted = st.form_submit_button("Add product", type="primary")
        if submitted:
            try:
                product_id = add_product(name, category_name, supplier, price, int(stock), int(reorder), supplier_id=supplier_id)
            except (ValueError, DatabaseError) as error:
                st.error(f"Could not add product: {error}")
            else:
                st.success(f"Product added with ID {product_id}.")
                st.rerun()

    with edit_tab:
        if products.empty:
            st.info("Add or import a product before editing.")
        else:
            product_options = products["product_id"].tolist()
            selected_id = st.selectbox(
                "Choose a product", product_options,
                format_func=lambda value: f"{value} — {products.loc[products.product_id == value, 'product_name'].iloc[0]}",
                key="edit_product_id",
            )
            selected = products.loc[products["product_id"] == selected_id].iloc[0]
            status = "Active" if bool(selected["is_active"]) else "Inactive"
            st.caption(
                f"Selected: {selected['product_name']} · {status} · "
                f"Created {selected['created_at']} · Last updated {selected['updated_at']}"
            )
            with st.form("edit_product_form"):
                edit_name = st.text_input("Product name", value=selected["product_name"])
                edit_category = st.text_input("Category", value=selected["category"])
                active_suppliers = suppliers[suppliers["is_active"] == 1] if not suppliers.empty else suppliers
                current_sid = selected.get("supplier_id")
                selectable = active_suppliers.copy()
                if current_sid and not (selectable["supplier_id"] == current_sid).any():
                    st.caption(f"Current supplier: {selected['supplier']} (inactive). Choose an active supplier to change it.")
                supplier_ids = selectable["supplier_id"].tolist()
                options = ([None] if current_sid and current_sid not in supplier_ids else []) + supplier_ids
                if options:
                    edit_supplier_id = st.selectbox("Supplier", options,
                        index=options.index(current_sid) if current_sid in options else 0,
                        format_func=lambda sid: (f"Keep current: {selected['supplier']} (inactive)" if sid is None
                            else selectable.loc[selectable.supplier_id == sid, "supplier_name"].iloc[0]),
                        key="edit_product_supplier")
                    edit_supplier = (selected["supplier"] if edit_supplier_id is None else
                        selectable.loc[selectable.supplier_id == edit_supplier_id, "supplier_name"].iloc[0])
                else:
                    edit_supplier_id = None
                    edit_supplier = selected["supplier"]
                    st.text_input("Supplier", value=f"{edit_supplier} (inactive)", disabled=True)
                edit_price = st.number_input("Unit price (₹)", min_value=0.01,
                                             value=max(0.01, float(selected["unit_price"])), step=0.25)
                edit_stock = st.number_input("Initial stock", min_value=0,
                                             value=int(selected["initial_stock"]), step=1)
                edit_reorder = st.number_input("Reorder level", min_value=0,
                                               value=int(selected["reorder_level"]), step=1)
                save_edit = st.form_submit_button("Save changes", type="primary")
            if save_edit:
                try:
                    update_product(selected_id, edit_name, edit_category, edit_supplier,
                                   edit_price, int(edit_stock), int(edit_reorder), supplier_id=edit_supplier_id)
                except (ValueError, DatabaseError) as error:
                    st.error(f"Could not update product: {error}")
                else:
                    st.success(f"{selected_id} was updated.")
                    st.rerun()
            if bool(selected["is_active"]):
                if st.button("Deactivate selected product", key="deactivate_product"):
                    try:
                        set_product_active(selected_id, False)
                    except (ValueError, DatabaseError) as error:
                        st.error(f"Could not deactivate product: {error}")
                    else:
                        st.success(f"{selected_id} is now inactive.")
                        st.rerun()
            elif st.button("Reactivate selected product", key="reactivate_product"):
                try:
                    set_product_active(selected_id, True)
                except (ValueError, DatabaseError) as error:
                    st.error(f"Could not reactivate product: {error}")
                else:
                    st.success(f"{selected_id} is active again.")
                    st.rerun()

    with delete_tab:
        if products.empty:
            st.info("There are no products to delete.")
        else:
            delete_id = st.selectbox("Choose a product to delete", products["product_id"].tolist(),
                                     key="delete_product_id")
            delete_name = products.loc[products.product_id == delete_id, "product_name"].iloc[0]
            st.warning(f"This permanently removes {delete_id} — {delete_name} from the catalog.")
            confirmed = st.checkbox("I confirm this product can be deleted", key="confirm_product_delete")
            if st.button("Delete product", type="secondary", disabled=not confirmed):
                try:
                    delete_product(delete_id)
                except (ProductInUseError, ValueError, DatabaseError) as error:
                    st.error(f"Could not delete product: {error}")
                else:
                    st.success(f"{delete_id} was deleted.")
                    st.rerun()
