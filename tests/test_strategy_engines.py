import unittest

from scripts.strategy_engines import (
    accumulation_score, squeeze_score, reversal_score, combine_strategies
)


class StrategyEngineTests(unittest.TestCase):
    def test_accumulation_requires_three_observed_features(self):
        result = accumulation_score({"exchange_netflow_z": -1, "whale_net_accumulation_z": 1})
        self.assertIsNone(result.score)
        self.assertEqual(result.bias, "unavailable")

    def test_accumulation_detects_bullish_evidence(self):
        result = accumulation_score({
            "exchange_netflow_z": -2,
            "whale_net_accumulation_z": 2,
            "spot_taker_imbalance_pct": 1,
            "spot_relative_volume": 1.5,
        })
        self.assertIsNotNone(result.score)
        self.assertEqual(result.bias, "bullish")

    def test_squeeze_uses_crowding_and_liquidation_context(self):
        result = squeeze_score({
            "funding_rate_pct": -0.03,
            "open_interest_change_pct": 8,
            "long_liquidation_usd": 100,
            "short_liquidation_usd": 900,
            "price_breakout_atr": 1,
        })
        self.assertEqual(result.bias, "bullish")
        self.assertGreater(result.score, 0)

    def test_reversal_direction(self):
        result = reversal_score({
            "rsi_change": 8,
            "macd_histogram_change_pct": 1.5,
            "price_change_pct": 1,
            "reclaim_ema20": 1,
        })
        self.assertEqual(result.bias, "bullish")

    def test_invalid_values_are_missing_not_zero(self):
        result = reversal_score({
            "rsi_change": float("nan"),
            "macd_histogram_change_pct": 1,
            "price_change_pct": 1,
            "reclaim_ema20": 1,
        })
        self.assertEqual(result.coverage, 3)
        self.assertIn("rsi_change", result.missing)

    def test_combiner_requires_all_three_strategies(self):
        a = accumulation_score({"exchange_netflow_z": -2, "whale_net_accumulation_z": 2,
                                "spot_taker_imbalance_pct": 1})
        s = squeeze_score({"funding_rate_pct": -0.03, "open_interest_change_pct": 8,
                           "long_liquidation_usd": 100, "short_liquidation_usd": 900})
        self.assertIsNone(combine_strategies({"accumulation": a, "squeeze": s})["opportunity_score"])

    def test_combiner_equal_weights_and_flags_conflict(self):
        bullish = accumulation_score({"exchange_netflow_z": -2, "whale_net_accumulation_z": 2,
                                      "spot_taker_imbalance_pct": 1})
        bearish = reversal_score({"rsi_change": -8, "macd_histogram_change_pct": -1.5,
                                  "price_change_pct": -1})
        squeeze = squeeze_score({"funding_rate_pct": -0.03, "open_interest_change_pct": 8,
                                 "long_liquidation_usd": 100, "short_liquidation_usd": 900,
                                 "price_breakout_atr": 1})
        combined = combine_strategies({"accumulation": bullish, "squeeze": squeeze,
                                       "reversal": bearish})
        self.assertAlmostEqual(combined["opportunity_score"],
                               (bullish.score + squeeze.score + bearish.score) / 3, places=2)
        self.assertEqual(combined["bias"], "conflicting")


if __name__ == "__main__":
    unittest.main()
