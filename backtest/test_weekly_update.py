"""Regression tests for parsing, quote periods and publishing state."""
import datetime as dt
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fetcher
import update

FIXTURE = (ROOT / "backtest/fixtures/ddr4-dec11.html").read_text(encoding="utf-8")


class WeeklyUpdateTests(unittest.TestCase):
    def test_historical_replay_and_daily_quote(self):
        quotes = fetcher.parse_ddr4(FIXTURE)
        self.assertIn((dt.date(2026, 12, 10), 40.61), quotes)
        historical = fetcher.weekly_spot(quotes, dt.date(2026, 12, 7))
        self.assertEqual((historical["latest"], historical["prev"], historical["weeks_down"]),
                         (42.06, 43.32, 4))
        current = fetcher.weekly_spot(quotes, dt.date(2026, 12, 14))
        self.assertEqual((current["latest_date"], current["latest"], current["prev"], current["weeks_down"]),
                         ("2026-12-08", 40.80, 42.06, 5))

    def test_missing_conflicting_or_rounded_table_fails(self):
        for bad in (FIXTURE.split("<thead>")[0],
                    FIXTURE.replace("</tbody>", "<tr><td>Dec 10, 2026</td><td>$47.00</td><td></td></tr></tbody>"),
                    FIXTURE.replace("$40.61", "$41")):
            with self.subTest(bad=bad[-160:]), self.assertRaises(ValueError):
                fetcher.parse_ddr4(bad)

    def test_one_update_then_no_repeat_or_stale_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            hist, out = (Path(tmp) / name for name in ("hist.json", "out.json"))
            old = json.loads((ROOT / "data/history_v3.json").read_text(encoding="utf-8"))
            # Reconstruct only fields read by the scoring state from before the Dec 7 correction.
            old["weekly"] = [w for w in old["weekly"] if w["period"] < "2026-12-07"]
            old["streak_carryover"] = [0, 34, 26, 0, 26]
            old["last_phase"] = "扩张期"
            old.pop("last_spot_asof", None)
            hist.write_text(json.dumps(old), encoding="utf-8")
            with patch.multiple(update, HIST=str(hist), OUT=str(out)), \
                 patch.dict("os.environ", {"DISABLE_LLM_NOTE": "1"}), \
                 patch.object(update, "bj_today", side_effect=[
                     "2026-12-07", "2026-12-07", "2026-12-14", "2026-12-15", "2026-12-21"]), \
                 patch.object(fetcher, "_get", return_value=FIXTURE), \
                 patch.object(fetcher, "fetch_equity", return_value={"price": 42.88, "high_52w": 81.34}), \
                 patch.object(update, "upload", side_effect=AssertionError("No network writes")):
                self.assertTrue(update.main(no_upload=True))
                report = json.loads(out.read_bytes())
                self.assertEqual((report["top"], report["phase"], report["weekly"][-1]["wow"]),
                                 (44, "顶部预警", -2.91))
                self.assertTrue(report["triggers"])
                state = hist.read_bytes(), out.read_bytes()
                self.assertFalse(update.main(no_upload=True))
                self.assertEqual(state, (hist.read_bytes(), out.read_bytes()))
                self.assertTrue(update.main(no_upload=True))
                self.assertEqual(json.loads(hist.read_bytes())["last_spot_asof"], "2026-12-08")
                state = hist.read_bytes(), out.read_bytes()
                self.assertFalse(update.main(no_upload=True))
                self.assertFalse(update.main(no_upload=True))
                self.assertEqual(state, (hist.read_bytes(), out.read_bytes()))


if __name__ == "__main__":
    unittest.main()
