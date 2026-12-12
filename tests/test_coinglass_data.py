import unittest

from scripts.coinglass_data import fetch_asset_context, fetch_coinglass_snapshots


NOW = 1_800_000_000_000


class CoinGlassAdapterTests(unittest.TestCase):
    def test_missing_key_is_explicitly_unavailable(self):
        result = fetch_asset_context("BTC", api_key="", now_ms=NOW)
        self.assertFalse(result["configured"])
        self.assertFalse(result["features"])
        self.assertIn("provider", result["unavailable"])

    def test_parses_liquidations_exchange_balances_and_whales(self):
        def transport(url, headers=None, timeout=15):
            if "liquidation/exchange-list" in url:
                return {"code": "0", "data": [
                    {"exchange": "All", "longLiquidation_usd": "1200", "shortLiquidation_usd": "3400"}
                ]}
            if "exchange/balance/list" in url:
                return {"code": "0", "data": [
                    {"exchange_name": "Binance", "balance_change_1d": "-2.5"},
                    {"exchange_name": "Coinbase", "balance_change_1d": "0.5"},
                ]}
            if "whale-transfer" in url:
                return {"code": "0", "data": [
                    {"asset_symbol": "BTC", "amount_usd": "12000000",
                     "asset_quantity": "120", "from": "unknown wallet", "to": "Binance",
                     "blockchain_name": "bitcoin", "block_timestamp": NOW // 1000,
                     "transaction_hash": "abc"},
                    {"asset_symbol": "BTC", "amount_usd": "15000000",
                     "asset_quantity": "150", "from": "unknown wallet", "to": "unknown wallet",
                     "blockchain_name": "bitcoin", "block_timestamp": NOW // 1000,
                     "transaction_hash": "def"},
                ]}
            raise AssertionError(url)

        result = fetch_asset_context("BTC", "test-key", NOW, transport)
        self.assertEqual(result["features"]["long_liquidation_usd"], 1200)
        self.assertEqual(result["features"]["short_liquidation_usd"], 3400)
        self.assertAlmostEqual(result["features"]["exchange_netflow_1d"], -2.0)
        self.assertEqual(result["observations"]["whale_transfers_24h"]["count"], 2)
        self.assertEqual(result["observations"]["whale_transfers_24h"]["labelled_exchange_inflow_usd"], 12_000_000)
        self.assertEqual(result["observations"]["whale_transfers_24h"]["unclassified_count"], 1)

    def test_missing_liquidation_side_is_not_zero(self):
        def transport(url, headers=None, timeout=15):
            if "liquidation/exchange-list" in url:
                return {"code": "0", "data": [{"exchange": "All", "longLiquidation_usd": "10"}]}
            if "exchange/balance/list" in url:
                return {"code": "0", "data": [{"exchange_name": "Binance", "balance_change_1d": "1"}]}
            if "whale-transfer" in url:
                return {"code": "0", "data": []}
            raise AssertionError(url)
        result = fetch_asset_context("ETH", "test-key", NOW, transport)
        self.assertNotIn("long_liquidation_usd", result["features"])
        self.assertIn("liquidations_4h", result["unavailable"])

    def test_provider_business_error_is_preserved(self):
        def transport(url, headers=None, timeout=15):
            return {"code": "400", "msg": "API plan does not include this endpoint", "data": []}
        result = fetch_asset_context("BTC", "test-key", NOW, transport)
        self.assertIn("API plan does not include this endpoint", result["unavailable"]["liquidations_4h"])
        self.assertIn("API plan does not include this endpoint", result["unavailable"]["exchange_netflow_1d"])
        self.assertIn("API plan does not include this endpoint", result["unavailable"]["whale_transfers_24h"])

    def test_asset_failure_is_isolated(self):
        result = fetch_coinglass_snapshots(
            "test-key", NOW,
            lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("offline"))
        )
        self.assertEqual(set(result["assets"]), {"BTC", "ETH", "SOL"})
        self.assertTrue(all(not x["features"] for x in result["assets"].values()))

    def test_unknown_asset_rejected(self):
        with self.assertRaises(ValueError):
            fetch_asset_context("DOGE", "test-key", NOW, lambda *_a, **_k: None)


if __name__ == "__main__":
    unittest.main()
