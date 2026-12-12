import unittest
from scripts.blockmetric_data import fetch_blockmetric_snapshots

class BlockmetricAdapterTests(unittest.TestCase):
    def test_parses_screener_liquidations_and_movements(self):
        calls = []
        def transport(url, headers=None, timeout=15):
            calls.append(url)
            if "/screener?" in url:
                return {"data": [
                    {"coin": "BTC", "mark": 50000, "oiUsd": 1000000, "oiChange24h": 0.04,
                     "fundingApr": 0.12, "liq24hLongUsd": 200, "liq24hShortUsd": 300},
                    {"coin": "ETH", "mark": 2500, "oiUsd": 500000},
                    {"coin": "SOL", "mark": 100, "oiUsd": 100000}],
                    "meta": {"updatedAt": "2026-12-12T06:00:00Z", "source": "fixture"}}
            if "/liquidations/summary?" in url:
                return {"data": {"byCoin": [
                    {"coin": "BTC", "longUsd": 200, "shortUsd": 300, "count": 4},
                    {"coin": "ETH", "longUsd": 10, "shortUsd": 20, "count": 2}],
                    "coveredSince": "2026-12-11T00:00:00Z"},
                    "meta": {"updatedAt": "2026-12-12T06:00:00Z"}}
            if "/movements?" in url:
                return {"data": [
                    {"id": "m1", "ts": "2026-12-12T05:00:00Z", "type": "exchange_in", "asset": "BTC", "usd": 2000000, "title": "BTC to exchange"},
                    {"id": "m2", "ts": "2026-12-12T05:10:00Z", "type": "exchange_out", "asset": "WBTC", "usd": 500000, "title": "WBTC from exchange"},
                    {"id": "m3", "ts": "2026-12-12T05:20:00Z", "type": "exchange_in", "asset": "ETH", "usd": 1000000, "title": "ETH to exchange"}],
                    "meta": {"updatedAt": "2026-12-12T06:00:00Z"}}
            raise AssertionError(url)
        result = fetch_blockmetric_snapshots("2026-12-12T06:01:00Z", transport, api_key="fixture-key", allow_public_display=True)
        self.assertEqual(len(calls), 3)
        btc = result["assets"]["BTC"]
        self.assertEqual(btc["features"]["oiUsd"], 1000000)
        self.assertEqual(btc["liquidation_summary_24h"]["longUsd"], 200)
        self.assertEqual(btc["movement_summary_24h"]["labelled_exchange_inflow_usd"], 2000000)
        self.assertEqual(btc["movement_summary_24h"]["labelled_exchange_outflow_usd"], 500000)
        self.assertEqual(len(btc["movement_summary_24h"]["items"]), 2)
        self.assertNotIn("address", str(btc["movement_summary_24h"]))

    def test_endpoint_failures_are_isolated(self):
        def transport(url, headers=None, timeout=15):
            if "/screener?" in url:
                return {"error": {"code": "service_busy", "message": "retry later"}}
            if "/liquidations/summary?" in url:
                return {"data": {"byCoin": [{"coin": "BTC", "longUsd": 1, "shortUsd": 2, "count": 1}]}, "meta": {}}
            if "/movements?" in url:
                return {"data": [], "meta": {}}
            raise AssertionError(url)
        result = fetch_blockmetric_snapshots("2026-12-12T06:01:00Z", transport, api_key="fixture-key", allow_public_display=True)
        self.assertIn("screener", result["unavailable"])
        self.assertIsNone(result["assets"]["BTC"]["screener"])
        self.assertIsNotNone(result["assets"]["BTC"]["liquidation_summary_24h"])

    def test_no_key_never_calls_provider(self):
        def forbidden(*_args, **_kwargs):
            raise AssertionError("provider must not be called without a key")
        result = fetch_blockmetric_snapshots("2026-12-12T06:01:00Z", forbidden)
        self.assertEqual(result["request_count"], 0)
        self.assertIn("BLOCKMETRIC_API_KEY", result["unavailable"]["provider"])

    def test_invalid_envelope_is_reported(self):
        result = fetch_blockmetric_snapshots("2026-12-12T06:01:00Z", lambda *_a, **_k: {"data": []}, api_key="fixture-key", allow_public_display=True)
        self.assertIn("meta envelope", result["unavailable"]["screener"])

if __name__ == "__main__":
    unittest.main()
