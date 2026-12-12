import unittest

from scripts.market_scan import rsi

from scripts.intelligence_primitives import (
    completed_candles,
    confidence_score,
    equal_priority_opportunity,
    validate_candles,
)


def candle(ts, o=10, h=12, low=9, close=11, volume=100):
    return {
        "open_time": ts, "open": o, "high": h,
        "low": low, "close": close, "volume": volume,
    }


class CandleValidationTests(unittest.TestCase):
    def test_accepts_valid_rows(self):
        result = validate_candles([candle(1000), candle(2000)])
        self.assertEqual(len(result.valid), 2)
        self.assertEqual(result.rejected, 0)

    def test_rejects_bad_ohlc_and_negative_volume(self):
        result = validate_candles([
            candle(1000, h=8),
            candle(2000, volume=-1),
        ])
        self.assertEqual(len(result.valid), 0)
        self.assertEqual(result.rejected, 2)

    def test_rejects_duplicate_and_out_of_order_timestamps(self):
        result = validate_candles([
            candle(2000), candle(2000), candle(1000)
        ])
        self.assertEqual(result.duplicate_timestamps, 1)
        self.assertEqual(result.out_of_order, 1)
        self.assertEqual(len(result.valid), 1)

    def test_rejects_non_finite_values(self):
        result = validate_candles([candle(1000, close=float("nan"))])
        self.assertEqual(result.rejected, 1)


class CompletedCandleTests(unittest.TestCase):
    def test_excludes_still_open_candle(self):
        rows = [candle(0), candle(3600000), candle(7200000)]
        result = completed_candles(rows, 3600000, 7200000)
        self.assertEqual([x["open_time"] for x in result], [0, 3600000])

    def test_requires_positive_interval(self):
        with self.assertRaises(ValueError):
            completed_candles([], 0, 1000)


class ScoringTests(unittest.TestCase):
    def test_equal_weight_average(self):
        self.assertEqual(
            equal_priority_opportunity({
                "accumulation": 90, "squeeze": 60, "reversal": 30
            }),
            60.0,
        )

    def test_missing_strategy_does_not_redistribute_weight(self):
        self.assertIsNone(equal_priority_opportunity({
            "accumulation": 90, "squeeze": 60, "reversal": None
        }))

    def test_out_of_range_scores_are_unavailable(self):
        self.assertIsNone(equal_priority_opportunity({
            "accumulation": 110, "squeeze": 60, "reversal": 30
        }))

    def test_confidence_is_separate_and_bounded(self):
        self.assertEqual(confidence_score(100, 3, 100), 100.0)
        self.assertIsNone(confidence_score(None, 3, 100))
        self.assertIsNone(confidence_score(80, -1, 80))


class WilderRsiTests(unittest.TestCase):
    def test_constant_series_returns_neutral_rsi(self):
        self.assertEqual(rsi([100.0] * 20), 50.0)

    def test_monotonic_rise_returns_100(self):
        self.assertEqual(rsi([float(x) for x in range(1, 21)]), 100.0)

    def test_monotonic_fall_returns_zero(self):
        self.assertEqual(rsi([float(x) for x in range(20, 0, -1)]), 0.0)

    def test_requires_sufficient_history(self):
        with self.assertRaises(ValueError):
            rsi([1.0] * 14)


if __name__ == "__main__":
    unittest.main()
