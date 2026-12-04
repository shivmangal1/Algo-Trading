"""Dashboard manual tickets, durable paper orders, and book annotations."""
from __future__ import annotations

import csv
import json
import math
import re
import threading
import uuid
from datetime import datetime

from flask import jsonify, request

from dashboard_backend import manual_orders as execution
from dashboard_backend.pnl import build_pnl_rows
from dashboard_backend.book_timing import annotate_position_times, fill_record
from dashboard_backend.manual_protection import ManualProtection, stoploss_settings


PENDING = {"OPEN", "TRIGGER PENDING", "PENDING", "AFTER MARKET ORDER REQ RECEIVED"}


def paper_fill(order, price, now):
    """Match against an observed quote, retaining a stop trigger once crossed."""
    if order["status"] not in PENDING or not math.isfinite(price) or price <= 0:
        return False
    buy = order["transaction_type"] == "BUY"
    kind = order["order_type"]
    if kind in {"SL", "SL-M"} and not order.get("triggered"):
        trigger = order["trigger_price"]
        if not (price >= trigger if buy else price <= trigger):
            return False
        order["triggered"] = True
        order["status"] = "OPEN"
    if kind in {"LIMIT", "SL"} and not (price <= order["price"] if buy else price >= order["price"]):
        return False
    order.update(status="COMPLETE", average_price=price,
                 filled_quantity=order["quantity"], fill_timestamp=now)
    return True


def paper_positions(orders, today):
    positions = {}
    realized = 0.0
    for row in sorted(orders, key=lambda item: item.get("fill_timestamp", "")):
        if row["status"] != "COMPLETE":
            continue
        key = (row["broker_id"], row["exchange"], row["tradingsymbol"], row["product"])
        position = positions.setdefault(key, {
            "broker_id": row["broker_id"], "exchange": row["exchange"],
            "tradingsymbol": row["tradingsymbol"], "product": row["product"],
            "quantity": 0, "average_price": 0.0, "source": "Paper",
            "position_origin": "manual",
        })
        quantity = row["quantity"] * (1 if row["transaction_type"] == "BUY" else -1)
        old_quantity = position["quantity"]
        average = position["average_price"]
        price = row["average_price"]
        combined = old_quantity + quantity
        if old_quantity == 0 or old_quantity * combined < 0:
            position["opened_at"] = row.get("fill_timestamp")
            position["fills"] = []
        position.setdefault("fills", []).append(fill_record(row))
        if old_quantity * quantity < 0:
            if row["fill_timestamp"][:10] == today:
                row["realized_pnl"] = min(abs(old_quantity), abs(quantity)) * (price - average) * (1 if old_quantity > 0 else -1)
                realized += row["realized_pnl"]
            if combined * old_quantity < 0:
                average = price
        else:
            average = (abs(old_quantity) * average + abs(quantity) * price) / abs(combined)
        position.update(quantity=combined, average_price=average if combined else 0,
                        last_price=price, pnl=0.0)
    return [row for row in positions.values() if row["quantity"]], round(realized, 2)


