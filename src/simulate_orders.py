import argparse
import random
import time
import numpy as np
from sqlalchemy import text
from db import engine

def simulate_tick(spike_mode: bool = False):
    """Simulates a batch of incoming customer orders across Bengaluru dark stores."""
    with engine.begin() as conn:
        # Fetch active inventory rows that still have stock
        rows = conn.execute(text("""
            SELECT i.inventory_id, i.warehouse_id, i.sku_id, i.current_stock, i.reorder_point,
                   i.daily_demand_mean, i.daily_demand_std, s.category, s.sku_name, w.warehouse_name
            FROM inventory_levels i
            JOIN skus s ON i.sku_id = s.sku_id
            JOIN warehouses w ON i.warehouse_id = w.warehouse_id
            WHERE i.current_stock > 0
        """)).fetchall()

        if not rows:
            print("All dark stores are completely out of stock! Run seed_data.py or wait for PO delivery.")
            return

        # Simulate 4 to 8 SKU-store pairs receiving orders during this tick
        batch = random.sample(rows, k=min(len(rows), random.randint(4, 8)))

        for item in batch:
            # Lock the specific inventory row to prevent concurrent race conditions
            locked = conn.execute(
                text("SELECT current_stock, reorder_point FROM inventory_levels WHERE inventory_id = :id FOR UPDATE"),
                {"id": item.inventory_id}
            ).fetchone()

            if not locked or locked.current_stock <= 0:
                continue

            # Scale daily demand to a simulated 1-hour micro-window (16 active q-commerce hours/day)
            hourly_mean = item.daily_demand_mean / 16.0
            hourly_std = item.daily_demand_std / 4.0

            # Apply 3x demand surge on Munchies/Beverages/Instant Food in spike mode
            is_spiking = spike_mode and item.category in ("Munchies", "Beverages", "Instant Food")
            multiplier = 3.0 if is_spiking else 1.0

            raw_qty = np.random.normal(hourly_mean * multiplier, hourly_std * multiplier)
            order_qty = max(1, int(round(raw_qty)))
            actual_fulfilled = min(locked.current_stock, order_qty)

            # 1. Insert customer order into ledger
            conn.execute(
                text("""
                    INSERT INTO orders (warehouse_id, sku_id, quantity_ordered)
                    VALUES (:wh, :sku, :qty)
                """),
                {"wh": item.warehouse_id, "sku": item.sku_id, "qty": actual_fulfilled}
            )

            # 2. Atomically decrement live stock
            new_stock = locked.current_stock - actual_fulfilled
            conn.execute(
                text("""
                    UPDATE inventory_levels
                    SET current_stock = :new_stock,
                        last_updated = CURRENT_TIMESTAMP
                    WHERE inventory_id = :inv_id
                """),
                {"new_stock": new_stock, "inv_id": item.inventory_id}
            )

            mode_tag = "[SPIKE]" if is_spiking else "[NORM] "
            breach_tag = " <-- [ROP BREACHED!]" if new_stock <= locked.reorder_point else ""
            print(f"{mode_tag} {item.warehouse_name[:10]} | {item.sku_name[:22]:<22} | Sold: {actual_fulfilled:<3} | Stock: {new_stock:<3}/{locked.reorder_point}{breach_tag}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Quick-Commerce Live Order Simulator")
    parser.add_argument("--spike", action="store_true", help="Simulate a 3x Bengaluru rain/weekend demand surge")
    parser.add_argument("--interval", type=int, default=2, help="Seconds between order batches")
    parser.add_argument("--ticks", type=int, default=12, help="Number of batches to run (0 for infinite)")
    args = parser.parse_args()

    print(f"Starting Order Simulator | Spike Mode: {args.spike} | Interval: {args.interval}s | Ticks: {args.ticks}")
    print("=" * 85)

    tick_count = 0
    while args.ticks == 0 or tick_count < args.ticks:
        tick_count += 1
        print(f"Tick #{tick_count}:")
        simulate_tick(spike_mode=args.spike)
        print("-" * 85)
        if args.ticks == 0 or tick_count < args.ticks:
            time.sleep(args.interval)

    print("Simulation run complete.")
