import json
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from scripts.market_scan import get_candles


class CandleSnapshotCacheTests(unittest.TestCase):
    def setUp(self):
        get_candles.cache_clear()

    def tearDown(self):
        get_candles.cache_clear()

    def test_same_asset_and_timeframe_reuses_validated_snapshot(self):
        interval = 240
        interval_seconds = interval * 60
        current_open = int(datetime.now(timezone.utc).timestamp()) // interval_seconds * interval_seconds
        start = current_open - 61 * interval_seconds
        rows = []
        for index in range(61):
            open_time = start + index * interval_seconds
            rows.append([
                open_time, "100", "101", "99", "100", "100", "10", 100
            ])
        payload = {"error": [], "result": {"XXBTZUSD": rows, "last": 0}}
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(payload).encode()

        with patch("scripts.market_scan.urllib.request.urlopen", return_value=response) as urlopen:
            first = get_candles("BTCUSDT", interval)
            second = get_candles("BTCUSDT", interval)

        self.assertEqual(urlopen.call_count, 1)
        self.assertIs(first, second)
        self.assertGreaterEqual(len(first), 60)


if __name__ == "__main__":
    unittest.main()
