import argparse
import math
from sqlalchemy import text
from db import engine

FIXED_ORDER_COST_INR = 150.0  # Fixed admin + delivery cost per PO (₹)

def get_service_level_z(category: str) -> float:
    """97.5% service level (Z=1.96) for daily essentials; 95% (Z=1.645) for impulse items."""
    if category in ("Dairy & Fresh", "Fruits & Veg", "Staples"):
        return 1.96
    return 1.645

def compute_stochastic_metrics(
    d_mean: float,
    d_std: float,
    lt_mean: int,
    lt_std: float,
    unit_cost: float,
    holding_rate: float,
    moq: int,
    z_score: float,
) -> tuple[int, int, int]:
    """Calculates Dual-Variance Safety Stock (SS), Reorder Point (ROP), and EOQ."""
    # 1. Dual-variance Safety Stock
    variance = (lt_mean * (d_std ** 2)) + ((d_mean ** 2) * (lt_std ** 2))
    ss = math.ceil(z_score * math.sqrt(max(0.0, variance)))

    # 2. Reorder Point
    rop = math.ceil((d_mean * lt_mean) + ss)

    # 3. Economic Order Quantity (EOQ) constrained by supplier MOQ
    annual_demand = max(1.0, d_mean * 365.0)
    annual_holding_cost = max(0.01, float(unit_cost) * float(holding_rate))
    eoq = math.ceil(math.sqrt((2.0 * annual_demand * FIXED_ORDER_COST_INR) / annual_holding_cost))
    optimal_order_qty = max(moq, eoq)

    return ss, rop, optimal_order_qty

def run_replenishment_cycle() -> list[dict]:
    """Scans all 32 store-SKU pairs, updates dynamic SS/ROP, and triggers POs if needed."""
    triggered_pos = []

    with engine.begin() as conn:
        records = conn.execute(text("""
            SELECT 
                i.inventory_id, i.warehouse_id, i.sku_id,
                i.current_stock, i.on_order_stock,
                i.daily_demand_mean, i.daily_demand_std,
                w.warehouse_name,
                s.sku_name, s.category, s.unit_cost, s.holding_cost_rate,
                s.primary_supplier_id, s.min_order_qty,
                sup.supplier_name, sup.lead_time_days, sup.lead_time_volatility
            FROM inventory_levels i
            JOIN warehouses w ON i.warehouse_id = w.warehouse_id
            JOIN skus s ON i.sku_id = s.sku_id
            JOIN suppliers sup ON s.primary_supplier_id = sup.supplier_id
            ORDER BY i.warehouse_id, i.sku_id
        """)).fetchall()

        for row in records:
            locked = conn.execute(
                text("SELECT current_stock, on_order_stock FROM inventory_levels WHERE inventory_id = :id FOR UPDATE"),
                {"id": row.inventory_id}
            ).fetchone()

            # Check live order velocity over the last 2 hours
            recent_orders = conn.execute(text("""
                SELECT COALESCE(SUM(quantity_ordered), 0) AS total_qty,
                       COUNT(*) AS order_events
                FROM orders
                WHERE warehouse_id = :wh AND sku_id = :sku
                  AND order_timestamp >= NOW() - INTERVAL '2 hours'
            """), {"wh": row.warehouse_id, "sku": row.sku_id}).fetchone()

            d_mean = row.daily_demand_mean
            d_std = row.daily_demand_std
            if recent_orders and recent_orders.order_events >= 2:
                observed_daily_rate = (recent_orders.total_qty / 2.0) * 16.0
                d_mean = round((0.70 * row.daily_demand_mean) + (0.30 * observed_daily_rate), 2)
                if observed_daily_rate > row.daily_demand_mean:
                    surge_ratio = min(2.5, observed_daily_rate / max(1.0, row.daily_demand_mean))
                    d_std = round(row.daily_demand_std * surge_ratio, 2)

            z_score = get_service_level_z(row.category)
            new_ss, new_rop, order_qty = compute_stochastic_metrics(
                d_mean=d_mean,
                d_std=d_std,
                lt_mean=row.lead_time_days,
                lt_std=row.lead_time_volatility,
                unit_cost=float(row.unit_cost),
                holding_rate=float(row.holding_cost_rate),
                moq=row.min_order_qty,
                z_score=z_score,
            )

            # Total Inventory Position = On-Hand + On-Order
            inventory_position = locked.current_stock + locked.on_order_stock
            new_on_order = locked.on_order_stock

            if inventory_position <= new_rop:
                deficit = max(0, new_rop - inventory_position)
                final_po_qty = max(order_qty, deficit + new_ss)

                po_id = conn.execute(text("""
                    INSERT INTO purchase_orders (warehouse_id, sku_id, supplier_id, reorder_quantity, status)
                    VALUES (:wh, :sku, :sup, :qty, 'TRIGGERED')
                    RETURNING po_id
                """), {
                    "wh": row.warehouse_id,
                    "sku": row.sku_id,
                    "sup": row.primary_supplier_id,
                    "qty": final_po_qty,
                }).scalar()

                new_on_order += final_po_qty

                triggered_pos.append({
                    "po_id": po_id,
                    "warehouse": row.warehouse_name,
                    "sku": row.sku_name,
                    "category": row.category,
                    "supplier": row.supplier_name,
                    "current_stock": locked.current_stock,
                    "rop": new_rop,
                    "safety_stock": new_ss,
                    "po_qty": final_po_qty,
                    "est_cost_inr": round(final_po_qty * float(row.unit_cost), 2),
                    "lead_time_days": row.lead_time_days,
                })

            conn.execute(text("""
                UPDATE inventory_levels
                SET daily_demand_mean = :d_mean,
                    daily_demand_std = :d_std,
                    safety_stock = :ss,
                    reorder_point = :rop,
                    on_order_stock = :on_order,
                    last_updated = CURRENT_TIMESTAMP
                WHERE inventory_id = :inv_id
            """), {
                "d_mean": d_mean,
                "d_std": d_std,
                "ss": new_ss,
                "rop": new_rop,
                "on_order": new_on_order,
                "inv_id": row.inventory_id,
            })

    return triggered_pos

