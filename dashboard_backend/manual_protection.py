"""Durable, fill-linked DAY stop-limit exits for manual entries.

A child intent is committed before each broker mutation. Unconfirmed mutations
are never resubmitted automatically. Broker positions cap outstanding exits.
"""
from __future__ import annotations

import hashlib
import json
import threading

from sqlalchemy.exc import IntegrityError

from dashboard_backend import manual_orders as execution

PENDING = execution.PENDING_STATUSES | {"AFTER MARKET ORDER REQ RECEIVED"}
TERMINAL = {"COMPLETE", "CANCELLED", "REJECTED"}


def stoploss_settings(payload, side):
    enabled = payload.get("stoploss_enabled")
    if enabled is not None and not isinstance(enabled, bool):
        raise ValueError("Stop-loss enabled must be true or false")
    if enabled is False:
        return None
    trigger = execution._price(payload.get("stoploss_price"), "Stop-loss trigger", False)
    limit = execution._price(payload.get("stoploss_limit_price"), "Stop-loss limit", False)
    if not trigger:
        if enabled:
            raise ValueError("Enter a positive stop-loss trigger or disable stop-loss")
        if limit:
            raise ValueError("Set a stop-loss trigger before its limit price")
        return None
    limit = limit or trigger
    if side == "BUY" and limit > trigger or side == "SELL" and limit < trigger:
        raise ValueError("A long position needs an exit limit at or below its trigger; a short position needs it at or above")
    return {"trigger": trigger, "limit": limit, "enabled": True, "version": 1}


def identity(row):
    return tuple(str(row.get(key) or "").upper() for key in ("exchange", "tradingsymbol", "product"))


def protective_order(entry, quantity, config):
    return execution.normalize_order({**entry, "transaction_type": "SELL" if entry["transaction_type"] == "BUY" else "BUY",
                                      "quantity": quantity, "order_type": "SL",
                                      "trigger_price": config["trigger"], "price": config["limit"]})


