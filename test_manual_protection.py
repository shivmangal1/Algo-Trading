import json
from datetime import datetime
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from flask import Flask, jsonify
from flask_sqlalchemy import SQLAlchemy

from dashboard_backend.manual_trading import register_manual_trading
from dashboard_backend.manual_protection import ManualProtection, stoploss_settings


class FakeKite:
    def __init__(self):
        self.rows = []
        self.price = 100.0
        self.auto_fill = True
        self.fail_stop = False
        self.modifications = []
        self.cancellations = []

    def ltp(self, keys):
        return {key: {"last_price": self.price} for key in keys}

    def place_order(self, **order):
        if order['order_type'] == 'SL' and self.fail_stop:
            raise TimeoutError('response lost')
        order = dict(order)
        order.update(order_id=str(len(self.rows) + 1), status='TRIGGER PENDING' if order['order_type'] == 'SL' else 'OPEN',
                     order_timestamp=datetime.now(ZoneInfo('Asia/Kolkata')).isoformat(), filled_quantity=0, average_price=0)
        if order['order_type'] == 'MARKET' and self.auto_fill:
            order.update(status='COMPLETE', filled_quantity=order['quantity'], average_price=self.price)
        self.rows.append(order)
        return order['order_id']

    def orders(self):
        return [dict(row) for row in self.rows]

    def positions(self):
        positions = {}
        for row in self.rows:
            key = row['exchange'], row['tradingsymbol'], row['product']
            position = positions.setdefault(key, {key: row[key] for key in ('exchange', 'tradingsymbol', 'product')})
            position['quantity'] = position.get('quantity', 0) + row['filled_quantity'] * (1 if row['transaction_type'] == 'BUY' else -1)
        return {'net': list(positions.values())}

    def modify_order(self, order_id, **updates):
        self.modifications.append((order_id, updates))
        row = next(row for row in self.rows if row['order_id'] == order_id)
        row.update({key: value for key, value in updates.items() if key != 'variety'})
        return order_id

    def cancel_order(self, order_id, **kwargs):
        self.cancellations.append(order_id)
        next(row for row in self.rows if row['order_id'] == order_id)['status'] = 'CANCELLED'
        return order_id


class ManualProtectionTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(SQLALCHEMY_DATABASE_URI='sqlite://', SQLALCHEMY_TRACK_MODIFICATIONS=False, TESTING=True)
        self.db = SQLAlchemy(self.app)
        db = self.db

        class Broker(db.Model):
            id = db.Column(db.Integer, primary_key=True)
            broker = db.Column(db.String)
            access_token = db.Column(db.String)
            credentials = {'finalToken': 'test', 'sid': 'test', 'baseUrl': 'test'}

        self.Broker = Broker
        self.kite = FakeKite()
        self.Ticket = register_manual_trading(self.app, db, Broker, lambda profile: self.kite, lambda fn: fn,
                                              ZoneInfo('Asia/Kolkata'), lambda: [],
                                              live_positions_for=lambda profile: self.kite.positions()['net'])
        @self.app.get('/api/books')
        def books():
            return jsonify(orders=self.kite.orders(), trades=[], positions=[], broker={'id': 1})
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        db.session.add(Broker(id=1, broker='zerodha', access_token='test'))
        db.session.commit()
        self.client = self.app.test_client()
        self.manager = self.app.extensions['manual_protection']

    def tearDown(self):
        self.db.session.remove()
        self.context.pop()

    def submit(self, **updates):
        payload = dict(mode='paper', brokerId=1, tradingsymbol='TESTFUT', exchange='NFO', product='NRML',
                       transaction_type='BUY', quantity=5, order_type='MARKET', requestId='test-request-001',
                       stoploss_price=90, stoploss_limit_price=89)
        payload.update(updates)
        return self.client.post('/api/manual-orders', json=payload)

    def entries(self):
        return [row for row in self.Ticket.query.all() if not json.loads(row.order_json).get('parent_request_id')]

    def children(self):
        return [row for row in self.Ticket.query.all() if json.loads(row.order_json).get('parent_request_id')]

    def protection(self):
        return json.loads(self.entries()[0].order_json)['protection']

    def test_price_validation_rejects_bad_config_before_any_entry(self):
        for updates in ({'stoploss_price': -1}, {'stoploss_price': True}, {'stoploss_price': float('inf')},
                        {'stoploss_price': 0, 'stoploss_limit_price': 89}, {'stoploss_limit_price': 91}):
            self.assertEqual(self.submit(**updates).status_code, 400)
        self.assertEqual(self.Ticket.query.count(), 0)
        self.assertEqual(stoploss_settings({'stoploss_price': 90}, 'BUY')['limit'], 90)

    def test_disabled_stoploss_does_not_create_protection_even_with_saved_prices(self):
        response = self.submit(stoploss_enabled=False)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json['protection'])
        self.manager.tick()
        self.assertEqual(self.children(), [])
        self.assertNotIn('stoploss_config', json.loads(self.entries()[0].order_json))

    def test_enabled_stoploss_requires_a_trigger_and_boolean_toggle(self):
        for updates in ({'stoploss_enabled': True, 'stoploss_price': 0, 'stoploss_limit_price': 0},
                        {'stoploss_enabled': 'true'}, {'stoploss_enabled': 1}):
            self.assertEqual(self.submit(**updates).status_code, 400)
        self.assertEqual(self.Ticket.query.count(), 0)
        self.assertEqual(self.submit(stoploss_enabled=True).json['protection']['status'], 'Active')

    def test_paper_long_and_short_trigger_and_close_without_duplicate_stops(self):
        for side, trigger, limit, crossed in [('BUY', 90, 89, 90), ('SELL', 110, 111, 110)]:
            with self.subTest(side=side):
                self.Ticket.query.delete(); self.db.session.commit()
                self.kite.price = 100
                response = self.submit(transaction_type=side, stoploss_price=trigger, stoploss_limit_price=limit)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json['protection']['status'], 'Active')
                self.manager.tick(); self.manager.tick()
                self.assertEqual(len(self.children()), 1)
                stop = json.loads(self.children()[0].order_json)
                self.assertEqual(stop['transaction_type'], 'SELL' if side == 'BUY' else 'BUY')
                self.assertEqual(stop['quantity'], 5)
                self.kite.price = crossed
                response = self.client.get('/api/books')
                self.assertEqual(self.protection()['status'], 'Triggered')
                self.assertEqual(response.json['positions'], [])
                entry = next(row for row in response.json['orders'] if row.get('manual_entry'))
                self.assertEqual(entry['protection']['status'], 'Triggered')
                self.assertEqual(entry['stoploss'], trigger)

    def test_unfilled_limit_waits_and_repeated_entry_request_is_idempotent(self):
        response = self.submit(order_type='LIMIT', price=97)
        self.assertEqual(response.json['protection']['status'], 'Waiting for fill')
        self.assertEqual(self.children(), [])
        self.kite.price = 97
        self.client.get('/api/books')
        self.assertEqual(len(self.children()), 1)
        self.assertEqual(self.submit(order_type='LIMIT', price=97).status_code, 200)
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(len(self.children()), 1)

    def test_gap_past_stop_limit_keeps_exit_pending_instead_of_claiming_a_fill(self):
        self.submit()
        self.kite.price = 85
        self.client.get('/api/books')
        row = json.loads(self.children()[0].order_json)
        self.assertEqual(row['status'], 'OPEN')
        self.assertTrue(row['triggered'])
        self.assertEqual(row['filled_quantity'], 0)
        self.assertEqual(self.protection()['status'], 'Triggered')
        self.assertEqual(self.manager.paper_positions([dict(json.loads(t.order_json), broker_id=1) for t in self.Ticket.query.all()], self.manager.now()[:10])[0][0]['quantity'], 5)

    def test_live_partial_fills_protect_only_filled_units_and_never_duplicate(self):
        self.kite.auto_fill = False
        self.assertEqual(self.submit(mode='live', quantity=10).status_code, 200)
        self.assertEqual(self.children(), [])
        self.kite.rows[0].update(filled_quantity=4, average_price=100)
        self.manager.tick()
        self.assertEqual(self.kite.rows[1]['quantity'], 4)
        self.kite.rows[0].update(filled_quantity=10, status='COMPLETE')
        self.manager.tick(); self.manager.tick()
        self.assertEqual([row['quantity'] for row in self.kite.rows[1:]], [4, 6])
        self.assertEqual(self.protection()['quantity'], 10)
        self.assertEqual(len(self.children()), 2)

    def test_live_modify_cancel_and_restart_use_existing_exit_orders(self):
        entry_id = self.submit(mode='live').json['orderId']
        response = self.client.put(f'/api/manual-orders/{entry_id}/stoploss', json=dict(mode='live', brokerId=1, stoploss_price=85, stoploss_limit_price=84))
        self.assertEqual(response.status_code, 200)
        self.manager.tick()
        self.assertEqual(self.kite.rows[1]['trigger_price'], 85)
        self.assertEqual(len(self.kite.modifications), 1)
        self.manager = ManualProtection(self.app, self.db, self.Ticket, self.Broker, self.manager.kite_for,
            self.manager.positions_for, self.manager.quotes_for, self.manager.quote_price, self.manager.now,
            self.manager.paper_fill, self.manager.paper_positions, self.manager.lock)
        self.manager.tick()
        self.assertEqual(len(self.kite.rows), 2)
        response = self.client.delete(f'/api/manual-orders/{entry_id}/stoploss', json=dict(mode='live', brokerId=1))
        self.assertEqual(response.status_code, 200)
        self.manager.tick(); self.manager.tick()
        self.assertEqual(self.kite.rows[1]['status'], 'CANCELLED')
        self.assertEqual(self.protection()['status'], 'Cancelled')
        self.assertEqual(len(self.kite.cancellations), 1)
        self.assertEqual(len(self.kite.rows), 2)

    def test_unknown_submission_is_visible_and_never_retried(self):
        self.kite.fail_stop = True
        response = self.submit(mode='live')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json['ok'])
        self.assertEqual(response.json['protection']['status'], 'Failed')
        self.manager.tick(); self.manager.tick()
        self.assertEqual(len(self.children()), 1)
        self.assertEqual(self.children()[0].state, 'unknown')
        entry_id = self.entries()[0].order_id
        response = self.client.put(f'/api/manual-orders/{entry_id}/stoploss', json=dict(mode='live', brokerId=1, stoploss_price=85))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(len(self.children()), 1)

    def test_manual_net_exit_cancels_paper_protection_and_entry_remainders(self):
        self.submit()
        profile = self.db.session.get(self.Broker, 1)
        self.manager.prepare_exit(profile, 'paper', 'NFO', 'TESTFUT', 'NRML')
        self.assertEqual(json.loads(self.children()[0].order_json)['status'], 'CANCELLED')
        self.assertFalse(json.loads(self.entries()[0].order_json)['stoploss_config']['enabled'])
        self.manager.tick()
        self.assertEqual(len(self.children()), 1)

    def test_external_live_exit_reduces_protection_and_does_not_rearm_old_entries(self):
        self.submit(mode='live')
        self.kite.place_order(tradingsymbol='TESTFUT', exchange='NFO', product='NRML', transaction_type='SELL', quantity=5, order_type='MARKET')
        self.manager.tick(); self.manager.tick()
        self.assertEqual(self.kite.rows[1]['status'], 'CANCELLED')
        self.kite.place_order(tradingsymbol='TESTFUT', exchange='NFO', product='NRML', transaction_type='BUY', quantity=5, order_type='MARKET')
        self.manager.tick(); self.manager.tick()
        self.assertEqual(len(self.children()), 1)

    def test_invalid_stop_direction_is_reported_after_fill_without_submitting_exit(self):
        response = self.submit(mode='live', stoploss_price=110, stoploss_limit_price=109)
        self.assertEqual(response.json['protection']['status'], 'Failed')
        self.assertEqual(self.children(), [])
        entry_id = response.json['orderId']
        response = self.client.put(f'/api/manual-orders/{entry_id}/stoploss', json=dict(mode='live', brokerId=1, stoploss_price=90, stoploss_limit_price=89))
        self.assertEqual(response.json['protection']['status'], 'Active')
        self.assertEqual(len(self.children()), 1)

    def test_paper_stoploss_can_be_modified_and_cancelled_before_entry_fills(self):
        entry_id = self.submit(order_type='LIMIT', price=97).json['orderId']
        response = self.client.put(f'/api/manual-orders/{entry_id}/stoploss', json=dict(mode='paper', brokerId=1, stoploss_price=85, stoploss_limit_price=84))
        self.assertEqual(response.json['protection']['status'], 'Waiting for fill')
        self.client.delete(f'/api/manual-orders/{entry_id}/stoploss', json=dict(mode='paper', brokerId=1))
        self.kite.price = 97
        self.manager.tick()
        self.assertEqual(self.children(), [])
        self.assertEqual(self.protection()['status'], 'Cancelled')

    def test_manual_live_exit_waits_for_cancel_confirmation_and_cancels_partial_entry(self):
        self.kite.auto_fill = False
        self.submit(mode='live', quantity=10)
        self.kite.rows[0].update(filled_quantity=4, average_price=100)
        self.manager.tick()
        profile = self.db.session.get(self.Broker, 1)
        with self.assertRaisesRegex(ValueError, 'awaiting confirmation'):
            self.manager.prepare_exit(profile, 'live', 'NFO', 'TESTFUT', 'NRML')
        self.manager.tick()
        self.manager.prepare_exit(profile, 'live', 'NFO', 'TESTFUT', 'NRML')
        self.assertEqual([row['status'] for row in self.kite.rows], ['CANCELLED', 'CANCELLED'])
        self.assertEqual(len(self.kite.cancellations), 2)

    def test_durable_child_intent_prevents_duplicate_creation(self):
        self.submit(mode='live')
        parent = self.entries()[0]
        self.assertIsNone(self.manager.new_child(parent, json.loads(parent.order_json), self.db.session.get(self.Broker, 1), 5, []))
        self.assertEqual(len(self.kite.rows), 2)
        self.assertEqual(len(self.children()), 1)

    def test_snapshot_failure_does_not_cancel_or_duplicate_existing_protection(self):
        self.submit(mode='live')
        with patch.object(self.kite, 'positions', side_effect=TimeoutError()):
            self.manager.tick()
        self.assertEqual(self.protection()['status'], 'Failed')
        self.assertEqual(self.kite.cancellations, [])
        self.manager.tick()
        self.assertEqual(self.protection()['status'], 'Active')
        self.assertEqual(len(self.kite.rows), 2)

    def test_kotak_live_stop_limit_uses_the_existing_broker_wire_adapter(self):
        profile = self.db.session.get(self.Broker, 1)
        profile.broker = 'kotak'; self.db.session.commit()
        def wire(profile, path, body=None):
            if path == '/quick/order/rule/ms/place':
                return {'stat': 'ok', 'nOrdNo': self.kite.place_order(tradingsymbol=body['ts'], exchange='NFO',
                    product=body['pc'], transaction_type='BUY' if body['tt'] == 'B' else 'SELL', quantity=int(body['qt']),
                    order_type={'MKT': 'MARKET', 'SL': 'SL'}[body['pt']], price=float(body['pr']), trigger_price=float(body['tp']))}
            if path == '/quick/user/orders':
                return {'stat': 'ok', 'data': [dict(nOrdNo=row['order_id'], exSeg='nse_fo', trdSym=row['tradingsymbol'],
                    prod=row['product'], trnsTp='B' if row['transaction_type'] == 'BUY' else 'S', qty=row['quantity'],
                    fldQty=row['filled_quantity'], prcTp='MKT' if row['order_type'] == 'MARKET' else 'SL',
                    prc=row['price'], trgPrc=row['trigger_price'], ordSt=row['status'], avgPrc=row['average_price']) for row in self.kite.rows]}
            self.fail(f'Unexpected Kotak request: {path}')
        with patch('dashboard_backend.manual_orders._kotak_request', side_effect=wire) as requests:
            response = self.submit(mode='live')
            self.manager.tick()
            self.assertEqual(response.json['protection']['status'], 'Active')
            stop = self.kite.rows[1]
            self.assertEqual((stop['order_type'], stop['transaction_type'], stop['trigger_price'], stop['price']), ('SL', 'SELL', 90, 89))
            self.assertEqual(sum(call.args[1] == '/quick/order/rule/ms/place' for call in requests.call_args_list), 2)


if __name__ == '__main__':
    unittest.main()
