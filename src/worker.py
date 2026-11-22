import argparse
import time
from datetime import datetime
from simulate_orders import simulate_tick
from replenishment import run_replenishment_cycle, receive_pending_deliveries
from alerts import send_replenishment_alerts

def start_control_loop(interval_sec: int = 10, max_cycles: int = 0, spike_mode: bool = False):
    print("=" * 85)
    print("Q-COMMERCE AUTONOMOUS REPLENISHMENT CONTROL TOWER STARTED")
    print(f"Cycle Interval: {interval_sec}s | Spike Mode: {spike_mode} | Max Cycles: {'Infinite' if max_cycles == 0 else max_cycles}")
    print("Press Ctrl + C to stop safely at any time.")
    print("=" * 85)

    cycle = 0
    while max_cycles == 0 or cycle < max_cycles:
        cycle += 1
        now_str = datetime.now().strftime("%H:%M:%S")
        print(f"\n[{now_str}] --- CYCLE #{cycle} ---")

        # 1. Ingest incoming customer orders
        simulate_tick(spike_mode=spike_mode)

        # 2. Recalculate dynamic SS/ROP & trigger POs for any ROP breaches
        triggered_pos = run_replenishment_cycle()

        # 3. Dispatch real-time webhook alerts if new POs fired
        if triggered_pos:
            print(f"[ENGINE] {len(triggered_pos)} new POs triggered!")
            send_replenishment_alerts(triggered_pos)
        else:
            print("[ENGINE] Inventory positions healthy. No new POs needed.")

        # 4. Every 5th cycle, simulate supplier trucks arriving to restock shelves
        if cycle % 5 == 0:
            print("[LOGISTICS] Checking for arriving supplier trucks...")
            receive_pending_deliveries()

        if max_cycles == 0 or cycle < max_cycles:
            time.sleep(interval_sec)

    print("\nControl Tower loop finished cleanly.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Automated Event-Driven Inventory Control Worker")
    parser.add_argument("--interval", type=int, default=5, help="Seconds between control cycles")
    parser.add_argument("--cycles", type=int, default=6, help="Number of cycles to run (0 for infinite)")
    parser.add_argument("--spike", action="store_true", help="Enable 3x Bengaluru demand surge")
    args = parser.parse_args()

    start_control_loop(interval_sec=args.interval, max_cycles=args.cycles, spike_mode=args.spike)
