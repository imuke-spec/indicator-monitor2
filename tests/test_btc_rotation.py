import unittest
from datetime import datetime, timezone, timedelta
from scripts.btc_rotation import live_candidate, confirmed_state, run_backtest, run_ema_macd_sma200_backtest, toros_product_model


class BTCRotationTests(unittest.TestCase):
    def scan(self, *, daily=110, daily_ema=100, price=120, ema20=110,
             ema50=100, momentum=2, flow=1, flow_age=600):
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "assets": [{"asset": "BTC", "price_usd": price, "ema20": ema20,
                        "ema50": ema50, "momentum_24h_pct": momentum,
                        "accumulation": {"daily_close_usd": daily, "ema20_daily": daily_ema}}],
            "public_market_data": {"assets": {"BTC": {
                "features": {"spot_taker_imbalance_pct": flow},
                "observations": {"spot_taker_imbalance_pct": {
                    "age_seconds": flow_age, "stale": False}}
            }}}
        }

    def test_live_candidate_requires_all_fresh_bullish_inputs(self):
        self.assertTrue(live_candidate(self.scan())["entry_candidate"])
        self.assertFalse(live_candidate(self.scan(flow=-1))["entry_candidate"])
        self.assertFalse(live_candidate(self.scan(flow_age=40000))["entry_candidate"])
        self.assertFalse(live_candidate(self.scan(momentum=-1))["entry_candidate"])

    def test_missing_daily_data_never_becomes_bullish(self):
        scan = self.scan()
        scan["assets"][0]["accumulation"] = {}
        self.assertFalse(live_candidate(scan)["entry_candidate"])

    def test_two_consecutive_scans_required(self):
        now = datetime.now(timezone.utc)
        candidate = {"scan_fresh": True, "entry_candidate": True, "exit_candidate": False}
        first = confirmed_state(candidate, [], now.isoformat())
        self.assertEqual(first["entry_streak"], 1)
        prior = [{"timestamp": (now - timedelta(hours=4)).isoformat(),
                  "entry_candidate": True, "entry_streak": 1, "exit_candidate": False}]
        second = confirmed_state(candidate, prior, now.isoformat())
        self.assertEqual(second["entry_streak"], 2)
        self.assertIn("VALIDATION PENDING", second["state"])

    def test_backtest_is_labelled_proxy_and_returns_metrics(self):
        candles = [{"close": 100 + i * 2} for i in range(100)]
        result = run_backtest(candles)
        self.assertIn("PROXY", result["status"])
        self.assertIn("total_return_pct", result["buy_and_hold"])
        self.assertIn("max_drawdown_pct", result["rotation_2x_proxy"])
        self.assertIn("historical spot taker flow", result["assumptions"]["excluded"])


    def test_ema_macd_sma200_backtest_compounds_in_confirmed_uptrend(self):
        candles = [{"close": 100 * (1.005 ** i)} for i in range(420)]
        result = run_ema_macd_sma200_backtest(candles)
        self.assertIn("EXPLORATORY", result["status"])
        self.assertGreater(result["rotation_2x"]["total_return_pct"],
                           result["buy_and_hold"]["total_return_pct"])
        self.assertGreater(result["days_at_2x"], 0)
        self.assertEqual(result["warmup_days"], 200)

    def test_ema_macd_sma200_backtest_rejects_short_history(self):
        result = run_ema_macd_sma200_backtest([{"close": 100 + i} for i in range(250)])
        self.assertEqual(result["status"], "INSUFFICIENT HISTORY")

    def test_toros_product_model_uses_verified_static_terms_and_fails_closed(self):
        product = toros_product_model()
        self.assertEqual(product["selected"], "BTCBULL2X")
        self.assertEqual(product["chain"], "Arbitrum")
        self.assertAlmostEqual(product["round_trip_trade_fee_pct"], 0.4)
        self.assertEqual(product["nav_status"], "NOT CONNECTED")
        self.assertIn("NO PRODUCT BACKTEST", product["backtest_status"])

    def test_backtest_refuses_short_history(self):
        self.assertEqual(run_backtest([{"close": 100 + i} for i in range(20)])["status"],
                         "INSUFFICIENT HISTORY")


if __name__ == "__main__":
    unittest.main()
