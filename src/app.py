import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import text

from db import engine
from simulate_orders import simulate_tick
from replenishment import run_replenishment_cycle, receive_pending_deliveries
from alerts import send_replenishment_alerts

st.set_page_config(
    page_title="Q-Commerce Replenishment Control Tower",
    page_icon="⚡",
    layout="wide",
)

# --- Header ---
st.title("⚡ Bengaluru Q-Commerce Replenishment Control Tower")
st.caption("Real-Time Stochastic Inventory Optimization (Dual-Variance SS/ROP + EOQ) | Supabase PostgreSQL")

# --- Interactive Control Bar (Live Simulation Triggers) ---
admin_pin = st.sidebar.text_input("🔐 Admin PIN (Unlock Live Controls)", type="password", help="Enter PIN to trigger simulations or POs")
is_admin = (admin_pin == "2026")
if not is_admin:
    st.sidebar.info("👁️ Public View-Only Mode active. Enter Admin PIN to unlock simulation triggers.")

with st.container(border=True):
    st.subheader("🎛️ Live Operations Control Panel")
    col_btn1, col_btn2, col_btn3, col_btn4 = st.columns(4)

    with col_btn1:
        if st.button("🌧️ Simulate Rain/Match Spike", use_container_width=True, disabled=not is_admin):
            simulate_tick(spike_mode=True)
            st.toast("Simulated 3x Bengaluru demand spike!", icon="🌧️")
            st.rerun()

    with col_btn2:
        if st.button("🧠 Run Replenishment Engine", type="primary", use_container_width=True, disabled=not is_admin):
            pos = run_replenishment_cycle()
            if pos:
                send_replenishment_alerts(pos)
                st.toast(f"Triggered {len(pos)} automated EOQ Purchase Orders!", icon="🚨")
            else:
                st.toast("All inventory positions healthy above ROP.", icon="✅")
            st.rerun()

    with col_btn3:
        if st.button("🚚 Receive Supplier Deliveries", use_container_width=True, disabled=not is_admin):
            delivered = receive_pending_deliveries()
            st.toast(f"Delivered {delivered} Purchase Orders to dark stores!", icon="🚚")
            st.rerun()

    with col_btn4:
        if st.button("🔄 Refresh Telemetry", use_container_width=True, disabled=not is_admin):
            st.rerun()

# --- Load Live Data from Supabase ---
def load_inventory_data() -> pd.DataFrame:
    query = text("""
        SELECT 
            i.inventory_id,
            w.warehouse_name AS dark_store,
            s.sku_name,
            s.category,
            s.unit_cost,
            sup.supplier_name,
            sup.lead_time_days,
            i.current_stock,
            i.on_order_stock,
            (i.current_stock + i.on_order_stock) AS inventory_position,
            i.safety_stock,
            i.reorder_point,
            i.daily_demand_mean,
            i.daily_demand_std,
            i.last_updated
        FROM inventory_levels i
        JOIN warehouses w ON i.warehouse_id = w.warehouse_id
        JOIN skus s ON i.sku_id = s.sku_id
        JOIN suppliers sup ON s.primary_supplier_id = sup.supplier_id
        ORDER BY w.warehouse_id, s.sku_id
    """)
    with engine.connect() as conn:
        df = pd.read_sql(query, conn)

    def classify_status(row):
        if row["current_stock"] <= row["safety_stock"] and row["on_order_stock"] == 0:
            return "🔴 CRITICAL BREACH"
        elif row["current_stock"] <= row["reorder_point"] and row["on_order_stock"] == 0:
            return "🟠 REORDER NEEDED"
        elif row["current_stock"] <= row["reorder_point"] and row["on_order_stock"] > 0:
            return "🔵 IN-TRANSIT PROTECTED"
        return "🟢 HEALTHY"

    df["status"] = df.apply(classify_status, axis=1)
    df["stock_value_inr"] = df["current_stock"] * df["unit_cost"].astype(float)
    df["in_transit_value_inr"] = df["on_order_stock"] * df["unit_cost"].astype(float)
    return df

def load_purchase_orders() -> pd.DataFrame:
    query = text("""
        SELECT 
            po.po_id AS "PO #",
            w.warehouse_name AS "Dark Store",
            s.sku_name AS "SKU",
            sup.supplier_name AS "Supplier",
            po.reorder_quantity AS "Qty Ordered",
            (po.reorder_quantity * s.unit_cost) AS "Est. Cost (₹)",
            po.status AS "Status",
            po.created_at AS "Created At"
        FROM purchase_orders po
        JOIN warehouses w ON po.warehouse_id = w.warehouse_id
        JOIN skus s ON po.sku_id = s.sku_id
        JOIN suppliers sup ON po.supplier_id = sup.supplier_id
        ORDER BY po.po_id DESC
        LIMIT 25
    """)
    with engine.connect() as conn:
        return pd.read_sql(query, conn)

inv_df = load_inventory_data()
po_df = load_purchase_orders()

