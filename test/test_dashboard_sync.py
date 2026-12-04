import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "generate_dashboard_data.py"
spec = importlib.util.spec_from_file_location("generate_dashboard_data", SRC)
gdd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gdd)


def _write(tmp, stock_lines, tickers, generated_at="2026-11-10T15:25:38+09:00"):
    stock = tmp / "stock.txt"
    stock.write_text("\n".join(stock_lines) + "\n", encoding="utf-8")
    hist = tmp / "history.json"
    hist.write_text(json.dumps({
        "generated_at": generated_at, "domains": ["항공"], "count": len(tickers),
        "tickers": tickers, "errors": [],
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return stock, hist


def _jeju(up=7600.0, down=3726.0):
    return {"name": "Jeju Air", "domain": "항공", "ticker": "089590.KS", "desc": "LCC",
            "down": down, "up": up, "current": 7430.0, "series": [["2026-11-10", 7430.0]]}


class SyncThresholdsTests(unittest.TestCase):
    def test_bot_threshold_update_is_reflected_without_touching_prices(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            stock, hist = _write(tmp, ["항공, Jeju Air, 089590.KS, 3726, 8360.00, LCC"],
                                 {"089590.KS": _jeju()})
            changes = gdd.sync_thresholds(stock, hist)
            self.assertEqual(changes, [("089590.KS", "up", 7600.0, 8360.0)])
            out = json.loads(hist.read_text(encoding="utf-8"))
            t = out["tickers"]["089590.KS"]
            self.assertEqual(t["up"], 8360.0)
            self.assertEqual(t["down"], 3726.0)
            self.assertEqual(t["current"], 7430.0)                       # 시세는 그대로
            self.assertEqual(t["series"], [["2026-11-10", 7430.0]])      # 차트도 그대로
            self.assertEqual(out["generated_at"], "2026-11-10T15:25:38+09:00")

    def test_no_change_does_not_rewrite_file(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            stock, hist = _write(tmp, ["항공, Jeju Air, 089590.KS, 3726, 7600, LCC"],
                                 {"089590.KS": _jeju()})
            before = hist.read_bytes()
            mtime = hist.stat().st_mtime_ns
            self.assertEqual(gdd.sync_thresholds(stock, hist), [])
            self.assertEqual(hist.read_bytes(), before)
            self.assertEqual(hist.stat().st_mtime_ns, mtime)

    def test_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            stock, hist = _write(tmp, ["항공, Jeju Air, 089590.KS, 3726, 8360.00, LCC"],
                                 {"089590.KS": _jeju()})
            self.assertEqual(len(gdd.sync_thresholds(stock, hist)), 1)
            self.assertEqual(gdd.sync_thresholds(stock, hist), [])

    def test_ticker_not_in_history_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            stock, hist = _write(
                tmp,
                ["항공, Jeju Air, 089590.KS, 3726, 7600, LCC",
                 "농업, Teucrium Corn Fund, CORN, 16, 20, 옥수수"],
                {"089590.KS": _jeju()})
            self.assertEqual(gdd.sync_thresholds(stock, hist), [])
            self.assertNotIn("CORN", json.loads(hist.read_text(encoding="utf-8"))["tickers"])

    def test_blank_threshold_becomes_null(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            stock, hist = _write(tmp, ["항공, Jeju Air, 089590.KS, , 7600, LCC"],
                                 {"089590.KS": _jeju()})
            gdd.sync_thresholds(stock, hist)
            t = json.loads(hist.read_text(encoding="utf-8"))["tickers"]["089590.KS"]
            self.assertIsNone(t["down"])
            self.assertEqual(t["up"], 7600.0)

    def test_name_domain_desc_edits_are_synced_and_domains_rebuilt(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            stock, hist = _write(tmp, ["여행, 제주항공, 089590.KS, 3726, 7600, 새 설명"],
                                 {"089590.KS": _jeju()})
            gdd.sync_thresholds(stock, hist)
            out = json.loads(hist.read_text(encoding="utf-8"))
            t = out["tickers"]["089590.KS"]
            self.assertEqual((t["name"], t["domain"], t["desc"]), ("제주항공", "여행", "새 설명"))
            self.assertEqual(out["domains"], ["여행"])

    def test_ticker_removed_from_stock_txt_is_removed_from_dashboard(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            corn = {"name": "Corn", "domain": "농업", "ticker": "CORN", "desc": "", "down": 16.0, "up": 20.0,
                    "current": 18.0, "series": [["2026-11-10", 18.0]]}
            stock, hist = _write(tmp, ["항공, Jeju Air, 089590.KS, 3726, 7600, LCC"],
                                 {"089590.KS": _jeju(), "CORN": corn})
            changes = gdd.sync_thresholds(stock, hist)
            self.assertEqual(changes, [("CORN", "removed", "Corn", None)])
            out = json.loads(hist.read_text(encoding="utf-8"))
            self.assertEqual(list(out["tickers"]), ["089590.KS"])
            self.assertEqual(out["count"], 1)
            self.assertEqual(out["domains"], ["항공"])

    def test_empty_stock_txt_does_not_wipe_dashboard(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            stock, hist = _write(tmp, ["# 비어 있음"], {"089590.KS": _jeju()})
            self.assertEqual(gdd.sync_thresholds(stock, hist), [])
            self.assertIn("089590.KS", json.loads(hist.read_text(encoding="utf-8"))["tickers"])

    def test_fetch_missing_adds_new_ticker_in_stock_txt_order(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            stock, hist = _write(
                tmp,
                ["농업, Teucrium Corn Fund, CORN, 16, 20, 옥수수",
                 "항공, Jeju Air, 089590.KS, 3726, 7600, LCC",
                 "농업, Broken, NOPE, 1, 2, x"],
                {"089590.KS": _jeju()})

            def fake(s):
                if s["ticker"] == "NOPE":
                    raise RuntimeError("가격 이력 없음")
                return {"name": s["name"], "domain": s["loc"], "ticker": s["ticker"], "desc": s["desc"],
                        "down": s["down"], "up": s["up"], "current": 18.0, "series": [["2026-11-10", 18.0]]}

            changes = gdd.sync_thresholds(stock, hist, fetch_missing=True, fetcher=fake)
            self.assertEqual(changes, [("CORN", "added", None, "Teucrium Corn Fund")])
            out = json.loads(hist.read_text(encoding="utf-8"))
            self.assertEqual(list(out["tickers"]), ["CORN", "089590.KS"])
            self.assertEqual(out["count"], 2)
            self.assertEqual(out["domains"], ["농업", "항공"])

    def test_missing_history_file_is_noop(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            stock = tmp / "stock.txt"
            stock.write_text("항공, Jeju Air, 089590.KS, 3726, 7600, LCC\n", encoding="utf-8")
            self.assertEqual(gdd.sync_thresholds(stock, tmp / "nope.json"), [])

    def test_real_history_roundtrip_is_byte_identical(self):
        """동기화로 불필요한 diff 가 생기지 않는지: 변경이 없을 때 실제 파일을 건드리지 않아야 한다."""
        repo = Path(__file__).resolve().parent.parent
        real = repo / "docs" / "data" / "history.json"
        if not real.exists():
            self.skipTest("history.json 없음")
        raw = real.read_text(encoding="utf-8")
        again = json.dumps(json.loads(raw), ensure_ascii=False, separators=(",", ":"))
        self.assertEqual(again, raw)


if __name__ == "__main__":
    unittest.main()
