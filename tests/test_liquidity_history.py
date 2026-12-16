import importlib.util
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "scripts" / "build_liquidity_history.py"
spec = importlib.util.spec_from_file_location("liquidity", MODULE)
liquidity = importlib.util.module_from_spec(spec)
spec.loader.exec_module(liquidity)

class LiquidityHistoryTests(unittest.TestCase):
    def test_score_uses_only_observations_available_by_signal_date(self):
        meta = {"id": "M2SL", "direction": 1, "window": 90, "factor": 8}
        obs = [
            {"date": "2024-01-01", "value": 100.0},
            {"date": "2024-04-01", "value": 110.0},
            {"date": "2024-07-01", "value": 999.0},
        ]
        dates = [x["date"] for x in obs]
        result = liquidity.score_one(meta, obs, dates, "2024-06-30")
        self.assertIsNotNone(result)
        self.assertEqual(result["latest"], 110.0)
        self.assertEqual(result["latest_date"], "2024-04-01")

    def test_missing_source_is_excluded_not_filled_with_neutral(self):
        data = {
            "WALCL": [{"date": "2024-01-01", "value": 100.0}, {"date": "2024-04-01", "value": 105.0}],
            "M2SL": [{"date": "2024-01-01", "value": 100.0}, {"date": "2024-04-01", "value": 102.0}],
        }
        indexes = {k: [x["date"] for x in v] for k, v in data.items()}
        composite = liquidity.composite_for_day("2024-04-01", data, indexes)
        self.assertIsNotNone(composite)
        self.assertEqual(composite["coverage"], 50)
        self.assertNotIn("STABLE", composite["components"])

    def test_backtest_uses_prior_day_signal(self):
        history = []
        start = liquidity.date(2022, 1, 1)
        price = 100.0
        for i in range(420):
            d = start + liquidity.timedelta(days=i)
            price *= 1.001
            history.append({
                "date": d.isoformat(), "score": 70.0,
                "btc_close": round(price, 6), "sma200": 90.0,
            })
        result = liquidity.build_backtest(history)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["strategy"]["market_exposure_pct"], 100.0)
        self.assertAlmostEqual(result["strategy"]["total_return_pct"], result["buy_and_hold"]["total_return_pct"], places=5)

if __name__ == "__main__":
    unittest.main()
