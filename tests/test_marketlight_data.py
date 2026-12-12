import unittest
from scripts.marketlight_data import fetch_marketlight_snapshots

class MarketlightTests(unittest.TestCase):
    def test_parses_btc_eth_sol_liquidation_summary(self):
        def transport(url, headers=None, timeout=15):
            return {"fromMs":1000,"toMs":2000,"bySymbol":[{"symbol":"BTCUSDT","long":100,"short":200},{"symbol":"ETHUSDT","long":300,"short":400},{"symbol":"SOLUSDT","long":500,"short":600}]}
        result=fetch_marketlight_snapshots(transport)
        self.assertEqual(result["assets"]["BTC"]["liquidations_4h"]["total_usd"],300)
        self.assertEqual(result["assets"]["ETH"]["liquidations_4h"]["long_usd"],300)
        self.assertEqual(result["assets"]["SOL"]["liquidations_4h"]["short_usd"],600)
        self.assertEqual(result["license"],"CC BY 4.0")
    def test_missing_asset_is_not_zero(self):
        result=fetch_marketlight_snapshots(lambda *a,**k:{"bySymbol":[{"symbol":"BTCUSDT","long":1,"short":2}]})
        self.assertFalse(result["assets"]["ETH"]["available"])
        self.assertIn("liquidations_4h",result["assets"]["ETH"]["unavailable"])
    def test_provider_error_is_visible(self):
        result=fetch_marketlight_snapshots(lambda *a,**k:{"error":"busy","message":"retry later"})
        self.assertIn("Marketlight busy",result["assets"]["BTC"]["unavailable"]["liquidations_4h"])

if __name__=="__main__": unittest.main()