def receive_pending_deliveries() -> int:
    """Simulates supplier trucks arriving: moves on_order_stock into current_stock."""
    delivered_count = 0
    with engine.begin() as conn:
        open_pos = conn.execute(text("""
            SELECT po.po_id, po.warehouse_id, po.sku_id, po.reorder_quantity,
                   w.warehouse_name, s.sku_name
            FROM purchase_orders po
            JOIN warehouses w ON po.warehouse_id = w.warehouse_id
            JOIN skus s ON po.sku_id = s.sku_id
            WHERE po.status IN ('TRIGGERED', 'IN_TRANSIT')
            FOR UPDATE
        """)).fetchall()

        for po in open_pos:
            conn.execute(text("""
                UPDATE inventory_levels
                SET current_stock = current_stock + :qty,
                    on_order_stock = GREATEST(0, on_order_stock - :qty),
                    last_updated = CURRENT_TIMESTAMP
                WHERE warehouse_id = :wh AND sku_id = :sku
            """), {"qty": po.reorder_quantity, "wh": po.warehouse_id, "sku": po.sku_id})

            conn.execute(text("""
                UPDATE purchase_orders
                SET status = 'DELIVERED'
                WHERE po_id = :po_id
            """), {"po_id": po.po_id})

            print(f"[DELIVERED] PO #{po.po_id:<3} | {po.warehouse_name[:10]} | +{po.reorder_quantity} units of {po.sku_name}")
            delivered_count += 1

    return delivered_count

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stochastic Replenishment & Delivery Engine")
    parser.add_argument("--deliver", action="store_true", help="Simulate supplier truck delivery for open POs")
    args = parser.parse_args()

    if args.deliver:
        print("Processing Incoming Supplier Deliveries...")
        print("=" * 85)
        count = receive_pending_deliveries()
        if count == 0:
            print("No open Purchase Orders waiting for delivery.")
    else:
        print("Running Stochastic Replenishment & EOQ Engine...")
        print("=" * 85)
        alerts = run_replenishment_cycle()
        if not alerts:
            print("All 32 SKU-store inventory positions are healthy above ROP. Zero POs triggered.")
        else:
            print(f"ALERT: {len(alerts)} Automated Purchase Orders Triggered!\n")
            for a in alerts:
                print(
                    f"PO #{a['po_id']:<3} | {a['warehouse'][:10]} | {a['sku'][:24]:<24} | "
                    f"Stock: {a['current_stock']:<3} <= ROP: {a['rop']:<3} | "
                    f"Ordered: {a['po_qty']} units (₹{a['est_cost_inr']:,.0f}) via {a['supplier']}"
                )
