import unittest
from datetime import datetime, timezone

from scripts.orderbook_intelligence import normalize_book, summarize_book, fetch_asset_orderbook


class OrderbookIntelligenceTests(unittest.TestCase):
    def test_normalizes_exchange_schemas(self):
        self.assertEqual(normalize_book("kraken", {"result": {"XXBTZUSD": {"bids": [["99", "2", "1"]], "asks": [["101", "3", "1"]]}, "last": "123"}}),
                         ([(99.0, 2.0)], [(101.0, 3.0)]))
        self.assertEqual(normalize_book("okx", {"data": [{"bids": [["99", "2"]], "asks": [["101", "3"]]}]})[0],
                         [(99.0, 2.0)])
        self.assertEqual(normalize_book("gateio", {"bids": [["99", "2"]], "asks": [["101", "3"]]})[1],
                         [(101.0, 3.0)])
        self.assertEqual(normalize_book("coinbase", {"bids": [["99", "2"]], "asks": [["101", "3"]]})[0],
                         [(99.0, 2.0)])

    def test_depth_and_spread_are_calculated(self):
        result = summarize_book([["99", "10"], ["98", "5"]], [["101", "4"], ["102", "8"]])
        self.assertGreater(result["spread_bps"], 0)
        self.assertGreater(result["bid_depth_1pct_usd"], 0)
        self.assertLess(result["depth_imbalance"], 1)
        self.assertIn("cancelled", result["interpretation"])

    def test_bad_or_crossed_books_rejected(self):
        with self.assertRaises(ValueError):
            summarize_book([], [["101", "1"]])
        with self.assertRaises(ValueError):
            summarize_book([["102", "1"]], [["101", "1"]])

    def test_partial_failures_preserve_available_venues(self):
        def transport(url, timeout=12):
            if "okx" in url:
                return {"data": [{"bids": [["99", "10"]], "asks": [["101", "4"]]}]}
            raise RuntimeError("unavailable")
        result = fetch_asset_orderbook("BTC", transport,
                                       datetime(2026, 1, 1, tzinfo=timezone.utc))
        self.assertEqual(len(result["observations"]), 2)
        self.assertIn("kraken_spot", result["unavailable"])
        self.assertIn("gateio_spot", result["unavailable"])
        self.assertEqual(result["cross_venue_bias"], "BID_HEAVY")

    def test_all_missing_is_explicit_not_fabricated(self):
        result = fetch_asset_orderbook("SOL", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("offline")))
        self.assertEqual(result["coverage"], "0/5 order-book endpoints")
        self.assertIsNone(result["cross_venue_depth_imbalance"])


if __name__ == "__main__":
    unittest.main()
