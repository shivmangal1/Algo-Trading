"""Instrument attribution for the existing account P&L totals, before charges."""
from __future__ import annotations


def build_pnl_rows(payload):
    groups = {}

    def group(row):
        source = row.get("source") or "Zerodha Live"
        key = (source, str(row.get("broker_id") or ""), row.get("exchange") or "",
               row.get("tradingsymbol") or "", row.get("product") or "")
        return groups.setdefault(key, {
            "source": source, "broker_id": row.get("broker_id"),
            "exchange": key[2], "tradingsymbol": key[3], "product": key[4],
            "realized": 0.0, "unrealized": 0.0,
        })

    for position in payload.get("positions", []):
        target = group(position)
        realized = float(position.get("realised") or position.get("realized") or 0)
        target["realized"] += realized
        target["unrealized"] += float(position.get("pnl") or 0) - realized

    # Paper exits carry their ledger's actual entry cost, including overnight
    # entries. Rebuilding from today's fills alone would lose that cost.
    for trade in payload.get("trades", []):
        if trade.get("source") == "Paper" and "realized_pnl" in trade:
            group(trade)["realized"] += float(trade["realized_pnl"])

    # Attribute the same average-cost calculation used by the Kotak account
    # total. Its matching key is exchange + symbol; product comes from orders.
    orders = {str(row.get("order_id")): row for row in payload.get("orders", [])
              if row.get("source") == "Kotak Live"}
    inventory = {}
    trades = sorted((row for row in payload.get("trades", [])
                     if row.get("source") == "Kotak Live"),
                    key=lambda row: (str(row.get("fill_timestamp") or ""),
                                     str(row.get("trade_id") or ""),
                                     str(row.get("order_id") or "")))
    for trade in trades:
        quantity = abs(int(trade.get("quantity") or 0))
        if not quantity:
            continue
        signed = quantity if str(trade.get("transaction_type") or "").upper() == "BUY" else -quantity
        price = float(trade.get("average_price") or 0)
        key = (trade.get("exchange") or "", trade.get("tradingsymbol") or "")
        held, average = inventory.get(key, (0, 0.0))
        if not held or (held > 0) == (signed > 0):
            average = (abs(held) * average + quantity * price) / (abs(held) + quantity)
        else:
            realized = (price - average) * min(abs(held), quantity) * (1 if held > 0 else -1)
            order = orders.get(str(trade.get("order_id")), {})
            group({**trade, "product": trade.get("product") or order.get("product") or ""})["realized"] += realized
            if (held + signed) * held < 0:
                average = price
        inventory[key] = (held + signed, average)

    for row in groups.values():
        row["realized"] = round(row["realized"], 2)
        row["unrealized"] = round(row["unrealized"], 2)
    return list(groups.values())