class ManualProtection:
    def __init__(self, app, db, Ticket, Broker, kite_for, positions_for, quotes_for,
                 quote_price, now, paper_fill, paper_positions, lock):
        self.app, self.db, self.Ticket, self.Broker = app, db, Ticket, Broker
        self.kite_for, self.positions_for = kite_for, positions_for
        self.quotes_for, self.quote_price, self.now = quotes_for, quote_price, now
        self.paper_fill, self.paper_positions, self.lock = paper_fill, paper_positions, lock
        self.wake = threading.Event()

    def write(self, ticket, row):
        ticket.order_json = json.dumps(row)
        self.db.session.commit()

    def status(self, ticket, label, quantity=0, error=None):
        row = json.loads(ticket.order_json)
        row["protection"] = {"status": label, "quantity": quantity, "error": error}
        self.write(ticket, row)

    def mutate_child(self, child, row, profile, quantity=None, config=None):
        """Claim a mutation once, then wait for the broker book to confirm it."""
        if row.get("pending_change"):
            return False
        cancel = quantity == 0
        change = {"kind": "cancel"} if cancel else {"kind": "modify", "quantity": quantity,
                                                   "trigger_price": config["trigger"], "price": config["limit"]}
        previous = child.order_json
        claimed = {**row, "pending_change": change}
        count = self.Ticket.query.filter_by(id=child.id, state="accepted", order_json=previous).update(
            {"state": "cancelling" if cancel else "modifying", "order_json": json.dumps(claimed)}, synchronize_session=False)
        self.db.session.commit()
        self.db.session.refresh(child)
        if not count:
            return False
        try:
            if child.mode == "paper":
                if cancel:
                    claimed["status"] = "CANCELLED"
                else:
                    claimed.update(quantity=quantity, trigger_price=config["trigger"], price=config["limit"])
                claimed.pop("pending_change", None)
            else:
                kite = self.kite_for(profile) if profile.broker == "zerodha" else None
                if cancel:
                    execution.cancel_order(profile, row, kite=kite)
                else:
                    execution.modify_order(profile, row, {key: change[key] for key in ("quantity", "trigger_price", "price")}, kite=kite)
            child.state = "accepted"
            self.write(child, claimed)
            return True
        except Exception:
            child.state = "unknown"
            self.write(child, claimed)
            return False

    def new_child(self, entry, entry_row, profile, quantity, children):
        config = entry_row["stoploss_config"]
        order = protective_order(entry_row, quantity, config)
        token = hashlib.sha256(entry.request_id.encode()).hexdigest()[:24]
        request_id = f"MANUAL-SL-{token}-{config['version']}-{len(children)}"
        row = {**order, "parent_request_id": entry.request_id, "protection_version": config["version"],
               "order_timestamp": self.now(), "status": "TRIGGER PENDING", "filled_quantity": 0, "average_price": 0.0}
        child = self.Ticket(request_id=request_id, mode=entry.mode, broker_id=entry.broker_id,
                            intent_json=json.dumps(order, sort_keys=True), order_json=json.dumps(row), state="submitting")
        self.db.session.add(child)
        try:
            self.db.session.commit()
        except IntegrityError:
            self.db.session.rollback()
            return None
        try:
            child.order_id = f"MANUAL-PAPER-SL-{token}-{config['version']}-{len(children)}" if entry.mode == "paper" else execution.place_order(
                profile, order, kite=self.kite_for(profile) if profile.broker == "zerodha" else None)
            row["order_id"] = child.order_id
            child.state = "accepted"
            self.write(child, row)
        except Exception:
            child.state = "unknown" if entry.mode == "live" else "failed"
            self.write(child, row)
        return child

    def snapshot(self, mode, profile, tickets):
        if mode == "live":
            kite = self.kite_for(profile) if profile.broker == "zerodha" else None
            orders = execution.fetch_orders(profile, kite=kite)
            positions = self.positions_for(profile)
            if not isinstance(positions, list):
                raise ValueError("Position snapshot unavailable")
            index = {str(row["order_id"]): row for row in orders}
            for ticket in tickets:
                if ticket.order_id in index:
                    row = {**json.loads(ticket.order_json), **index[ticket.order_id]}
                    change = row.get("pending_change")
                    confirmed = change and (row["status"] in TERMINAL or change["kind"] == "modify" and all(
                        float(row.get(key, 0)) == float(change[key]) for key in ("quantity", "trigger_price", "price")))
                    if confirmed:
                        row.pop("pending_change", None)
                        ticket.state = "accepted"
                    ticket.order_json = json.dumps(row)
            self.db.session.commit()
            return index, {identity(row): int(row["quantity"]) for row in positions}
        rows = [json.loads(ticket.order_json) for ticket in tickets if ticket.state == "accepted"]
        quotes = self.quotes_for(profile, rows)
        for ticket in tickets:
            if ticket.state != "accepted":
                continue
            row = json.loads(ticket.order_json)
            if row.get("status") in PENDING and row.get("order_timestamp", "")[:10] != self.now()[:10]:
                row["status"] = "CANCELLED"
            price = self.quote_price(quotes, row)
            if price is not None:
                self.paper_fill(row, price, self.now())
            row["broker_id"] = ticket.broker_id
            ticket.order_json = json.dumps(row)
        self.db.session.commit()
        rows = [json.loads(ticket.order_json) for ticket in tickets if ticket.state == "accepted"]
        positions = self.paper_positions(rows, self.now()[:10])[0]
        return {row["order_id"]: row for row in rows}, {identity(row): int(row["quantity"]) for row in positions}

    def tick(self, mode=None):
        with self.lock:
            tickets = self.Ticket.query.order_by(self.Ticket.id).all()
            parents = [ticket for ticket in tickets if ticket.order_id and "stoploss_config" in json.loads(ticket.order_json)
                       and (mode is None or ticket.mode == mode)]
            for group in sorted({(ticket.mode, ticket.broker_id) for ticket in parents}):
                group_mode, broker_id = group
                profile = self.db.session.get(self.Broker, broker_id)
                relevant = [ticket for ticket in tickets if (ticket.mode, ticket.broker_id) == group]
                group_parents = [ticket for ticket in parents if (ticket.mode, ticket.broker_id) == group]
                try:
                    if not profile:
                        raise ValueError("Broker unavailable")
                    orders, available = self.snapshot(group_mode, profile, relevant)
                except Exception:
                    self.db.session.rollback()
                    for parent in group_parents:
                        self.status(parent, "Failed", error="Protection could not be checked. Check the broker connection and order book.")
                    continue
                for parent in group_parents:
                    children = [ticket for ticket in relevant if json.loads(ticket.order_json).get("parent_request_id") == parent.request_id]
                    self.reconcile(parent, children, profile, orders, available)

    def reconcile(self, parent, children, profile, orders, available):
        row = json.loads(parent.order_json)
        config = row["stoploss_config"]
        entry = orders.get(parent.order_id)
        if parent.state != "accepted":
            self.status(parent, "Failed", error="An entry update is unconfirmed. Check the broker order book before exiting.")
            return
        if not entry:
            self.status(parent, "Failed", error="Entry fill is unconfirmed. No new stop-loss was submitted.")
            return
        if any(child.state != "accepted" for child in children):
            self.status(parent, "Failed", error="A stop-loss action is unconfirmed. Check the broker order book; it will not be retried automatically.")
            return
        child_rows = [(child, json.loads(child.order_json)) for child in children]
        if any(child_row.get("status") == "REJECTED" and child_row.get("protection_version") == config["version"] for _, child_row in child_rows):
            self.status(parent, "Failed", error="The broker rejected the stop-loss. The position is not fully protected.")
            return
        if any(child_row.get("status") == "CANCELLED" and not child_row.get("cancelled_by_manager")
               and child_row.get("protection_version") == config["version"] for _, child_row in child_rows):
            config["enabled"] = False
            self.write(parent, {**row, "stoploss_config": config})
        sign = 1 if row["transaction_type"] == "BUY" else -1
        filled = int(entry.get("filled_quantity") or 0)
        stop_filled = sum(int(child_row.get("filled_quantity") or 0) for _, child_row in child_rows)
        key = identity(row)
        open_entry = max(0, filled - stop_filled - int(row.get("closed_quantity") or 0))
        remaining = min(open_entry, max(0, sign * available.get(key, 0)))
        if remaining < open_entry:
            row["closed_quantity"] = int(row.get("closed_quantity") or 0) + open_entry - remaining
            self.write(parent, row)
        available[key] = available.get(key, 0) - sign * remaining
        desired = remaining if config.get("enabled") else 0
        active = [(child, child_row) for child, child_row in child_rows if child_row.get("status") in PENDING]
        if any(child_row.get("pending_change") for _, child_row in active):
            self.status(parent, "Active" if config.get("enabled") else "Cancellation pending",
                        sum(max(0, int(r["quantity"]) - int(r.get("filled_quantity") or 0)) for _, r in active),
                        error="Waiting for the broker to confirm a stop-loss update.")
            return
        average = float(entry.get("average_price") or 0)
        if desired and average > 0 and (config["trigger"] >= average if sign == 1 else config["trigger"] <= average):
            self.status(parent, "Failed", error="Stop-loss trigger must be below a BUY fill or above a SELL fill. Edit the stop-loss.")
            return
        covered = 0
        for child, child_row in active:
            pending = max(0, int(child_row["quantity"]) - int(child_row.get("filled_quantity") or 0))
            allocation = min(pending, max(0, desired - covered))
            changed_prices = child_row["trigger_price"] != config["trigger"] or child_row["price"] != config["limit"]
            if allocation != pending or changed_prices:
                child_row["cancelled_by_manager"] = allocation == 0
                if not self.mutate_child(child, child_row, profile,
                                         quantity=int(child_row.get("filled_quantity") or 0) + allocation if allocation else 0, config=config):
                    self.status(parent, "Failed", error="Stop-loss update is unconfirmed. Check the broker order book.")
                    return
                self.status(parent, "Active" if allocation else "Cancellation pending" if parent.mode == "live" or len(active) > 1 else "Cancelled", allocation,
                            error="Waiting for the broker to confirm the update." if parent.mode == "live" else None)
                return
            covered += allocation
        if desired > covered:
            child = self.new_child(parent, row, profile, desired - covered, children)
            if child is None or child.state != "accepted":
                self.status(parent, "Failed", covered, "Stop-loss submission failed or is unconfirmed. Check the broker order book.")
                return
            covered = desired
        triggered = stop_filled or any(child_row.get("triggered") or child_row.get("status") == "OPEN" for _, child_row in active)
        label = "Triggered" if triggered and config.get("enabled") else "Active" if covered else "Cancelled" if not config.get("enabled") or entry.get("status") in {"CANCELLED", "REJECTED"} or filled else "Waiting for fill"
        self.status(parent, label, covered)

    def change(self, parent, profile, config):
        children = [ticket for ticket in self.Ticket.query.filter_by(mode=parent.mode, broker_id=parent.broker_id).all()
                    if json.loads(ticket.order_json).get("parent_request_id") == parent.request_id]
        if any(child.state != "accepted" for child in children):
            raise ValueError("An earlier stop-loss action is unconfirmed. Check the broker order book before making another change.")
        row = json.loads(parent.order_json)
        old = row.get("stoploss_config") or {}
        if not config and not old:
            raise ValueError("No stop-loss is configured for this entry")
        average = float(row.get("average_price") or 0)
        if config and average and (config["trigger"] >= average if row["transaction_type"] == "BUY" else config["trigger"] <= average):
            raise ValueError("Stop-loss trigger must be below a BUY fill or above a SELL fill")
        row["stoploss_config"] = {**(config or old), "enabled": bool(config), "version": int(old.get("version", 0)) + 1}
        self.write(parent, row)
        self.tick(mode=parent.mode)
        return json.loads(parent.order_json).get("protection", {})

    def prepare_exit(self, profile, mode, exchange, symbol, product):
        """Cancel linked stops and entry remainders before an explicit net exit."""
        key = (exchange, symbol, product)
        with self.lock:
            tickets = self.Ticket.query.filter_by(mode=mode, broker_id=profile.id).all()
            parents = [ticket for ticket in tickets if identity(json.loads(ticket.order_json)) == key
                       and "stoploss_config" in json.loads(ticket.order_json)]
            for parent in parents:
                if parent.state != "accepted":
                    raise ValueError("An earlier order action is unconfirmed. Check the broker order book before exiting.")
                row = json.loads(parent.order_json)
                row["stoploss_config"]["enabled"] = False
                self.write(parent, row)
            self.tick(mode=mode)
            if mode == "live":
                orders = execution.fetch_orders(profile, kite=self.kite_for(profile) if profile.broker == "zerodha" else None)
                order_index = {str(row["order_id"]): row for row in orders}
            else:
                order_index = {ticket.order_id: json.loads(ticket.order_json) for ticket in tickets}
            for parent in parents:
                row = order_index.get(parent.order_id)
                if row and row.get("status") in PENDING:
                    row = {**json.loads(parent.order_json), **row}
                    if not self.mutate_child(parent, row, profile, quantity=0):
                        raise ValueError("Entry cancellation is unconfirmed. Check the broker order book before exiting.")
                children = [ticket for ticket in self.Ticket.query.filter_by(mode=mode, broker_id=profile.id).all()
                            if json.loads(ticket.order_json).get("parent_request_id") == parent.request_id]
                for child in children:
                    child_row = json.loads(child.order_json)
                    if child.state != "accepted" or child_row.get("status") in PENDING or child_row.get("pending_change"):
                        raise ValueError("Stop-loss cancellation is awaiting confirmation. Refresh and retry the position exit.")
                if row and row.get("status") in PENDING and mode == "live":
                    raise ValueError("Entry remainder cancellation is awaiting confirmation. Refresh and retry the position exit.")

    def start(self):
        def monitor():
            while True:
                with self.app.app_context():
                    try:
                        self.tick()
                    except Exception:
                        self.db.session.rollback()
                        self.app.logger.exception("Manual stop-loss monitor failed")
                    finally:
                        self.db.session.remove()
                self.wake.wait(2)
                self.wake.clear()
        thread = threading.Thread(target=monitor, name="manual-stoploss-monitor", daemon=True)
        thread.start()
        return thread
