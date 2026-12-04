import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from dashboard_backend.instrument_catalog import InstrumentCatalog, normalize_instruments


def feed(exchange):
    return 'tradingsymbol,name,instrument_type,exchange,segment,expiry,strike,lot_size\n' + (
        f'{exchange}CALL,NIFTY,CE,{exchange},{exchange}-OPT,2026-10-29,25000,25\n'
        f'{exchange}PUT,NIFTY,PE,{exchange},{exchange}-OPT,2026-10-29,25000,25\n'
        f'{exchange}FUT,NIFTY,FUT,{exchange},{exchange}-FUT,2026-10-29,0,25\n'
        'WRONG,Other,EQ,OTHER,OTHER,,,1\n'
    )


class InstrumentCatalogTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.catalog = InstrumentCatalog(self.directory.name)

    @patch('dashboard_backend.instrument_catalog.requests.get')
    def test_exchange_cache_persists_and_is_shared_across_concurrent_searches(self, get):
        get.side_effect = lambda url, **kwargs: Mock(text=feed(url.rsplit('/', 1)[-1]))
        for exchange in ('NFO', 'BFO'):
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(self.catalog.get, [exchange] * 4))
            self.assertEqual(len(results[0]), 3)
            self.assertEqual({item['exchange'] for item in results[0]}, {exchange})
            self.assertEqual({item['category'] for item in results[0]}, {'CE', 'PE', 'FUT'})
            self.assertEqual(results[0][0]['lotSize'], 25)
        self.assertEqual(get.call_count, 2)
        restarted = InstrumentCatalog(self.directory.name)
        self.assertEqual(restarted.get('NFO'), self.catalog.get('NFO'))
        self.assertEqual(get.call_count, 2)

    @patch('dashboard_backend.instrument_catalog.requests.get')
    def test_empty_response_is_not_cached_and_retries(self, get):
        get.return_value = Mock(text='tradingsymbol,exchange\n')
        with self.assertRaisesRegex(ValueError, 'no usable symbols'):
            self.catalog.get('NFO')
        self.assertFalse(self.catalog.memory)
        get.return_value = Mock(text=feed('NFO'))
        self.assertEqual(len(self.catalog.get('NFO')), 3)
        self.assertEqual(get.call_count, 2)

    @patch('dashboard_backend.instrument_catalog.requests.get')
    def test_expired_and_wrong_exchange_disk_caches_are_replaced(self, get):
        get.return_value = Mock(text=feed('NFO'))
        path = Path(self.directory.name) / 'nfo.json'
        path.write_text(json.dumps({'exchange': 'BFO', 'loadedAt': 9999999999,
                                    'symbols': [{'exchange': 'BFO', 'symbol': 'BAD', 'category': 'CE'}]}))
        self.assertEqual(len(self.catalog.get('NFO')), 3)
        payload = json.loads(path.read_text())
        payload['loadedAt'] = 0
        path.write_text(json.dumps(payload))
        self.assertEqual(len(InstrumentCatalog(self.directory.name).get('NFO')), 3)
        self.assertEqual(get.call_count, 2)

    def test_cash_instruments_and_unknown_types_are_categorized(self):
        rows = normalize_instruments([
            dict(tradingsymbol='ABC', exchange='NSE', instrument_type='EQ'),
            dict(tradingsymbol='NIFTY 50', exchange='NSE', segment='INDICES'),
            dict(tradingsymbol='BOND', exchange='NSE', instrument_type='BOND'),
        ], 'NSE')
        self.assertEqual({row['category'] for row in rows}, {'EQ', 'INDEX', 'OTHER'})


if __name__ == '__main__':
    unittest.main()
