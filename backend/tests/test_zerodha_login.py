"""Regression checks for broker identity surviving concurrent dashboard responses."""
import ast
from datetime import datetime
from pathlib import Path
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from flask import Flask, redirect, request, session, url_for
from dashboard_backend.zerodha_login import login_redirect, callback_broker_id, clear_login_cookie


class ZerodhaLoginTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.secret_key = 'test-secret'
        self.app.config['SESSION_COOKIE_SECURE'] = True
        self.brokers = {
            i: SimpleNamespace(id=i, name=name, broker='zerodha', api_key=f'key{i}', secret_key=f'secret{i}',
                               access_token_enc=None, zerodha_user_id=None, initialized_at=None)
            for i, name in ((1, 'shivapp'), (3, 'amit'))
        }
        self.kites = {i: Mock() for i in self.brokers}
        for i, kite in self.kites.items():
            kite.login_url.return_value = f'https://kite.zerodha.com/connect/login?api_key=key{i}&v=3'
            kite.generate_session.return_value = dict(access_token=f'token{i}', user_id=f'user{i}')
        self.commit = Mock()
        namespace = dict(app=self.app, login_required=lambda fn: fn, session=session, request=request,
                         redirect=redirect, url_for=url_for, Broker=object,
                         db=SimpleNamespace(get_or_404=lambda model, broker_id: self.brokers[broker_id],
                                            session=SimpleNamespace(get=lambda model, broker_id: self.brokers.get(broker_id), commit=self.commit)),
                         KiteConnect=lambda api_key: self.kites[int(api_key[3:])],
                         _configure_kite=lambda client: client,
                         login_redirect=login_redirect, callback_broker_id=callback_broker_id,
                         clear_login_cookie=clear_login_cookie, datetime=datetime, _encrypt=lambda token: 'encrypted:' + token,
                         broker_health_lock=threading.Lock(), broker_health={}, _restart_strategies_for_refreshed_broker=Mock())
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'dashboard_backend' / 'app.py').read_text())
        routes = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name in {'initialize_broker', 'broker_callback'}]
        exec(compile(ast.Module(body=routes, type_ignores=[]), 'auth_routes', 'exec'), namespace)
        self.app.add_url_rule('/', 'dashboard', lambda: 'Dashboard')
        self.client = self.app.test_client()

    def initialize(self, broker_id=3):
        response = self.client.get(f'/brokers/{broker_id}/initialize', base_url='https://localhost')
        params = parse_qs(urlsplit(response.location).query)
        self.assertEqual(params['api_key'], [f'key{broker_id}'])
        state = parse_qs(params['redirect_params'][0])['auth_state'][0]
        cookie = response.headers['Set-Cookie']
        self.assertIn('Secure', cookie)
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=Lax', cookie)
        self.assertIn('Path=/broker/callback', cookie)
        return state

    def callback(self, state, token='request-token'):
        return self.client.get('/broker/callback', query_string={'auth_state': state, 'request_token': token}, base_url='https://localhost')

    def error(self, response):
        return parse_qs(urlsplit(response.location).query)['broker_error'][0]

    def test_amit_survives_lost_profile_session_state(self):
        state = self.initialize()
        with self.client.session_transaction() as browser_session:
            browser_session.clear()
            browser_session['admin'] = True
        response = self.callback(state)
        self.assertIn('broker_ready=1', response.location)
        self.assertEqual(self.brokers[3].access_token_enc, 'encrypted:token3')
        self.assertIsNone(self.brokers[1].access_token_enc)
        self.kites[3].generate_session.assert_called_once_with('request-token', api_secret='secret3')
        self.assertIsNone(self.client.get_cookie('shiv_zerodha_login_3', path='/broker/callback'))

    def test_overlapping_profiles_remain_separate(self):
        amit = self.initialize(3)
        shiv = self.initialize(1)
        self.assertIn('broker_ready=1', self.callback(amit).location)
        self.assertIn('broker_ready=1', self.callback(shiv).location)
        self.assertEqual(self.brokers[3].access_token_enc, 'encrypted:token3')
        self.assertEqual(self.brokers[1].access_token_enc, 'encrypted:token1')

    def test_tampered_state_cannot_select_a_profile(self):
        state = self.initialize()
        response = self.callback('invalid.' + state)
        self.assertIn('invalid', self.error(response))
        self.kites[3].generate_session.assert_not_called()

    def test_callback_must_use_the_same_browser(self):
        state = self.initialize()
        self.client.delete_cookie('shiv_zerodha_login_3', path='/broker/callback')
        self.assertIn('same browser', self.error(self.callback(state)))
        self.kites[3].generate_session.assert_not_called()

    def test_missing_token_does_not_consume_the_login_attempt(self):
        state = self.initialize()
        self.assertIn('request token', self.error(self.callback(state, token='')))
        self.assertIn('broker_ready=1', self.callback(state).location)

    def test_expired_state_is_rejected(self):
        with patch('time.time', return_value=1000000):
            state = self.initialize()
        with patch('time.time', return_value=1000601):
            self.assertIn('expired', self.error(self.callback(state)))
        self.kites[3].generate_session.assert_not_called()

    def test_successful_callback_cannot_be_replayed(self):
        state = self.initialize()
        self.callback(state)
        self.assertIn('session was lost', self.error(self.callback(state)))
        self.kites[3].generate_session.assert_called_once()

    def test_legacy_login_can_finish_and_missing_session_has_specific_error(self):
        with self.client.session_transaction() as browser_session:
            browser_session['zerodha_broker_id'] = 3
        response = self.client.get('/broker/callback?request_token=old-flow-token', base_url='https://localhost')
        self.assertIn('broker_ready=1', response.location)
        response = self.client.get('/broker/callback?request_token=missing-flow-token', base_url='https://localhost')
        self.assertIn('login session was lost', self.error(response))


if __name__ == '__main__':
    unittest.main()