def register_manual_trading(app, db, Broker, kite_for, login_required, exchange_tz,
                            strategy_trade_paths, live_positions_for=None):
    class ManualTicket(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        request_id = db.Column(db.String(100), unique=True, nullable=False)
        mode = db.Column(db.String(10), nullable=False)
        broker_id = db.Column(db.Integer, nullable=False)
        intent_json = db.Column(db.Text, nullable=False)
        order_json = db.Column(db.Text, nullable=False)
        order_id = db.Column(db.String(100))
        state = db.Column(db.String(20), nullable=False)

    lock = threading.RLock()

    def now():
        return datetime.now(exchange_tz).isoformat(timespec="seconds")

    def profile_for(payload):
        if payload.get("mode") not in {"paper", "live"}:
            raise ValueError("Select Paper or Live trading mode")
        try:
            broker_id = int(payload.get("brokerId"))
        except (TypeError, ValueError):
            raise ValueError("Select an initialized broker")
        profile = db.session.get(Broker, broker_id)
        if not profile or profile.broker not in {"zerodha", "kotak"}:
            raise ValueError("Select an initialized broker")
        if payload["mode"] == "paper" and profile.broker != "zerodha":
            raise ValueError("Paper orders require a Zerodha quote connection")
        if profile.broker == "zerodha" and not profile.access_token:
            raise ValueError("Initialize the Zerodha connection first")
        if profile.broker == "kotak" and not all(profile.credentials.get(key) for key in ("finalToken", "sid", "baseUrl")):
            raise ValueError("Initialize the Kotak connection first")
        return profile

    def quotes_for(profile, rows):
        keys = sorted({f'{row["exchange"]}:{row["tradingsymbol"]}' for row in rows})
        return kite_for(profile).ltp(keys) if keys else {}

    def quote_price(quotes, row):
        value = (quotes.get(f'{row["exchange"]}:{row["tradingsymbol"]}') or {}).get("last_price")
        try:
            price = float(value)
        except (TypeError, ValueError):
            return None
        return price if math.isfinite(price) and price > 0 else None

    def paper_row(ticket):
        row = json.loads(ticket.order_json)
        pending = row["status"] in PENDING
        is_stop_order = str(row.get("order_type") or "").upper() in {"SL", "SL-M"}
        row.update(broker_id=ticket.broker_id, source="Paper", manual=True,
                   modifiable=pending and not is_stop_order, cancellable=pending)
        row["stoploss"] = (row.get("stoploss_config") or {}).get("trigger") or row.get("trigger_price") or None
        row["stoploss_basis"] = "Order trigger" if row["stoploss"] else None
        return row

    @app.post("/api/manual-orders")
    @login_required
    def create_manual_order():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error="A JSON order is required"), 400
        try:
            profile = profile_for(payload)
            order = execution.normalize_order(payload)
            if order["order_type"] not in {"MARKET", "LIMIT"}:
                raise ValueError("Manual orders support Market and Limit order types only")
            config = stoploss_settings(payload, order["transaction_type"])
            if config:
                if order["order_type"] == "LIMIT" and (config["trigger"] >= order["price"] if order["transaction_type"] == "BUY" else config["trigger"] <= order["price"]):
                    raise ValueError("Stop-loss trigger must be below a BUY entry limit or above a SELL entry limit")
                order["stoploss_config"] = config
                order["protection"] = {"status": "Waiting for fill", "quantity": 0, "error": None}
            request_id = str(payload.get("requestId") or "")
            if not re.fullmatch(r"[A-Za-z0-9_-]{8,100}", request_id):
                raise ValueError("A valid requestId is required")
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        intent = json.dumps(order, sort_keys=True)
        with lock:
            existing = ManualTicket.query.filter_by(request_id=request_id).first()
            if existing:
                if existing.intent_json != intent or existing.mode != payload["mode"] or existing.broker_id != profile.id:
                    return jsonify(error="This requestId belongs to a different order"), 409
                if existing.state == "accepted":
                    return jsonify(ok=True, orderId=existing.order_id, protection=json.loads(existing.order_json).get("protection"), message="Order already submitted")
                return jsonify(error="This submission was already attempted. Refresh the order book before entering a new order."), 409
            ticket = ManualTicket(request_id=request_id, mode=payload["mode"], broker_id=profile.id,
                                  intent_json=intent, order_json=intent, state="submitting")
            db.session.add(ticket)
            db.session.commit()
            try:
                if ticket.mode == "paper":
                    quotes = quotes_for(profile, [order])
                    price = quote_price(quotes, order)
                    if price is None:
                        raise ValueError("No quote found. Enter the exact exchange trading symbol and check the data connection.")
                    order.update(order_id=f"MANUAL-PAPER-{uuid.uuid4().hex}", order_timestamp=now(),
                                 status="TRIGGER PENDING" if order["order_type"] in {"SL", "SL-M"} else "OPEN",
                                 average_price=0.0, filled_quantity=0)
                    paper_fill(order, price, now())
                    order_id = order["order_id"]
                else:
                    order_id = execution.place_order(profile, order, kite=kite_for(profile) if profile.broker == "zerodha" else None)
                ticket.order_id = order_id
                ticket.order_json = json.dumps(order)
                ticket.state = "accepted"
                db.session.commit()
            except Exception as exc:
                ticket.state = "failed" if ticket.mode == "paper" else "unknown"
                db.session.commit()
                return jsonify(error=str(exc)), 400 if isinstance(exc, ValueError) else 502
        if config:
            protection.tick(mode=ticket.mode)
            protection.wake.set()
        return jsonify(ok=True, orderId=order_id, protection=json.loads(ticket.order_json).get("protection"), message="Paper order saved" if ticket.mode == "paper" else "Live order submitted")

    @app.route("/api/manual-orders/<order_id>/stoploss", methods=["PUT", "DELETE"])
    @login_required
    def change_manual_stoploss(order_id):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error="A JSON request is required"), 400
        try:
            profile = profile_for(payload)
            with lock:
                ticket = ManualTicket.query.filter_by(mode=payload["mode"], broker_id=profile.id, order_id=order_id, state="accepted").first()
                if not ticket or json.loads(ticket.order_json).get("parent_request_id"):
                    return jsonify(error="Manual entry not found"), 404
                row = json.loads(ticket.order_json)
                config = stoploss_settings(payload, row["transaction_type"]) if request.method == "PUT" else None
                if request.method == "PUT" and not config:
                    raise ValueError("A positive stop-loss trigger is required")
                result = protection.change(ticket, profile, config)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except Exception:
            return jsonify(error="Stop-loss update could not be confirmed. Check the order book before retrying."), 502
        return jsonify(ok=result.get("status") != "Failed", protection=result,
                       error=result.get("error") if result.get("status") == "Failed" else None)

    @app.route("/api/manual-orders/<order_id>", methods=["PUT", "DELETE"])
    @login_required
    def change_manual_order(order_id):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error="A JSON order is required"), 400
        try:
            profile = profile_for(payload)
            with lock:
                updates = {key: value for key, value in payload.items() if key not in {"mode", "brokerId"}}
                if payload["mode"] == "paper":
                    ticket = ManualTicket.query.filter_by(mode="paper", broker_id=profile.id, order_id=order_id, state="accepted").first()
                    if not ticket:
                        return jsonify(error="Paper order not found"), 404
                    row = json.loads(ticket.order_json)
                    if row["status"] not in PENDING:
                        raise ValueError("Only pending orders can be modified or cancelled")
                    if row["order_timestamp"][:10] != now()[:10]:
                        row["status"] = "CANCELLED"
                        ticket.order_json = json.dumps(row)
                        db.session.commit()
                        raise ValueError("This DAY order has expired")
                    if request.method == "DELETE":
                        row["status"] = "CANCELLED"
                    else:
                        if set(updates) - {"quantity", "order_type", "price"}:
                            raise ValueError("Only quantity, type, and price can be modified")
                        changed = execution.normalize_order({**row, **updates})
                        if changed["order_type"] not in {"MARKET", "LIMIT"}:
                            raise ValueError("Manual orders support Market and Limit order types only")
                        row.update(changed)
                        row["triggered"] = False
                        row["status"] = "TRIGGER PENDING" if row["order_type"] in {"SL", "SL-M"} else "OPEN"
                        price = quote_price(quotes_for(profile, [row]), row)
                        if price is not None:
                            paper_fill(row, price, now())
                    ticket.order_json = json.dumps(row)
                    db.session.commit()
                else:
                    kite = kite_for(profile) if profile.broker == "zerodha" else None
                    row = next((row for row in execution.fetch_orders(profile, kite=kite) if str(row["order_id"]) == order_id), None)
                    if not row:
                        return jsonify(error="Order not found for the selected broker"), 404
                    if request.method == "DELETE":
                        execution.cancel_order(profile, row, kite=kite)
                    else:
                        requested_type = str(updates.get("order_type") or row.get("order_type") or "").upper()
                        if requested_type not in {"MARKET", "LIMIT"}:
                            raise ValueError("Manual orders support Market and Limit order types only")
                        execution.modify_order(profile, row, updates, kite=kite)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except Exception as exc:
            return jsonify(error=str(exc)), 502
        return jsonify(ok=True, orderId=order_id, message="Cancellation submitted" if request.method == "DELETE" else "Order modification submitted")

    def manual_paper_books():
        protection.tick(mode="paper")
        today = now()[:10]
        with lock:
            tickets = ManualTicket.query.filter_by(mode="paper", state="accepted").order_by(ManualTicket.id).all()
            all_rows = []
            quote_cache = {}
            for broker_id in {ticket.broker_id for ticket in tickets}:
                profile = db.session.get(Broker, broker_id)
                rows = [paper_row(ticket) for ticket in tickets if ticket.broker_id == broker_id]
                try:
                    quote_cache[broker_id] = quotes_for(profile, rows) if profile else {}
                except Exception:
                    quote_cache[broker_id] = {}
            for ticket in tickets:
                row = paper_row(ticket)
                if row["status"] in PENDING and row["order_timestamp"][:10] != today:
                    row["status"] = "CANCELLED"
                price = quote_price(quote_cache[ticket.broker_id], row)
                if price is not None:
                    paper_fill(row, price, now())
                ticket.order_json = json.dumps(row)
                all_rows.append(paper_row(ticket))
            db.session.commit()
            positions, realized = paper_positions(all_rows, today)
            unrealized = 0.0
            for row in positions:
                price = quote_price(quote_cache[row["broker_id"]], row)
                if price is not None:
                    row["last_price"] = price
                row["pnl"] = round((row["last_price"] - row["average_price"]) * row["quantity"], 2)
                unrealized += row["pnl"]
            orders = [row for row in all_rows if row["order_timestamp"][:10] == today]
            trades = [{**row, "trade_id": row["order_id"]} for row in all_rows
                      if row["status"] == "COMPLETE" and row.get("fill_timestamp", "")[:10] == today]
            return orders, trades, positions, realized, round(unrealized, 2)

    def annotate_books(payload):
        broker = payload.get("broker") or {}
        stop_by_order = {}
        open_strategy_stops = {}
        for path in strategy_trade_paths():
            try:
                with path.open(newline="", encoding="utf-8") as handle:
                    for row in csv.DictReader(handle):
                        paper = str(row.get("paper_mode", "")).lower() in {"1", "true", "yes"}
                        source = "paper" if paper else str(row.get("execution_broker") or "zerodha").lower()
                        trade_id = str(row.get("trade_id") or "").strip()
                        event = str(row.get("event") or "").strip().upper()
                        if event == "EXIT" and trade_id:
                            open_strategy_stops.pop(trade_id, None)
                        try:
                            stop = float(row.get("stoploss") or 0)
                        except ValueError:
                            continue
                        if not math.isfinite(stop) or stop <= 0:
                            continue
                        basis = "Equity price" if row.get("option_type") == "EQ" else "Futures price"
                        if event == "ENTRY" and trade_id:
                            open_strategy_stops[trade_id] = (
                                source,
                                str(row.get("option_exchange") or "").strip().upper(),
                                str(row.get("option_symbol") or "").strip().upper(),
                                stop,
                                basis,
                            )
                        field = "exit_order_id" if event == "EXIT" else "entry_order_id"
                        if row.get(field):
                            stop_by_order[(source, str(row[field]))] = (stop, basis)
            except OSError:
                continue
        stop_by_position = {
            (source, exchange, symbol): (stop, basis)
            for source, exchange, symbol, stop, basis in open_strategy_stops.values()
            if symbol
        }
        order_index = {}
        trigger_by_position = {}
        manual_entries = {(ticket.mode, ticket.broker_id, str(ticket.order_id)): json.loads(ticket.order_json)
                          for ticket in ManualTicket.query.filter_by(state="accepted").all()}
        for row in payload.get("orders", []):
            source = "paper" if row.get("source") == "Paper" else "kotak" if row.get("source") == "Kotak Live" else "zerodha"
            if source == "zerodha":
                row.setdefault("broker_id", broker.get("id"))
                row.setdefault("source", "Zerodha Live")
            if source != "paper":
                pending = str(row.get("status") or "").upper() in PENDING
                regular = bool(row.get("broker_id")) and row.get("variety", "regular") == "regular"
                is_stop_order = str(row.get("order_type") or "").upper() in {"SL", "SL-M"}
                row["modifiable"] = pending and regular and not is_stop_order
                row["cancellable"] = pending and regular
            stop, basis = stop_by_order.get((source, str(row.get("order_id"))), (None, None))
            trigger = float(row.get("trigger_price") or 0)
            if trigger > 0:
                stop, basis = trigger, "Order trigger"
                if str(row.get("status") or "").upper() in PENDING:
                    position_key = (
                        source,
                        str(row.get("exchange") or "").strip().upper(),
                        str(row.get("tradingsymbol") or "").strip().upper(),
                    )
                    trigger_by_position[position_key] = (trigger, "Open SL order")
            row.setdefault("stoploss", stop)
            row.setdefault("stoploss_basis", basis)
            saved = manual_entries.get(("paper" if source == "paper" else "live", row.get("broker_id"), str(row.get("order_id"))))
            if saved and not saved.get("parent_request_id"):
                row["manual"] = True
                row["manual_entry"] = True
                row["protection"] = saved.get("protection")
                row["stoploss_config"] = saved.get("stoploss_config")
                if saved.get("stoploss_config"):
                    row["stoploss"] = saved["stoploss_config"]["trigger"]
                    row["stoploss_basis"] = "Contract price · DAY stop-limit"
            order_index[(source, str(row.get("order_id")))] = row
        for row in payload.get("trades", []):
            source = "paper" if row.get("source") == "Paper" else "kotak" if row.get("source") == "Kotak Live" else "zerodha"
            order = order_index.get((source, str(row.get("order_id"))), {})
            row.setdefault("broker_id", order.get("broker_id") or broker.get("id"))
            row.setdefault("source", "Zerodha Live")
            row.setdefault("product", order.get("product") or "")
            stop, basis = stop_by_order.get((source, str(row.get("order_id"))), (None, None))
            row.setdefault("stoploss", order.get("stoploss") or stop)
            row.setdefault("stoploss_basis", order.get("stoploss_basis") or basis)
        for row in payload.get("positions", []):
            source = "paper" if row.get("source") == "Paper" else "kotak" if row.get("source") == "Kotak Live" else "zerodha"
            if source == "paper":
                row.setdefault("broker_id", broker.get("id"))
            row["exitable"] = bool(row.get("broker_id")) and int(row.get("quantity") or 0) != 0 and row.get("source") != "Strategy Pending"
            position_key = (
                source,
                str(row.get("exchange") or "").strip().upper(),
                str(row.get("tradingsymbol") or "").strip().upper(),
            )
            stop, basis = trigger_by_position.get(
                position_key, stop_by_position.get(position_key, (None, None))
            )
            if stop is not None:
                row["stoploss"] = stop
                row["stoploss_basis"] = basis

    @app.after_request
    def include_manual_books(response):
        if request.path != "/api/books" or response.status_code != 200 or not response.is_json:
            return response
        payload = response.get_json()
        orders, trades, positions, realized, unrealized = manual_paper_books()
        payload["orders"].extend(orders)
        payload["trades"].extend(trades)
        payload["positions"].extend(positions)
        for key, change in (("paperRealizedPnl", realized), ("paperUnrealizedPnl", unrealized),
                            ("realizedPnl", realized), ("unrealizedPnl", unrealized), ("totalPnl", realized + unrealized)):
            payload[key] = round(float(payload.get(key) or 0) + change, 2)
        annotate_books(payload)
        annotate_position_times(payload)
        payload["pnlRows"] = build_pnl_rows(payload)
        response.set_data(app.json.dumps(payload))
        return response

    protection = ManualProtection(app, db, ManualTicket, Broker, kite_for, live_positions_for,
                                  quotes_for, quote_price, now, paper_fill, paper_positions, lock)
    app.extensions["manual_protection"] = protection
    return ManualTicket
