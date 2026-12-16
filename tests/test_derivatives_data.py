import unittest
from scripts.derivatives_data import fetch_derivatives_snapshots

class DerivativesDataTests(unittest.TestCase):
    def test_public_binance_and_bybit_data_are_kept_per_venue(self):
        def transport(url):
            symbol = next((x for x in ("BTCUSDT", "ETHUSDT", "SOLUSDT") if x in url), "BTCUSDT")
            if "premiumIndex" in url:
                return {"lastFundingRate": "0.0001", "markPrice": "100", "time": 1797060000000}
            if "openInterestHist" in url:
                return [{"sumOpenInterestValue":"1000"},{"sumOpenInterestValue":"1100"}]
            if "openInterest?" in url:
                return {"openInterest":"10","time":1797060000000}
            if "takerlongshortRatio" in url:
                return [{"timestamp":1797060000000,"buySellRatio":"1.2","buyVol":"60","sellVol":"50"}]
            if "/tickers?" in url:
                return {"retCode":0,"result":{"list":[{"fundingRate":"0.0002","openInterestValue":"2000"}]}}
            if "/open-interest?" in url:
                return {"retCode":0,"result":{"list":[{"openInterest":"20"},{"openInterest":"22"}]}}
            if "/account-ratio?" in url:
                return {"retCode":0,"result":{"list":[{"timestamp":1797060000000,"buyRatio":"0.6","sellRatio":"0.4"}]}}
            raise AssertionError(url)
        result = fetch_derivatives_snapshots("2026-12-12T07:00:00Z", transport)
        self.assertEqual(result["provider"], "Binance + Bybit public APIs")
        btc = result["assets"]["BTC"]
        self.assertEqual([x["exchange"] for x in btc["venues"]], ["BINANCE", "BYBIT"])
        self.assertEqual(btc["exchange"], "BINANCE")
        self.assertAlmostEqual(btc["features"]["funding_rate"], 0.0001)
        self.assertAlmostEqual(btc["features"]["open_interest_change_pct"], 10.0)
        self.assertEqual(btc["histories"]["long_short_ratio_history_4h"][-1]["r"], 1.2)
        self.assertNotIn("liquidation_history_4h", btc["histories"])

    def test_provider_failures_remain_unavailable_not_neutral(self):
        def unavailable(url):
            raise RuntimeError("HTTP 429")
        result = fetch_derivatives_snapshots("2026-12-12T07:00:00Z", unavailable)
        for asset in ("BTC", "ETH", "SOL"):
            row = result["assets"][asset]
            self.assertFalse(row["available"])
            self.assertEqual(row["features"], {})
            self.assertTrue(row["unavailable"])

if __name__ == "__main__":
    unittest.main()
