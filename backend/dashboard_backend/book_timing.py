"""Recorded book timestamps and position lifecycles in exchange time."""
from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def book_timestamp(value):
    if not value:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if ":" not in text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            parsed = None
            for pattern in ("%d-%b-%Y %H:%M:%S", "%d-%b-%y %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d-%m-%Y %H:%M:%S",
                            "%d %b %Y %H:%M:%S", "%a, %d %b %Y %H:%M:%S GMT"):
                try:
                    parsed = datetime.strptime(text, pattern)
                    if pattern.endswith("GMT"):
                        parsed = parsed.replace(tzinfo=ZoneInfo("UTC"))
                    break
                except ValueError:
                    pass
            if parsed is None:
                return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST)
    return parsed.astimezone(IST).isoformat(timespec="seconds")


def fill_record(row):
    return {key: row.get(key) for key in
            ("fill_timestamp", "transaction_type", "quantity", "average_price", "order_id", "trade_id")}


def annotate_position_times(payload):
    for kind in ("orders", "trades", "positions"):
        for row in payload.get(kind, []):
            for field in ("order_timestamp", "fill_timestamp", "exchange_timestamp", "exchange_update_timestamp",
                          "opened_at", "closed_at", "updated_at"):
                if field in row:
                    row[field] = book_timestamp(row[field])
    for position in payload.get("positions", []):
        if "fills" in position:
            for fill in position["fills"]:
                fill["fill_timestamp"] = book_timestamp(fill.get("fill_timestamp"))
            continue
        matching = [trade for trade in payload.get("trades", []) if all(
            str(trade.get(key) or "") == str(position.get(key) or "")
            for key in ("source", "broker_id", "exchange", "tradingsymbol", "product")
        ) and (not position.get("trade_id") or trade.get("trade_id") == position["trade_id"])]
        # An incomplete or untimed trade sequence cannot establish an opening.
        if not matching or any(not trade.get("fill_timestamp") for trade in matching):
            position["fills"] = [fill_record(trade) for trade in matching]
            continue
        matching.sort(key=lambda trade: (trade["fill_timestamp"], str(trade.get("trade_id") or "")))
        signed = lambda trade: abs(int(trade.get("quantity") or 0)) * (1 if trade.get("transaction_type") == "BUY" else -1)
        held = int(position.get("quantity") or 0) - sum(signed(trade) for trade in matching)
        opened = position.get("opened_at")
        closed = None
        fills = []
        for trade in matching:
            change = signed(trade)
            if not change:
                continue
            combined = held + change
            if held == 0 or held * combined < 0:
                opened = trade["fill_timestamp"]
                closed = None
                fills = []
            fills.append(fill_record(trade))
            if held and combined == 0:
                closed = trade["fill_timestamp"]
            held = combined
        if not position.get("opened_at"):
            position["opened_at"] = opened
        position["closed_at"] = closed
        position["fills"] = fills
