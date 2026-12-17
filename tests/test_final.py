import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from credit_agent.agent import Session
from scripts.rule_baseline import RuleBaseline
from credit_agent.data import DATA_DIR, Profile, import_offerings
from credit_agent.reports import export_payloads
from credit_agent.tools import ReplanSearch

SAMPLE = (DATA_DIR / "demo_transcript.csv").read_bytes()


def new_session():
    return Session(Profile(department="資訊工程學系", admission_year=114, version="NTPU-CSIE-114-20250410"))


def sections(r):
    return [item["section_id"] for item in r["schedule"]["classes"]]


class FinalTests(unittest.TestCase):
    def setUp(self):
        self.agent = RuleBaseline()
        self.session = new_session()

    def ask(self, q):
        return self.agent.run(self.session, q, SAMPLE)

    def test_pin_survives_replan_and_export(self):
        r = self.ask("規劃 24 學分，避開週一上午，保留 U2287")
        self.assertEqual(r["replanning"]["status"], "recovered")
        self.assertIn("U2287", sections(r))
        md, raw = export_payloads(r)
        self.assertIn("保留班別　U2287", md)
        self.assertIn("指定目標 24 學分", md)
        self.assertEqual(json.loads(raw)["preferences"]["pinned"], ["U2287"])

    def test_second_validation_checks_pins(self):
        bad = ReplanSearch("found", ("U3270",), 4, 5000)
        with patch("credit_agent.agent.replan_schedule", return_value=bad):
            r = self.ask("規劃 24 學分，避開週一上午，保留 U2287")
        self.assertNotIn("projection", r)
        self.assertEqual(r["replanning"]["status"], "validation_failed")
        self.assertTrue(any("PIN_MISSING" in event.get("output", {}).get("issues", []) for event in r["trace"]))

    def test_pins_never_removed_to_meet_goal(self):
        for question, reason in [
            ("保留 U2287、U3270", "TIME_CONFLICT"), ("保留 U3063", "PREREQUISITE"),
            ("保留 U9999", "UNKNOWN_SECTION"), ("保留 U2287，避開週三上午", "BLOCKED_TIME"),
            ("保留 U1524", "ALREADY_COMPLETED"), ("保留 U3197", "REVIEW_OFFERING"),
        ]:
            r = self.ask("規劃 20 學分，" + question)
            self.assertEqual(r["status"], "blocked_schedule")
            self.assertEqual(r["replans"], 0)
            self.assertNotIn("projection", r)
            self.assertIn(reason, [i["code"] for i in r["schedule"]["issues"]])
            self.assertFalse(any(t["message"] == "draft_schedule" for t in r["trace"]))

    def test_clear_pin_and_followup(self):
        q = self.ask("規劃 20 學分，保留 U3270，避開週五下午")
        self.assertIn("U3270", sections(q))
        r = self.ask("改成十六學分")
        self.assertIn("U3270", sections(r))
        self.assertEqual(r["schedule"]["credits"], 16)
        r = self.ask("清除保留班別")
        self.assertNotIn("pinned", r["preferences"])
        self.assertEqual(r["preferences"]["blocked"], q["preferences"]["blocked"])
        self.assertEqual(r["preferences"]["target_credits"], 16)

    def test_invalid_constraint_preserves_state(self):
        previous = self.ask("規劃 20 學分，保留 U3270")
        for question, code in [
            ("規劃16或20學分", "CREDIT_AMBIGUOUS"), ("規劃 16 學分，20 學分", "CREDIT_AMBIGUOUS"),
            ("規劃 22 學分，保留 U2287、U12", "PIN_FORMAT"), ("保留資料結構", "PIN_FORMAT"),
            ("規劃 115-2 課表，16學分", "TERM_UNAVAILABLE"),
            ("避開週二，避開中午", "CONSTRAINT_UNSUPPORTED"),
        ]:
            r = self.ask(question)
            self.assertEqual(r["error"]["code"], code)
            self.assertNotIn("schedule", r)
            self.assertEqual(r["preferences"], previous["preferences"])
        self.assertEqual(len(self.session.recent), 5)

    def test_budget_checked_after_tool(self):
        with patch("credit_agent.agent.time.monotonic", side_effect=[0, 0, 61]):
            r = self.ask("我還缺哪些畢業要求？")
        self.assertEqual(r["error"]["code"], "TIME_BUDGET")
        self.assertNotIn("projection", r)

    def test_session_and_sqlite_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / "state.sqlite3"
            agent = RuleBaseline(database=file)
            a, b = new_session(), new_session()
            ra = agent.run(a, "規劃 20 學分，避開週五，保留 U3270", SAMPLE)
            rb = agent.run(b, "我還缺哪些畢業要求？", b"course_id,term,credits,status\n")
            self.assertEqual(ra["audit"]["total"], 40)
            self.assertEqual(rb["audit"]["total"], 0)
            self.assertNotIn("pinned", rb["preferences"])
            self.assertEqual(rb["preferences"]["blocked"], [])
            self.assertEqual(len(a.recent), 1)
            self.assertEqual(len(b.recent), 1)
            with sqlite3.connect(file) as conn:
                records = [json.loads(row[0]) for row in conn.execute("SELECT summary FROM agent_runs")]
            self.assertEqual({row["run_id"] for row in records}, {ra["run_id"], rb["run_id"]})
            for row in records:
                self.assertEqual(set(row), {"run_id", "created_at", "rule_version", "term", "input_sha256",
                                            "status", "elapsed_ms", "llm_calls", "task", "revision",
                                            "error_code", "agent_version"})

    def test_input_size_boundaries(self):
        header, *rows = SAMPLE.splitlines(keepends=True)
        transcript = header + rows[0] * 300
        head, first, *_ = self.agent.public_offerings.splitlines(keepends=True)
        offerings = head + b"".join(first.replace(b"U1178", f"X{i:04}".encode()) for i in range(200))
        self.assertEqual(len(import_offerings(offerings, self.agent.rules, "115-1")), 200)
        result = self.agent.run(self.session, "規劃 16 學分", transcript, offerings)
        self.assertEqual(result["audit"]["total"], 3)
        self.assertEqual(result["status"], "blocked_schedule")
        self.assertEqual(result["snapshot"]["section_count"], 200)
        for raw, offers in [(transcript + rows[0], offerings), (transcript, offerings + first)]:
            r = self.agent.run(self.session, "規劃 16 學分", raw, offers)
            self.assertEqual(r["error"]["code"], "CSV_ROWS")
            self.assertNotIn("projection", r)

    @patch("credit_agent.agent.Agent", RuleBaseline)
    def test_ui_quick_form_and_clear(self):
        app = AppTest.from_file("app.py").run(timeout=15)
        def widget(items, name):
            return next(value for value in items if value.label == name)
        widget(app.number_input, "目標學分").set_value(20)
        widget(app.multiselect, "保留班別").set_value(["U3270"])
        widget(app.multiselect, "避開時段").set_value(["週五下午"])
        widget(app.button, "依條件試排").click().run(timeout=15)
        self.assertFalse(app.exception)
        r = app.session_state["result"]
        self.assertEqual(r["schedule"]["credits"], 20)
        self.assertIn("U3270", sections(r))
        self.assertEqual(r["preferences"]["blocked"], ["週五 12:00–18:00"])
        widget(app.multiselect, "保留班別").set_value(["U2287", "U3270"])
        widget(app.button, "依條件試排").click().run(timeout=15)
        self.assertFalse(app.exception)
        self.assertNotIn("projection", app.session_state["result"])
        self.assertTrue(any("TIME_CONFLICT" in x.value for x in app.text))
        widget(app.multiselect, "保留班別").set_value([])
        widget(app.multiselect, "避開時段").set_value([])
        widget(app.number_input, "目標學分").set_value(16)
        widget(app.button, "依條件試排").click().run(timeout=15)
        self.assertFalse(app.exception)
        r = app.session_state["result"]
        self.assertEqual(r["schedule"]["credits"], 16)
        self.assertNotIn("pinned", r["preferences"])
        self.assertFalse(r["preferences"]["blocked"])

    @patch("credit_agent.agent.Agent", RuleBaseline)
    def test_ui_idle_timeout(self):
        app = AppTest.from_file("app.py").run(timeout=15)
        app.button[0].click().run(timeout=15)
        self.assertIsNotNone(app.session_state["result"])
        app.session_state["last_active"] = -2000
        app.run(timeout=15)
        self.assertFalse(app.exception)
        self.assertIsNone(app.session_state["result"])
        self.assertEqual(len(app.session_state["session"].recent), 0)
        self.assertEqual(app.session_state["generation"], 1)


if __name__ == "__main__":
    unittest.main()
