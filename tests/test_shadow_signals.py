import unittest
from scripts.shadow_signals import build_shadow_signals


class ShadowSignalTests(unittest.TestCase):
    def fixture(self):
        return {
            "assets": [{"asset": "BTC", "momentum_24h_pct": -2.0, "rsi14": 32.0}],
            "public_market_data": {"assets": {"BTC": {
                "features": {"spot_taker_imbalance_pct": 3.0},
                "observations": {"spot_taker_imbalance_pct": {"age_seconds": 600}}
            }}},
            "derivatives_fallback": {"assets": {"BTC": {
                "funding": {"venue": "Bybit", "rate_pct": 0.02, "observed_ms": 1797065880000},
                "open_interest": {"venue": "OKX", "usd": 123456789, "observed_ms": 1797065880000}
            }}},
        }

    def test_shadow_signals_are_not_scores_or_whale_claims(self):
        result = build_shadow_signals(self.fixture(), "2026-12-12T09:00:00Z")
        btc = result["assets"]["BTC"]
        self.assertEqual(result["mode"], "shadow_only")
        self.assertFalse(result["scores_influenced"])
        self.assertEqual(btc["accumulation"]["status"], "INSUFFICIENT DATA")
        self.assertEqual(btc["squeeze"]["status"], "INSUFFICIENT DATA")
        self.assertEqual(btc["squeeze"]["direction"], "unavailable")
        self.assertEqual(btc["reversal"]["direction"], "bullish divergence watch")

    def test_missing_data_remains_unavailable_for_all_assets(self):
        result = build_shadow_signals({}, "2026-12-12T09:00:00Z")
        for asset in ("BTC", "ETH", "SOL"):
            self.assertEqual(result["assets"][asset]["accumulation"]["status"], "INSUFFICIENT DATA")
            self.assertEqual(result["assets"][asset]["squeeze"]["status"], "INSUFFICIENT DATA")
            self.assertEqual(result["assets"][asset]["reversal"]["status"], "INSUFFICIENT DATA")

    def test_stale_positioning_does_not_count_as_coverage(self):
        data = self.fixture()
        data["derivatives_fallback"]["assets"]["BTC"]["funding"]["observed_ms"] = 1
        data["derivatives_fallback"]["assets"]["BTC"]["open_interest"]["observed_ms"] = 1
        result = build_shadow_signals(data, "2026-12-12T09:00:00Z")
        self.assertEqual(result["assets"]["BTC"]["squeeze"]["status"], "INSUFFICIENT DATA")

    def test_marketlight_liquidations_and_funding_are_used(self):
        data = self.fixture()
        data["marketlight_data"] = {"liquidations_window": {"to_ms": 1797066000000},
            "assets": {"BTC": {
                "available": True,
                "liquidations_4h": {"long_usd": 1000, "short_usd": 2000, "to_ms": 1797066000000},
                "funding": {"by_exchange": [{"exchange": "Binance", "rate": 0.0001, "rate_ms": 1797065880000}]},
                "long_short": {"by_exchange": [{"exchange": "Binance", "ratio": 2.2, "timestamp_ms": 1797065880000}]},
                "open_interest": {"total_usd": 1000000, "as_of_ms": 1797065880000}
            }}}
        result = build_shadow_signals(data, "2026-12-12T09:00:00Z")
        btc = result["assets"]["BTC"]
        self.assertEqual(btc["squeeze"]["status"], "POSITIONING WATCH")
        self.assertEqual(btc["data_quality"]["derivatives_long_short_age_minutes"], 2.0)
        self.assertTrue(any("liquidations" in x.lower() for x in btc["squeeze"]["evidence"]))

    def test_blockmetric_flow_is_observation_only_not_accumulation(self):
        data = self.fixture()
        data["blockmetric_data"] = {"assets": {"BTC": {
            "configured": True,
            "movement_summary_24h": {
                "labelled_exchange_inflow_usd": 2000000,
                "labelled_exchange_outflow_usd": 500000,
                "items": [{"timestamp_utc": "2026-12-12T08:30:00Z", "usd": 2500000, "type": "exchange_in"}]
            }
        }}}
        result = build_shadow_signals(data, "2026-12-12T09:00:00Z")
        signal = result["assets"]["BTC"]["accumulation"]
        self.assertEqual(signal["status"], "FLOW OBSERVATION ONLY")
        self.assertEqual(signal["direction"], "net exchange inflow")
        self.assertIn("not proof", signal["notes"][0])

    def test_no_blockmetric_data_means_unavailable(self):
        result = build_shadow_signals({}, "2026-12-12T09:00:00Z")
        self.assertEqual(result["assets"]["BTC"]["accumulation"]["status"], "INSUFFICIENT DATA")



if __name__ == "__main__":
    unittest.main()
