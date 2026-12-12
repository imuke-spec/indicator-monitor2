import unittest
from scripts.coinalyze_data import fetch_coinalyze_snapshots

class CoinalyzeTests(unittest.TestCase):
    def test_selects_supported_markets_and_parses_all_feeds(self):
        calls=[]
        def transport(url, headers=None, timeout=15):
            calls.append((url,headers))
            if "/exchanges" in url:
                return [{"code":"A","name":"BINANCE"},{"code":"6","name":"BYBIT"},{"code":"9","name":"OKX"}]
            if "future-markets" in url:
                return [
                    {"symbol":"BTCUSDT_PERP.BINANCE","base_asset":"BTC","quote_asset":"USDT","exchange":"A","is_perpetual":True,"margined":"STABLE"},
                    {"symbol":"ETHUSDT_PERP.BYBIT","base_asset":"ETH","quote_asset":"USDT","exchange":"6","is_perpetual":True,"margined":"STABLE"},
                    {"symbol":"SOLUSDT_PERP.OKX","base_asset":"SOL","quote_asset":"USDT","exchange":"9","is_perpetual":True,"margined":"STABLE"},
                    {"symbol":"BTCUSDT_PERP.BYBIT","base_asset":"BTC","quote_asset":"USDT","exchange":"6","is_perpetual":True,"margined":"STABLE"}]
            if "open-interest" in url: return [{"symbol":"BTCUSDT_PERP.BINANCE","value":1000000,"update":1797060000}]
            if "funding-rate" in url and "predicted" not in url: return [{"symbol":"BTCUSDT_PERP.BINANCE","value":0.0001,"update":1797060000}]
            if "predicted-funding-rate" in url: return [{"symbol":"BTCUSDT_PERP.BINANCE","value":0.0002,"update":1797060000}]
            if "liquidation-history" in url: return [{"symbol":"BTCUSDT_PERP.BINANCE","history":[{"t":1797060000,"l":100,"s":200}]}]
            if "long-short-ratio-history" in url: return [{"symbol":"BTCUSDT_PERP.BINANCE","history":[{"t":1797060000,"r":1.2,"l":0.55,"s":0.45}]}]
            raise AssertionError(url)
        result=fetch_coinalyze_snapshots("2026-12-12T07:00:00Z","fixture-key",transport)
        self.assertTrue(result["authenticated"])
        self.assertEqual(result["request_count"],7)
        self.assertEqual(result["assets"]["BTC"]["exchange"],"BINANCE")
        self.assertEqual([x["exchange"] for x in result["assets"]["BTC"]["venues"]],["BINANCE","BYBIT"])
        self.assertEqual(result["venue_market_counts"]["BTC"],2)
        self.assertEqual(result["assets"]["ETH"]["exchange"],"BYBIT")
        self.assertEqual(result["assets"]["SOL"]["exchange"],"OKX")
        self.assertEqual(result["assets"]["BTC"]["features"]["open_interest_usd"],1000000)
        self.assertEqual(result["assets"]["BTC"]["features"]["funding_rate"],0.0001)
        self.assertEqual(len(calls),7)
        self.assertTrue(all(x[1]["api_key"]=="fixture-key" for x in calls))

    def test_missing_key_makes_no_calls(self):
        def forbidden(*a,**k): raise AssertionError("must not call")
        result=fetch_coinalyze_snapshots("2026-12-12T07:00:00Z",None,forbidden)
        self.assertFalse(result["configured"])
        self.assertEqual(result["assets"]["BTC"]["available"],False)

    def test_failed_endpoint_is_isolated(self):
        def transport(url,headers=None,timeout=15):
            if "future-markets" in url:
                return [{"symbol":"BTCUSDT_PERP.BINANCE","base_asset":"BTC","quote_asset":"USDT","exchange":"BINANCE","is_perpetual":True,"margined":"STABLE"}]
            if "open-interest" in url: raise RuntimeError("401 invalid key")
            return []
        result=fetch_coinalyze_snapshots("2026-12-12T07:00:00Z","fixture-key",transport)
        self.assertIn("open-interest",result["unavailable"])
        self.assertEqual(result["assets"]["BTC"]["features"],{})

class CoinalyzeRetryTests(unittest.TestCase):
    def test_429_is_retried_with_backoff_then_succeeds(self):
        from urllib.error import HTTPError
        from scripts import coinalyze_data as cz
        calls, sleeps = [], []
        def transport(url, headers=None, timeout=15):
            calls.append(url)
            if len(calls) < 3:
                raise HTTPError(url, 429, "Too Many Requests", {}, None)
            return []
        old = cz._sleep
        cz._backoff_used[0] = 0.0
        cz._sleep = sleeps.append
        try:
            self.assertEqual(cz._get("exchanges", {}, "k", transport), [])
        finally:
            cz._sleep = old
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleeps, [3.0, 8.0])

    def test_persistent_429_gives_up(self):
        from urllib.error import HTTPError
        from scripts import coinalyze_data as cz
        def transport(url, headers=None, timeout=15):
            raise HTTPError(url, 429, "Too Many Requests", {}, None)
        old = cz._sleep
        cz._sleep = lambda s: None
        try:
            with self.assertRaises(HTTPError):
                cz._get("exchanges", {}, "k", transport)
        finally:
            cz._sleep = old

    def test_total_backoff_budget_stops_retrying(self):
        from urllib.error import HTTPError
        from scripts import coinalyze_data as cz
        slept = []
        def transport(url, headers=None, timeout=15):
            raise HTTPError(url, 429, "Too Many Requests", {}, None)
        old = cz._sleep
        cz._sleep = slept.append
        cz._backoff_used[0] = cz.MAX_TOTAL_BACKOFF - 1.0
        try:
            with self.assertRaises(HTTPError):
                cz._get("exchanges", {}, "k", transport)
        finally:
            cz._sleep = old
            cz._backoff_used[0] = 0.0
        self.assertEqual(slept, [])


if __name__=="__main__": unittest.main()
