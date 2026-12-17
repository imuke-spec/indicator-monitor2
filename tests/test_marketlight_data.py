import unittest
import time
from scripts.marketlight_data import fetch_marketlight_snapshots

class MarketlightTests(unittest.TestCase):
    def fixture(self, url, headers=None, timeout=15):
        if "/liquidations/summary" in url:
            return {"fromMs":1000,"toMs":2000,"bySymbol":[{"symbol":"BTCUSDT","long":100,"short":200},{"symbol":"ETHUSDT","long":300,"short":400},{"symbol":"SOLUSDT","long":500,"short":600}]}
        if "/api/public/derivatives" in url:
            asset=url.split("base=")[1]
            return {"base":asset,"updatedMs":2000,
                "oi":{"total":1000,"change1h":0.01,"change4h":0.02,"change24h":0.03,"asOfMs":1900,
                      "byExchange":[{"exchange":"binance","symbol":asset+"USDT","usd":1000,"change1h":0.01,"change4h":0.02,"change24h":0.03,"asOfMs":1900}]},
                "funding":{"byExchange":[{"exchange":"binance","symbol":asset+"USDT","rate":0.0001,"intervalHours":8,"nextFundingMs":3000,"avg24h":0.0002}]}}
        if "/bt/api/public/long-short" in url:
            return {"updatedMs":2000,"bases":{a:{"byExchange":[{"exchange":"binance","symbol":a+"USDT","ratio":1.5,"longPct":60,"t":1900,"change24h":0.1}]} for a in ("BTC","ETH","SOL")}}
        if "/api/v5/rubik/stat/contracts/long-short-account-ratio" in url:
            return {"data":[{"ts":str(int(time.time()*1000)),"ratio":"1.25"}]}
        raise AssertionError(url)

    def test_parses_all_assets_and_derivatives_feeds(self):
        result=fetch_marketlight_snapshots(self.fixture)
        self.assertEqual(result["assets"]["BTC"]["liquidations_4h"]["total_usd"],300)
        self.assertEqual(result["assets"]["ETH"]["open_interest"]["total_usd"],1000)
        self.assertEqual(result["assets"]["SOL"]["funding"]["by_exchange"][0]["interval_hours"],8)
        self.assertEqual(result["assets"]["BTC"]["long_short"]["by_exchange"][0]["ratio"],1.5)
        self.assertEqual(result["request_count"],5)
        self.assertEqual(result["license"],"CC BY 4.0")

    def test_missing_rows_are_unavailable_not_zero(self):
        def sparse(url, headers=None, timeout=15):
            if "/liquidations/summary" in url: return {"bySymbol":[{"symbol":"BTCUSDT","long":1,"short":2}]}
            if "/derivatives" in url: return {"oi":{"byExchange":[]},"funding":{"byExchange":[]}}
            if "/long-short-account-ratio" in url: return {"data":[]}
            return {"bases":{"BTC":{"byExchange":[]},"ETH":{"byExchange":[]},"SOL":{"byExchange":[]}}}
        result=fetch_marketlight_snapshots(sparse)
        self.assertFalse(result["assets"]["ETH"]["available"])
        self.assertIsNone(result["assets"]["ETH"]["open_interest"])
        self.assertIn("long_short",result["assets"]["ETH"]["unavailable"])

    def test_okx_fallback_supplies_long_short_when_marketlight_has_no_rows(self):
        def sparse_with_okx(url, headers=None, timeout=15):
            if "/liquidations/summary" in url:
                return {"bySymbol":[]}
            if "/derivatives" in url:
                return {"oi":{"byExchange":[]},"funding":{"byExchange":[]}}
            if "/bt/api/public/long-short" in url:
                return {"bases":{}}
            if "/api/v5/rubik/stat/contracts/long-short-account-ratio" in url:
                return {"data":[{"ts":str(int(time.time()*1000)),"ratio":"1.25"}]}
            raise AssertionError(url)

        result=fetch_marketlight_snapshots(sparse_with_okx)
        row=result["assets"]["BTC"]["long_short"]["by_exchange"][0]
        self.assertEqual(row["exchange"],"okx")
        self.assertEqual(row["ratio"],1.25)
        self.assertAlmostEqual(row["long_pct"],55.5555,places=3)

    def test_provider_errors_are_visible_without_breaking_other_feeds(self):
        def busy(url, headers=None, timeout=15):
            if "/derivatives" in url: return {"error":"busy","message":"retry later"}
            if "/bt/api/public/long-short" in url: return {"bases":{}}
            if "/api/v5/rubik/stat/contracts/long-short-account-ratio" in url: return {"data":[{"ts":str(int(time.time()*1000)),"ratio":"1.2"}]}
            return {"bySymbol":[]}
        result=fetch_marketlight_snapshots(busy)
        self.assertIn("Marketlight busy",result["assets"]["BTC"]["unavailable"]["derivatives"])
        self.assertTrue(result["assets"]["BTC"]["available"])
        self.assertEqual(result["assets"]["BTC"]["long_short"]["by_exchange"][0]["exchange"],"okx")

if __name__=="__main__": unittest.main()
