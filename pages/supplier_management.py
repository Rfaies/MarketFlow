"""Streamlit page for supplier records and their product links."""
import pandas as pd
import streamlit as st

from database.db import DatabaseError
from suppliers.supplier_manager import (
    add_supplier, get_products_by_supplier, get_supplier, list_suppliers,
    set_supplier_active, update_supplier,
)


def render_supplier_management(database_error: str | None = None) -> None:
    st.title("Supplier Management")
    st.write("Manage supplier contact details and the products linked to each supplier.")
    if database_error:
        st.error(f"The supplier database could not be initialized: {database_error}")
        return
    try:
        suppliers = list_suppliers()
    except DatabaseError as error:
        st.error(f"Could not read suppliers: {error}")
        return
    total = len(suppliers)
    active = int(suppliers["is_active"].sum()) if total else 0
    metrics = st.columns(4)
    metrics[0].metric("Total suppliers", total)
    metrics[1].metric("Active suppliers", active)
    metrics[2].metric("Inactive suppliers", total - active)
    metrics[3].metric("Products with suppliers", int(suppliers["product_count"].sum()) if total else 0)

    st.subheader("Supplier list")
    filters = st.columns([2, 1])
    search = filters[0].text_input("Search suppliers", key="supplier_search")
    status = filters[1].selectbox("Status", ["All", "Active", "Inactive"], key="supplier_status_filter")
    shown = list_suppliers(search=search, status=status)
    if shown.empty:
        st.info("No suppliers match those filters.")
    else:
        display = shown.rename(columns={"supplier_id": "Supplier ID", "supplier_name": "Supplier name",
            "contact_person": "Contact person", "phone": "Phone", "email": "Email",
            "product_count": "Products", "is_active": "Status"})[
            ["Supplier ID", "Supplier name", "Contact person", "Phone", "Email", "Products", "Status"]].copy()
        display["Status"] = display["Status"].map({1: "Active", 0: "Inactive"})
        st.dataframe(display, hide_index=True, use_container_width=True)

    st.divider()
    add_tab, edit_tab, detail_tab = st.tabs(["Add supplier", "Edit supplier", "Supplier details"])
    with add_tab:
        with st.form("add_supplier_form", clear_on_submit=True):
            name = st.text_input("Supplier name")
            contact = st.text_input("Contact person")
            phone = st.text_input("Phone")
            email = st.text_input("Email")
            address = st.text_area("Address")
            notes = st.text_area("Additional notes")
            submitted = st.form_submit_button("Add supplier", type="primary")
        if submitted:
            try:
                supplier_id = add_supplier(name, contact, phone, email, address, notes)
            except (ValueError, DatabaseError) as error:
                st.error(f"Could not add supplier: {error}")
            else:
                st.success(f"Supplier added with ID {supplier_id}.")
                st.rerun()
    with edit_tab:
        if suppliers.empty:
            st.info("Add a supplier before editing.")
        else:
            sid = st.selectbox("Choose a supplier", suppliers.supplier_id,
                format_func=lambda value: f"{value} — {suppliers.loc[suppliers.supplier_id == value, 'supplier_name'].iloc[0]}", key="edit_supplier_id")
            record = get_supplier(sid)
            with st.form("edit_supplier_form"):
                name = st.text_input("Supplier name", record["supplier_name"])
                contact = st.text_input("Contact person", record["contact_person"])
                phone = st.text_input("Phone", record["phone"])
                email = st.text_input("Email", record["email"])
                address = st.text_area("Address", record["address"])
                notes = st.text_area("Additional notes", record["notes"])
                save = st.form_submit_button("Save changes", type="primary")
            if save:
                try:
                    update_supplier(sid, name, contact, phone, email, address, notes)
                except (ValueError, DatabaseError) as error:
                    st.error(f"Could not update supplier: {error}")
                else:
                    st.success("Supplier information updated.")
                    st.rerun()
            if record["is_active"]:
                st.warning("Deactivating keeps existing product links and history. The supplier will no longer be selectable for new assignments.")
                confirm = st.checkbox("Confirm supplier deactivation", key="confirm_supplier_deactivation")
                if st.button("Deactivate supplier", disabled=not confirm, key="deactivate_supplier"):
                    set_supplier_active(sid, False)
                    st.success("Supplier deactivated.")
                    st.rerun()
            elif st.button("Reactivate supplier", key="reactivate_supplier"):
                set_supplier_active(sid, True)
                st.success("Supplier activated.")
                st.rerun()
    with detail_tab:
        if suppliers.empty:
            st.info("There are no suppliers to view yet.")
        else:
            sid = st.selectbox("Open supplier", suppliers.supplier_id,
                format_func=lambda value: suppliers.loc[suppliers.supplier_id == value, "supplier_name"].iloc[0], key="detail_supplier_id")
            record = get_supplier(sid)
            st.subheader(record["supplier_name"])
            st.write(f"**Status:** {'Active' if record['is_active'] else 'Inactive'}")
            st.write(f"**Contact:** {record['contact_person'] or '—'} · **Phone:** {record['phone'] or '—'} · **Email:** {record['email'] or '—'}")
            st.write(f"**Address:** {record['address'] or '—'}")
            if record["notes"]:
                st.caption(record["notes"])
            products = get_products_by_supplier(sid)
            st.markdown("**Associated products**")
            if products.empty:
                st.info("No products are linked to this supplier.")
            else:
                st.dataframe(products.rename(columns={"product_id": "Product ID", "product_name": "Product",
                    "category": "Category", "unit_price": "Unit price", "current_stock": "Current stock",
                    "reorder_level": "Reorder level", "is_active": "Active"}), hide_index=True, use_container_width=True)
