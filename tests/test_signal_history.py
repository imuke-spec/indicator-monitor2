import json
import tempfile
import unittest
from pathlib import Path
from scripts.signal_history import update_history

class SignalHistoryTests(unittest.TestCase):
    def test_matures_forward_returns_without_lookahead(self):
        with tempfile.TemporaryDirectory() as directory:
            scan=Path(directory)/"scan.json"
            history=Path(directory)/"history.jsonl"
            def write(ts,price):
                scan.write_text(json.dumps({"generated_at":ts,"assets":[{"asset":"BTC","price_usd":price,"score":60}],
                    "shadow_signals":{"assets":{"BTC":{"reversal":{"status":"WATCH","direction":"bullish divergence watch","coverage":3}}}}}))
                return update_history(scan,history)
            write("2026-01-01T00:00:00Z",100)
            summary=write("2026-01-01T04:00:00Z",102)
            rows=[json.loads(x) for x in history.read_text().splitlines()]
            self.assertEqual(rows[0]["assets"]["BTC"]["outcomes"]["4h"]["forward_return_pct"],2.0)
            self.assertEqual(summary["assets"]["BTC"]["horizons"]["4h"]["directional"]["reversal"]["hit_rate_pct"],100.0)
    def test_duplicate_scan_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            scan=Path(directory)/"scan.json"; history=Path(directory)/"history.jsonl"
            scan.write_text(json.dumps({"generated_at":"2026-01-01T00:00:00Z","assets":[],"shadow_signals":{}}))
            update_history(scan,history); update_history(scan,history)
            self.assertEqual(len(history.read_text().splitlines()),1)

if __name__=="__main__": unittest.main()
