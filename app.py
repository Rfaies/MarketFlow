"""MarketFlow's Phase 1 Streamlit dashboard."""

import pandas as pd
import plotly.express as px
import streamlit as st

from database.db import DatabaseError, initialize_database
from inventory.inventory_manager import initialize_inventory
from pages.inventory_management import render_inventory_management
from pages.product_management import render_product_management
from pages.sales_management import render_sales_management
from utils.data_generator import load_or_generate_data
from sales.sales_manager import initialize_sales
from suppliers.supplier_manager import initialize_suppliers
from pages.supplier_management import render_supplier_management
from pages.sales_analytics import render_sales_analytics
from pages.demand_forecasting import render_demand_forecasting
from pages.restocking_recommendations import render_restocking_recommendations

st.set_page_config(page_title="MarketFlow", page_icon="📦", layout="wide")
st.markdown("""
<style>
    .stApp { background: #f7f7f2; color: #26342b; }
    [data-testid="stSidebar"] { background: #eef1e9; }
    h1, h2, h3 { color: #214b36; }
    [data-testid="stMetric"] { background: #ffffff; padding: 1rem; border: 1px solid #e2e6df; }
</style>
""", unsafe_allow_html=True)

st.sidebar.title("MarketFlow")
try:
    initialize_database()
    initialize_suppliers()
    initialize_inventory()
    initialize_sales()
    database_error = None
except DatabaseError as error:
    database_error = str(error)

section = st.sidebar.radio(
    "Navigate",
    ["Dashboard", "Product Management", "Inventory Management", "Sales Management", "Supplier Management", "Analytics", "Demand Forecasting", "Restocking Recommendations"],
)

if section == "Dashboard":
    st.title("MarketFlow")
    st.write("A practical store management and demand forecasting workspace.")
    st.caption("Synthetic demo data · generated locally for learning and demonstration")

    try:
        products, sales = load_or_generate_data()
    except (OSError, ValueError, pd.errors.ParserError) as error:
        st.error(f"Could not load the generated demo data: {error}")
        st.info("Run `python -m utils.data_generator` from the project folder to create it.")
        st.stop()

    low_stock_count = int((products["initial_stock"] <= products["reorder_level"]).sum())
    revenue = float(sales["total_amount"].sum()) if not sales.empty else 0.0
    metric_columns = st.columns(4)
    metric_columns[0].metric("Products", f"{len(products):,}")
    metric_columns[1].metric("Recorded sales", f"{len(sales):,}")
    metric_columns[2].metric("Sales revenue", f"₹{revenue:,.2f}")
    metric_columns[3].metric("Low-stock products", f"{low_stock_count:,}")

    if sales.empty:
        st.warning("There are no sales records to chart yet.")
    else:
        sales["sale_date"] = pd.to_datetime(sales["sale_date"])
        daily_sales = sales.groupby("sale_date", as_index=False)["total_amount"].sum()
        st.subheader("Sales overview")
        st.plotly_chart(px.line(daily_sales, x="sale_date", y="total_amount",
                                labels={"sale_date": "Date", "total_amount": "Revenue (₹)"}),
                        use_container_width=True)
        st.subheader("Top-selling products")
        top_products = (sales.groupby("product_name", as_index=False)["quantity_sold"]
                        .sum().nlargest(10, "quantity_sold").sort_values("quantity_sold"))
        st.plotly_chart(px.bar(top_products, x="quantity_sold", y="product_name", orientation="h",
                               labels={"quantity_sold": "Units sold", "product_name": "Product"},
                               color_discrete_sequence=["#397451"]), use_container_width=True)
elif section == "Product Management":
    render_product_management(database_error)
elif section == "Inventory Management":
    render_inventory_management(database_error)
elif section == "Sales Management":
    render_sales_management(database_error)
elif section == "Supplier Management":
    render_supplier_management(database_error)
elif section == "Analytics":
    render_sales_analytics(database_error)
elif section == "Demand Forecasting":
    render_demand_forecasting(database_error)
elif section == "Restocking Recommendations":
    render_restocking_recommendations(database_error)
else:
    st.title(section)
    st.info(f"{section} tools are planned for a later development phase. This page is a Phase 1 placeholder.")
