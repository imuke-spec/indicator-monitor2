import unittest
from urllib.error import HTTPError
from scripts import derivatives_fallback as df


def okx_transport(url, body=None):
    if "funding-rate" in url:
        return {"data": [{"fundingRate": "0.0001", "fundingTime": "1000000000", "nextFundingTime": str(1000000000 + 8 * 3600000), "ts": "5"}]}
    if "open-interest" in url:
        return {"data": [{"oiUsd": "123456.5", "ts": "6"}]}
    raise HTTPError(url, 403, "blocked", {}, None)


class DerivativesFallbackTests(unittest.TestCase):
    def test_okx_first_with_interval_and_venue_label(self):
        r = df.fetch_derivatives_fallback("2026-01-01T00:00:00+00:00", transport=okx_transport)
        btc = r["assets"]["BTC"]
        self.assertEqual(btc["funding"]["venue"], "OKX")
        self.assertAlmostEqual(btc["funding"]["rate_pct"], 0.01)
        self.assertEqual(btc["funding"]["interval_hours"], 8.0)
        self.assertEqual(btc["open_interest"], {"venue": "OKX", "usd": 123456.5, "observed_ms": 6.0})

    def test_falls_back_to_hyperliquid_when_okx_blocked(self):
        def transport(url, body=None):
            if "hyperliquid" in url:
                return [{"universe": [{"name": "BTC"}, {"name": "ETH"}, {"name": "SOL"}]},
                        [{"funding": "0.00001", "openInterest": "10", "markPx": "50000"}] * 3]
            raise HTTPError(url, 451, "geo", {}, None)
        r = df.fetch_derivatives_fallback(transport=transport)
        sol = r["assets"]["SOL"]
        self.assertEqual(sol["funding"]["venue"], "Hyperliquid")
        self.assertAlmostEqual(sol["funding"]["rate_pct"], 0.001)
        self.assertEqual(sol["funding"]["interval_hours"], 1)
        self.assertEqual(sol["open_interest"]["usd"], 500000.0)

    def test_everything_blocked_stays_missing_not_zero(self):
        def transport(url, body=None):
            raise HTTPError(url, 403, "no", {}, None)
        r = df.fetch_derivatives_fallback(transport=transport)
        for asset in df.ASSETS:
            self.assertIsNone(r["assets"][asset]["funding"])
            self.assertIsNone(r["assets"][asset]["open_interest"])
            self.assertTrue(r["assets"][asset]["unavailable"])

    def test_retries_429_with_backoff(self):
        calls, sleeps = [], []
        def transport(url, body=None):
            calls.append(url)
            if len(calls) < 3:
                raise HTTPError(url, 429, "slow down", {}, None)
            return {"ok": 1}
        old = df._sleep
        df._sleep = sleeps.append
        try:
            self.assertEqual(df._call(transport, "u"), {"ok": 1})
        finally:
            df._sleep = old
        self.assertEqual(sleeps, [2.0, 5.0])

    def test_non_429_is_not_retried(self):
        calls = []
        def transport(url, body=None):
            calls.append(1)
            raise HTTPError(url, 403, "no", {}, None)
        with self.assertRaises(HTTPError):
            df._call(transport, "u")
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
