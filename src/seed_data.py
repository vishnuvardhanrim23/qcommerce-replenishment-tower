import math
import random
from sqlalchemy import text
from db import engine

Z_SCORE_95 = 1.645  # 95% target service level

def calculate_initial_ss_rop(d_mean: float, d_std: float, lt_mean: float, lt_std: float, z: float = Z_SCORE_95) -> tuple[int, int]:
    """Computes dual-variance Safety Stock (SS) and Reorder Point (ROP)."""
    variance_component = (lt_mean * (d_std ** 2)) + ((d_mean ** 2) * (lt_std ** 2))
    ss = math.ceil(z * math.sqrt(variance_component))
    rop = math.ceil((d_mean * lt_mean) + ss)
    return ss, rop

def seed_database():
    # 4 Bengaluru Quick-Commerce Dark Stores
    warehouses = [
        ("BLR-KRM-01 (Koramangala 4th Block)", "Bengaluru", 3200),
        ("BLR-IND-02 (Indiranagar 100ft Rd)", "Bengaluru", 2800),
        ("BLR-WFD-03 (Whitefield ITPL Hub)", "Bengaluru", 4500),
        ("BLR-HSR-04 (HSR Sector 2 Store)", "Bengaluru", 3000),
    ]

    # 5 Regional Suppliers (name, lead_time_days, lead_time_volatility, reliability_score)
    suppliers = [
        ("Nandini Dairy Direct BLR", 1, 0.2, 98.5),
        ("Dodballapur Fresh Farms", 1, 0.5, 91.0),
        ("ITC FMCG Distributors South", 3, 0.8, 94.0),
        ("PepsiCo Beverages Logistics", 2, 0.6, 95.5),
        ("Artisanal Bakery Supply Co.", 1, 0.3, 96.0),
    ]

    # 8 Core Q-Commerce SKUs:
    # (name, category, unit_cost, holding_rate, supplier_idx, moq, base_daily_mean, base_daily_std)
    skus = [
        ("Nandini Shubham Milk 500ml", "Dairy & Fresh", 24.00, 0.25, 1, 100, 180.0, 22.0),
        ("Robusta Bananas (1kg)", "Fruits & Veg", 42.00, 0.30, 2, 50, 110.0, 28.0),
        ("Lay's Classic Salted 50g", "Munchies", 16.00, 0.15, 4, 80, 95.0, 35.0),
        ("Aashirvaad Shudh Chakki Atta 5kg", "Staples", 210.00, 0.12, 3, 30, 40.0, 8.0),
        ("Red Bull Energy Drink 250ml", "Beverages", 95.00, 0.14, 4, 48, 65.0, 25.0),
        ("Sourdough Whole Wheat Loaf", "Bakery", 55.00, 0.28, 5, 25, 45.0, 12.0),
        ("Farm Fresh Eggs (6 Pack)", "Dairy & Fresh", 48.00, 0.25, 2, 60, 130.0, 19.0),
        ("Maggi 2-Minute Noodles (4-Pack)", "Instant Food", 46.00, 0.12, 3, 60, 85.0, 18.0),
    ]

    random.seed(42)  # Reproducible baseline network

    with engine.begin() as conn:
        print("Resetting tables for clean seeding...")
        conn.execute(text("""
            TRUNCATE TABLE purchase_orders, orders, inventory_levels, skus, suppliers, warehouses 
            RESTART IDENTITY CASCADE;
        """))

        # 1. Insert Warehouses
        wh_ids = []
        for w in warehouses:
            wh_id = conn.execute(
                text("INSERT INTO warehouses (warehouse_name, city, capacity_sqft) VALUES (:name, :city, :cap) RETURNING warehouse_id"),
                {"name": w[0], "city": w[1], "cap": w[2]}
            ).scalar()
            wh_ids.append(wh_id)

        # 2. Insert Suppliers
        sup_map = {}
        for idx, s in enumerate(suppliers, start=1):
            sup_id = conn.execute(
                text("""
                    INSERT INTO suppliers (supplier_name, lead_time_days, lead_time_volatility, reliability_score)
                    VALUES (:name, :lt, :ltv, :rel) RETURNING supplier_id
                """),
                {"name": s[0], "lt": s[1], "ltv": s[2], "rel": s[3]}
            ).scalar()
            sup_map[idx] = {"id": sup_id, "lt": s[1], "ltv": s[2]}

        # 3. Insert SKUs & Store-Level Stochastic Inventory Matrix
        total_rows = 0
        for sku in skus:
            sup_info = sup_map[sku[4]]
            sku_id = conn.execute(
                text("""
                    INSERT INTO skus (sku_name, category, unit_cost, holding_cost_rate, primary_supplier_id, min_order_qty)
                    VALUES (:name, :cat, :cost, :hold, :sup_id, :moq) RETURNING sku_id
                """),
                {
                    "name": sku[0], "cat": sku[1], "cost": sku[2],
                    "hold": sku[3], "sup_id": sup_info["id"], "moq": sku[5]
                }
            ).scalar()

            for wh_id in wh_ids:
                # Apply localized dark-store demand factor (+/- 15% across Bengaluru zones)
                wh_factor = random.uniform(0.85, 1.15)
                d_mean = round(sku[6] * wh_factor, 2)
                d_std = round(sku[7] * wh_factor, 2)
                ss, rop = calculate_initial_ss_rop(d_mean, d_std, sup_info["lt"], sup_info["ltv"])

                # Start stock 15% to 45% above ROP so simulator breaches thresholds organically
                initial_stock = int(rop * random.uniform(1.15, 1.45))

                conn.execute(
                    text("""
                        INSERT INTO inventory_levels 
                        (warehouse_id, sku_id, current_stock, on_order_stock, daily_demand_mean, daily_demand_std, safety_stock, reorder_point)
                        VALUES (:wh, :sku, :stock, 0, :d_mean, :d_std, :ss, :rop)
                    """),
                    {
                        "wh": wh_id, "sku": sku_id, "stock": initial_stock,
                        "d_mean": d_mean, "d_std": d_std, "ss": ss, "rop": rop
                    }
                )
                total_rows += 1

    print(f"Seeding complete: {len(wh_ids)} Dark Stores | {len(sup_map)} Suppliers | {len(skus)} SKUs | {total_rows} Inventory Records.")

if __name__ == "__main__":
    seed_database()