# --- Top-Line Executive KPIs ---
total_skus = len(inv_df)
unprotected_breaches = len(inv_df[inv_df["status"].isin(["🔴 CRITICAL BREACH", "🟠 REORDER NEEDED"])])
readiness_pct = round(((total_skus - unprotected_breaches) / max(1, total_skus)) * 100, 1)
on_hand_capital = inv_df["stock_value_inr"].sum()
in_transit_capital = inv_df["in_transit_value_inr"].sum()
open_pos_count = len(po_df[po_df["Status"].isin(["TRIGGERED", "IN_TRANSIT"])]) if not po_df.empty else 0

kpi1, kpi2, kpi3, kpi4 = st.columns(4)
kpi1.metric("Network Availability Readiness", f"{readiness_pct}%", f"-{unprotected_breaches} unprotected" if unprotected_breaches else "100% Protected")
kpi2.metric("Unprotected ROP Breaches", f"{unprotected_breaches} / {total_skus}", delta_color="inverse")
kpi3.metric("On-Hand Inventory Value", f"₹{on_hand_capital:,.0f}", f"+₹{in_transit_capital:,.0f} In-Transit")
kpi4.metric("Open Supplier POs", f"{open_pos_count} Active POs")

st.divider()

# --- Filters ---
f_col1, f_col2 = st.columns(2)
with f_col1:
    selected_stores = st.multiselect(
        "Filter by Bengaluru Dark Store",
        options=inv_df["dark_store"].unique().tolist(),
        default=inv_df["dark_store"].unique().tolist(),
    )
with f_col2:
    selected_cats = st.multiselect(
        "Filter by Product Category",
        options=inv_df["category"].unique().tolist(),
        default=inv_df["category"].unique().tolist(),
    )

filtered_df = inv_df[
    (inv_df["dark_store"].isin(selected_stores)) & (inv_df["category"].isin(selected_cats))
]

# --- Visual Analytics Row ---
chart_col1, chart_col2 = st.columns(2)

with chart_col1:
    st.subheader("📊 Current Stock vs. Reorder Point (ROP)")
    chart_df = filtered_df.copy()
    chart_df["short_label"] = chart_df["dark_store"].str.slice(0, 10) + " | " + chart_df["sku_name"].str.slice(0, 16)
    fig_stock = px.bar(
        chart_df.sort_values("current_stock").head(14),
        x="current_stock",
        y="short_label",
        color="status",
        orientation="h",
        color_discrete_map={
            "🔴 CRITICAL BREACH": "#EF4444",
            "🟠 REORDER NEEDED": "#F97316",
            "🔵 IN-TRANSIT PROTECTED": "#3B82F6",
            "🟢 HEALTHY": "#10B981",
        },
        labels={"current_stock": "Units On Shelf", "short_label": "Store | SKU", "status": "Health Status"},
        height=420,
    )
    fig_stock.update_layout(yaxis={"categoryorder": "total descending"}, margin=dict(l=10, r=10, t=20, b=10))
    st.plotly_chart(fig_stock, use_container_width=True)

with chart_col2:
    st.subheader("🏙️ Working Capital & Stock Distribution by Store")
    store_summary = (
        filtered_df.groupby("dark_store", as_index=False)[["stock_value_inr", "in_transit_value_inr"]]
        .sum()
        .rename(columns={"stock_value_inr": "On-Hand (₹)", "in_transit_value_inr": "In-Transit (₹)"})
    )
    fig_cap = px.bar(
        store_summary,
        x="dark_store",
        y=["On-Hand (₹)", "In-Transit (₹)"],
        barmode="stack",
        color_discrete_sequence=["#10B981", "#3B82F6"],
        labels={"value": "Inventory Value (INR)", "dark_store": "Dark Store", "variable": "Capital State"},
        height=420,
    )
    fig_cap.update_layout(margin=dict(l=10, r=10, t=20, b=10))
    st.plotly_chart(fig_cap, use_container_width=True)

# --- Live Inventory State Matrix ---
st.subheader("📋 Live Dark-Store Inventory & Stochastic Threshold Matrix")
display_cols = [
    "status", "dark_store", "sku_name", "category",
    "current_stock", "on_order_stock", "inventory_position",
    "safety_stock", "reorder_point", "daily_demand_mean", "daily_demand_std"
]
st.dataframe(
    filtered_df[display_cols].rename(columns={
        "status": "Status",
        "dark_store": "Dark Store",
        "sku_name": "SKU",
        "category": "Category",
        "current_stock": "On-Hand",
        "on_order_stock": "On-Order",
        "inventory_position": "Total Position",
        "safety_stock": "Safety Stock (SS)",
        "reorder_point": "Reorder Point (ROP)",
        "daily_demand_mean": "Mean Demand/Day",
        "daily_demand_std": "Demand StdDev",
    }),
    use_container_width=True,
    hide_index=True,
)

# --- Automated Purchase Order Audit Log ---
st.subheader("🧾 Automated EOQ Purchase Order Ledger")
if po_df.empty:
    st.info("No Purchase Orders generated yet. Click 'Simulate Rain/Match Spike' followed by 'Run Replenishment Engine' above!")
else:
    st.dataframe(po_df, use_container_width=True, hide_index=True)
