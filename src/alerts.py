import os
import requests
from dotenv import load_dotenv

load_dotenv()
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "").strip().strip('"').strip("'")

def send_replenishment_alerts(triggered_pos: list[dict]) -> bool:
    """
    Sends rich real-time Purchase Order alerts to Discord or Slack via Webhook.
    Automatically formats payload based on webhook provider.
    """
    if not triggered_pos:
        return False

    if not WEBHOOK_URL:
        print("[ALERT INFO] WEBHOOK_URL not configured in .env — skipping external push (logged locally).")
        return False

    is_discord = "discord.com" in WEBHOOK_URL or "discordapp.com" in WEBHOOK_URL
    total_spend = sum(po["est_cost_inr"] for po in triggered_pos)

    if is_discord:
        embeds = []
        for po in triggered_pos[:10]:  # Discord allows up to 10 embeds per message
            embeds.append({
                "title": f"PO #{po['po_id']} Triggered | {po['sku']}",
                "color": 15158332,  # Alert Red
                "fields": [
                    {"name": "Dark Store", "value": po["warehouse"], "inline": True},
                    {"name": "Supplier", "value": f"{po['supplier']} ({po['lead_time_days']}d LT)", "inline": True},
                    {"name": "Stock vs. ROP", "value": f"{po['current_stock']} / {po['rop']} (SS: {po['safety_stock']})", "inline": True},
                    {"name": "EOQ Order Qty", "value": f"**{po['po_qty']} units** (₹{po['est_cost_inr']:,.0f})", "inline": True},
                ]
            })
        payload = {
            "username": "Q-Commerce Control Tower",
            "content": f"**REPLENISHMENT ALERT:** {len(triggered_pos)} Automated POs generated (Total Value: **₹{total_spend:,.0f}**)",
            "embeds": embeds,
        }
    else:
        # Slack Incoming Webhook Block Kit format
        lines = [
            f"*REPLENISHMENT ALERT:* {len(triggered_pos)} Automated POs generated (Total: *₹{total_spend:,.0f}*)"
        ]
        for po in triggered_pos:
            lines.append(
                f"• *PO #{po['po_id']}* | {po['warehouse'][:10]} | *{po['sku']}* — "
                f"Stock {po['current_stock']} <= ROP {po['rop']} -> Ordered *{po['po_qty']} units* (₹{po['est_cost_inr']:,.0f})"
            )
        payload = {"text": "\n".join(lines)}

    try:
        resp = requests.post(WEBHOOK_URL, json=payload, timeout=10)
        resp.raise_for_status()
        print(f"[WEBHOOK SENT] Dispatched {len(triggered_pos)} PO alerts to {'Discord' if is_discord else 'Slack'}!")
        return True
    except requests.RequestException as exc:
        print(f"[WEBHOOK ERROR] Failed to deliver alert: {exc}")
        return False

if __name__ == "__main__":
    # Quick smoke test with a sample payload
    sample = [{
        "po_id": 999,
        "warehouse": "BLR-KRM-01 (Koramangala 4th Block)",
        "sku": "Nandini Shubham Milk 500ml",
        "category": "Dairy & Fresh",
        "supplier": "Nandini Dairy Direct BLR",
        "current_stock": 140,
        "rop": 215,
        "safety_stock": 42,
        "po_qty": 300,
        "est_cost_inr": 7200.0,
        "lead_time_days": 1,
    }]
    send_replenishment_alerts(sample)
