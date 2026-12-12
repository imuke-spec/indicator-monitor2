import unittest

from scripts.public_market_data import fetch_asset_snapshot, fetch_market_snapshots


NOW = 1_800_000_000_000


def spot_rows():
    rows = []
    for i in range(8):
        open_ms = NOW - (8 - i) * 4 * 60 * 60 * 1000
        close_ms = open_ms + 4 * 60 * 60 * 1000 - 1
        # open, high, low, close, volume, close time, quote vol,
        # trades, taker buy base, taker buy quote, ignore
        rows.append([open_ms, "100", "101", "99", "100", "10",
                     close_ms, "1000", 100, "6", "600", "0"])
    return rows


class PublicMarketDataTests(unittest.TestCase):
    def test_maps_spot_funding_and_open_interest(self):
        def transport(url, timeout=12):
            if "/api/v3/klines" in url:
                return spot_rows()
            if "/premiumIndex" in url:
                return {"lastFundingRate": "0.0001", "time": NOW,
                        "nextFundingTime": NOW + 8 * 3600000}
            if "/openInterestHist" in url:
                return [
                    {"sumOpenInterestValue": "1000000", "timestamp": NOW - 4*3600000},
                    {"sumOpenInterestValue": "1100000", "timestamp": NOW},
                ]
            raise AssertionError(url)

        result = fetch_asset_snapshot("BTC", NOW, transport)
        self.assertAlmostEqual(result["features"]["spot_taker_imbalance_pct"], 20.0)
        self.assertAlmostEqual(result["features"]["funding_rate_pct"], 0.01)
        self.assertAlmostEqual(result["features"]["open_interest_change_pct"], 10.0)
        self.assertEqual(result["coverage"], "3/3 public Binance feature families fresh")

    def test_stale_data_is_not_a_usable_feature(self):
        def transport(url, timeout=12):
            if "/api/v3/klines" in url:
                return spot_rows()
            if "/premiumIndex" in url:
                return {"lastFundingRate": "0.0001", "time": NOW - 3600000,
                        "nextFundingTime": NOW + 7 * 3600000}
            if "/openInterestHist" in url:
                return [
                    {"sumOpenInterestValue": "100", "timestamp": NOW - 10*3600000},
                    {"sumOpenInterestValue": "110", "timestamp": NOW - 4*3600000},
                ]
            raise AssertionError(url)

        result = fetch_asset_snapshot("ETH", NOW, transport)
        self.assertNotIn("funding_rate_pct", result["features"])
        self.assertIn("funding_rate_pct", result["unavailable"])
        self.assertNotIn("open_interest_change_pct", result["features"])

    def test_one_endpoint_failure_does_not_erase_other_features(self):
        def transport(url, timeout=12):
            if "/api/v3/klines" in url:
                raise RuntimeError("spot down")
            if "/premiumIndex" in url:
                return {"lastFundingRate": "0.0002", "time": NOW,
                        "nextFundingTime": NOW + 8 * 3600000}
            if "/openInterestHist" in url:
                return [
                    {"sumOpenInterestValue": "100", "timestamp": NOW - 4*3600000},
                    {"sumOpenInterestValue": "120", "timestamp": NOW},
                ]
            raise AssertionError(url)

        result = fetch_asset_snapshot("SOL", NOW, transport)
        self.assertNotIn("spot_taker_imbalance_pct", result["features"])
        self.assertIn("funding_rate_pct", result["features"])
        self.assertIn("open_interest_change_pct", result["features"])

    def test_unknown_asset_rejected(self):
        with self.assertRaises(ValueError):
            fetch_asset_snapshot("DOGE", NOW, lambda *_args, **_kwargs: None)

    def test_batch_isolates_asset_failures(self):
        result = fetch_market_snapshots(NOW, lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("offline")))
        self.assertEqual(set(result["assets"]), {"BTC", "ETH", "SOL"})
        self.assertTrue(all(not row["features"] for row in result["assets"].values()))


if __name__ == "__main__":
    unittest.main()
