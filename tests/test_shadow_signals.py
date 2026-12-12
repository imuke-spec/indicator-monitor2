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
            "coinalyze_data": {"configured": True, "assets": {"BTC": {
                "symbol": "BTCUSDT.6", "exchange": "BYBIT",
                "features": {"funding_rate": 0.0002},
                "source_updates": {"funding_rate": 1797065880000},
                "histories": {
                    "long_short_ratio_history_4h": [{"t": 1797062400, "r": 2.4}],
                    "liquidation_history_4h": [{"t": 1797062400, "l": 1000, "s": 100}]
                }
            }}},
            "coinglass_data": {"configured": True, "assets": {"BTC": {"observations": {}}}}
        }

    def test_shadow_signals_are_not_scores_or_whale_claims(self):
        result = build_shadow_signals(self.fixture(), "2026-12-12T09:00:00Z")
        btc = result["assets"]["BTC"]
        self.assertEqual(result["mode"], "shadow_only")
        self.assertFalse(result["scores_influenced"])
        self.assertEqual(btc["accumulation"]["status"], "INSUFFICIENT DATA")
        self.assertEqual(btc["squeeze"]["status"], "POSITIONING WATCH")
        self.assertIn("crowded long", " ".join(btc["squeeze"]["evidence"]))
        self.assertEqual(btc["reversal"]["direction"], "bullish divergence watch")

    def test_missing_data_remains_unavailable_for_all_assets(self):
        result = build_shadow_signals({}, "2026-12-12T09:00:00Z")
        for asset in ("BTC", "ETH", "SOL"):
            self.assertEqual(result["assets"][asset]["accumulation"]["status"], "INSUFFICIENT DATA")
            self.assertEqual(result["assets"][asset]["squeeze"]["status"], "INSUFFICIENT DATA")
            self.assertEqual(result["assets"][asset]["reversal"]["status"], "INSUFFICIENT DATA")

    def test_stale_positioning_does_not_count_as_coverage(self):
        data = self.fixture()
        data["coinalyze_data"]["assets"]["BTC"]["source_updates"]["funding_rate"] = 1
        data["coinalyze_data"]["assets"]["BTC"]["histories"]["long_short_ratio_history_4h"] = [{"t": 1, "r": 2.4}]
        result = build_shadow_signals(data, "2026-12-12T09:00:00Z")
        self.assertEqual(result["assets"]["BTC"]["squeeze"]["status"], "INSUFFICIENT DATA")


if __name__ == "__main__":
    unittest.main()
