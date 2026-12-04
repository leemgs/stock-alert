import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import multi_stock_alert as alert


class RuntimeStateTests(unittest.TestCase):
    def test_alert_email_colors_buy_blue_and_sell_red(self):
        cfg = {
            "UPDATE_THRESHOLD_DOWN_PERCENT": 10,
            "UPDATE_THRESHOLD_UP_PERCENT": 10,
        }
        down = [("AI", "Buy", "BUY", 90.0, 100.0, 90.0, "")]
        up = [("AI", "Sell", "SELL", 110.0, 100.0, 110.0, "")]

        html = alert.generate_html_body(cfg, "2026-08-17", down, up, [], [])

        self.assertIn("하락 목표 도달 (매수)", html)
        self.assertIn("color:#2563eb;", html)
        self.assertIn("상승 목표 도달 (매도)", html)
        self.assertIn("color:#dc2626;", html)

    def test_empty_cached_state_is_migrated(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            state_path.write_text("{}", encoding="utf-8")
            with mock.patch.object(alert, "STATE_PATH", state_path):
                state = alert.load_state()

        self.assertEqual(state["alert_counters"], {"date": None, "per": {}})
        self.assertEqual(state["global_counter"], {"date": None, "count": 0})
        self.assertEqual(state["last_alert_date"], {})
        self.assertEqual(state["last_price"], {})

    def test_smtp_failure_does_not_consume_threshold(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            stock_path = base / "stock.txt"
            state_path = base / "state.json"
            history_path = base / "history.json"
            config_path = base / "config.txt"
            original = "AI, Example, EXAMPLE, 90, 100, test\n"
            stock_path.write_text(original, encoding="utf-8")

            env = {
                "SMTP_HOST": "smtp.example.com",
                "SMTP_PORT": "587",
                "SMTP_USER": "bot@example.com",
                "GMAIL_APP_PASSWORD": "secret",
                "EMAIL_FROM": "bot@example.com",
                "EMAIL_TO": "owner@example.com",
            }
            paths = mock.patch.multiple(
                alert,
                CONFIG_PATH=config_path,
                STOCKS_PATH=stock_path,
                STATE_PATH=state_path,
                HISTORY_PATH=history_path,
            )
            with paths, mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(alert, "fetch_price", return_value=110.0), \
                    mock.patch.object(alert, "send_email", side_effect=OSError("SMTP unavailable")):
                with self.assertRaisesRegex(RuntimeError, "메일 발송 실패"):
                    alert.main()

            self.assertEqual(stock_path.read_text(encoding="utf-8"), original)
            self.assertFalse(state_path.exists())
            self.assertFalse(history_path.exists())


ENV = {
    "SMTP_HOST": "smtp.example.com", "SMTP_PORT": "587", "SMTP_USER": "bot@example.com",
    "GMAIL_APP_PASSWORD": "secret", "EMAIL_FROM": "bot@example.com", "EMAIL_TO": "owner@example.com",
}


class AlertFlowTests(unittest.TestCase):
    """하락(매수)/상승(매도) 알림 → 메일 발송 → 임계값 자동 조정의 전체 흐름."""

    def _run(self, base, price, extra_env=None, send_email=None, **patches):
        paths = mock.patch.multiple(
            alert, CONFIG_PATH=base / "config.txt", STOCKS_PATH=base / "stock.txt",
            STATE_PATH=base / "state.json", HISTORY_PATH=base / "history.json")
        sent = send_email or mock.Mock()
        env = dict(ENV, **(extra_env or {}))
        fetch = price if callable(price) else (lambda *_a, **_k: price)
        with paths, mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(alert, "fetch_price", side_effect=fetch), \
                mock.patch.object(alert, "send_email", sent), \
                mock.patch.object(sys, "argv", ["multi_stock_alert.py"]):
            for name, value in patches.items():
                setattr(alert, name, value)
            alert.main()
        return sent

    def test_down_breach_sends_mail_and_lowers_buy_threshold_10pct(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "stock.txt").write_text(
                "# === AI ===\nAI, Example, EX, 100, 200, a, b 설명\n\nIT, Other, OT, 10, 20, x\n", encoding="utf-8")
            sent = self._run(base, lambda t, *_: {"EX": 95.0, "OT": 15.0}[t])
            self.assertEqual(sent.call_count, 1)
            subj, body = sent.call_args[0][1], sent.call_args[0][2]
            self.assertIn("매수 1", subj)
            self.assertIn("하락 목표 도달 (매수)", body)
            self.assertNotIn("상승 목표 도달 (매도)", body)
            self.assertIn("90.00", body)
            # 임계값만 바뀌고 주석/빈 줄/다른 종목/쉼표가 든 설명은 그대로
            self.assertEqual((base / "stock.txt").read_text(encoding="utf-8"),
                             "# === AI ===\nAI, Example, EX, 90.00, 200, a, b 설명\n\nIT, Other, OT, 10, 20, x\n")

    def test_up_breach_sends_mail_and_raises_sell_threshold_10pct(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "stock.txt").write_text("AI, Example, EX, 100, 200, d\n", encoding="utf-8")
            sent = self._run(base, 205.0)
            self.assertEqual(sent.call_count, 1)
            self.assertIn("매도 1", sent.call_args[0][1])
            self.assertIn("상승 목표 도달 (매도)", sent.call_args[0][2])
            self.assertEqual((base / "stock.txt").read_text(encoding="utf-8"), "AI, Example, EX, 100, 220.00, d\n")

    def test_no_breach_sends_nothing_and_keeps_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "stock.txt").write_text("AI, Example, EX, 100, 200, d\n", encoding="utf-8")
            sent = self._run(base, 150.0)
            sent.assert_not_called()
            self.assertEqual((base / "stock.txt").read_text(encoding="utf-8"), "AI, Example, EX, 100, 200, d\n")

    def test_second_run_after_adjustment_does_not_realert(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "stock.txt").write_text("AI, Example, EX, 100, 200, d\n", encoding="utf-8")
            self._run(base, 95.0)
            sent = self._run(base, 94.0)      # 새 임계값 90 위 → 조용
            sent.assert_not_called()
            self.assertIn("EX, 90.00, 200", (base / "stock.txt").read_text(encoding="utf-8"))

    def test_gap_beyond_next_step_uses_price_as_base(self):
        # 100 → 90 으로 내려도 현재가 50 이 이미 그 아래면 매일 같은 알림이 반복되므로 현재가 기준(45)으로 조정
        self.assertEqual(alert.next_threshold("down", 100.0, 95.0, 10), 90.0)
        self.assertEqual(alert.next_threshold("down", 100.0, 50.0, 10), 45.0)
        self.assertEqual(alert.next_threshold("up", 200.0, 205.0, 10), 220.0)
        self.assertEqual(alert.next_threshold("up", 200.0, 300.0, 10), 330.0)

    def test_slack_failure_after_mail_still_updates_threshold(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "stock.txt").write_text("AI, Example, EX, 100, 200, d\n", encoding="utf-8")
            with mock.patch.object(alert, "post_slack", side_effect=OSError("slack down")):
                sent = self._run(base, 95.0, extra_env={"SLACK_WEBHOOK_URL": "https://hooks.example/x"})
            self.assertEqual(sent.call_count, 1)
            self.assertIn("EX, 90.00, 200", (base / "stock.txt").read_text(encoding="utf-8"))
            self.assertTrue((base / "state.json").exists())

    def test_pending_updates_reapplied_on_fresh_file_and_user_edit_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pend = base / "threshold_updates.json"
            (base / "stock.txt").write_text("AI, A, AA, 100, 200, d\nAI, B, BB, 100, 200, d\n", encoding="utf-8")
            self._run(base, 95.0, extra_env={"STOCK_ALERT_PENDING_UPDATES": str(pend)})
            self.assertTrue(pend.exists())
            # 최신 main: 사용자가 그 사이 BB 의 매수 목표를 80 으로 고치고 종목 CC 를 추가함
            fresh = base / "fresh.txt"
            fresh.write_text("AI, A, AA, 100, 200, d\nAI, B, BB, 80, 200, d\nAI, C, CC, 1, 2, new\n", encoding="utf-8")
            n = alert.apply_pending_updates(fresh, pend)
            self.assertEqual(n, 1)
            self.assertEqual(fresh.read_text(encoding="utf-8"),
                             "AI, A, AA, 90.00, 200, d\nAI, B, BB, 80, 200, d\nAI, C, CC, 1, 2, new\n")
            self.assertEqual(alert.apply_pending_updates(fresh, pend), 0)   # 멱등


class ValidateStocksTests(unittest.TestCase):
    def _problems(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "stock.txt"
            p.write_text(text, encoding="utf-8")
            return alert.validate_stocks(p)

    def test_repo_stock_file_is_valid(self):
        real = Path(__file__).resolve().parents[1] / "data" / "stock.txt"
        self.assertEqual([x for x in alert.validate_stocks(real) if x[1] == "error"], [])

    def test_detects_common_mistakes(self):
        probs = self._problems(
            "# ok\n"
            "AI, Good, G, 10, 20, fine\n"
            "AI, BadNum, B, 1O0, 200, letter O\n"
            "AI, Inverted, I, 300, 200, down>=up\n"
            "AI, Dup, G, 10, 20, dup\n"
            "AI, Short, S\n"
            "AI, NoThr, N, , , none\n"
            "AI, Comma, C, 1,200, 3,000, thousands\n")
        by_line = {}
        for no, level, _ in probs:
            by_line.setdefault(no, set()).add(level)
        self.assertNotIn(2, by_line)
        self.assertEqual(by_line[3], {"error"})
        self.assertEqual(by_line[4], {"error"})
        self.assertEqual(by_line[5], {"error"})
        self.assertEqual(by_line[6], {"error"})
        self.assertEqual(by_line[7], {"warn"})
        self.assertIn("warn", by_line[8])

    def test_description_commas_are_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "stock.txt"
            p.write_text("AI, Name, T, 1, 2, a, b, c\n", encoding="utf-8")
            self.assertEqual(alert.load_stocks(p)[0]["desc"], "a, b, c")


if __name__ == "__main__":
    unittest.main()
