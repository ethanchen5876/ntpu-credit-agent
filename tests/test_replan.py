import unittest
from unittest.mock import patch

from credit_agent.agent import Agent, Session
from credit_agent.data import DATA_DIR, Profile
from credit_agent.llm import RouteModel
from credit_agent.tools import ReplanSearch


RECOVERABLE_REQUEST = "規劃 22 學分，避開週一全天"
# Controlled fixture. The first section of one course conflicts with both other classes.
TEST_OFFERINGS = (
    b"section_id,course_id,term,class_name,meetings,prerequisites,permitted_years,review\n"
    b"T0001,TU01U30007,115-1,Test A,1@09:00-10:00@all;2@09:00-10:00@all,TU99U30001;TU99U30002,,\n"
    b"T0002,TU01U30007,115-1,Test B,3@09:00-10:00@all,TU99U30001;TU99U30002,,\n"
    b"T0003,TU01U30009,115-1,Test C,1@09:00-10:00@all,,,\n"
    b"T0004,TU01U30011,115-1,Test D,2@09:00-10:00@all,,,\n"
)


def validation_trace(result: dict) -> list[dict]:
    return [step["output"] for step in result["trace"]
            if step["event"] == "observation" and step["message"] == "validate_schedule"]


class ReplanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent = Agent(model=RouteModel())
        cls.sample = (DATA_DIR / "demo_transcript.csv").read_bytes()

    def run_plan(self, question=RECOVERABLE_REQUEST, year_level=2, offerings=None):
        rules = self.agent.rules
        session = Session(Profile(department=rules.department, admission_year=114,
                                  version=rules.version, year_level=year_level))
        return self.agent.run(session, question, self.sample, offerings)

    def test_exact_credit_shortfall_recovered_and_independently_verified(self):
        result = self.run_plan()
        self.assertEqual(result["replans"], 1)
        self.assertEqual(result["llm_calls"], 0)
        replan = result["replanning"]
        self.assertEqual(replan["status"], "recovered")
        self.assertEqual(replan["baseline_credits"], 21)
        self.assertIn("projection", result)
        self.assertEqual(result["preferences"]["blocked"], ["週一 00:00–24:00"])
        self.assertEqual(result["schedule"]["effective_minimum"], 22)
        self.assertEqual(validation_trace(result), [
            {"feasible": False, "credits": 21, "issues": ["CREDIT_MIN"]},
            {"feasible": True, "credits": 22, "issues": []},
        ])
        self.assertTrue(all(i["code"] != "TIME_CONFLICT" for i in result["excluded"]))

    def test_credit_range_swaps_section_without_duplicating_course(self):
        result = self.run_plan("規劃 9 至 10 學分", year_level=4, offerings=TEST_OFFERINGS)
        self.assertEqual(result["replanning"]["baseline_sections"], ["T0001"])
        self.assertEqual(result["replanning"]["status"], "recovered")
        self.assertEqual(result["schedule"]["credits"], 9)
        self.assertEqual([c["section_id"] for c in result["schedule"]["classes"]], ["T0002", "T0003", "T0004"])

    def test_exhausted_search_leaves_invalid_draft_and_no_projection(self):
        offerings = TEST_OFFERINGS.splitlines()
        without_alternate = b"\n".join([*offerings[:2], *offerings[3:]]) + b"\n"
        result = self.run_plan("規劃 9 至 10 學分", year_level=4, offerings=without_alternate)
        self.assertEqual(result["status"], "blocked_schedule")
        self.assertEqual(result["replanning"]["status"], "search_exhausted")
        self.assertEqual(len(validation_trace(result)), 1)
        self.assertNotIn("projection", result)

    def test_node_limit_stops_search(self):
        with patch("credit_agent.agent.REPLAN_NODE_LIMIT", 1):
            result = self.run_plan()
        replan = result["replanning"]
        self.assertEqual(replan["visited_nodes"], 1)
        self.assertEqual(replan["status"], "node_limit")
        self.assertNotIn("projection", result)

    def test_candidate_rejected_by_independent_validator(self):
        invalid = ReplanSearch("found", ("U2287", "U3270"), 2, 5_000)
        with patch("credit_agent.agent.replan_schedule", return_value=invalid):
            result = self.run_plan()
        self.assertEqual(result["replanning"]["status"], "validation_failed")
        self.assertIn("TIME_CONFLICT", validation_trace(result)[-1]["issues"])
        self.assertEqual(result["schedule"]["credits"], 21)
        self.assertNotIn("projection", result)

    def test_incompatible_limit_and_explicit_validation_do_not_trigger_replan(self):
        for question in ("規劃 15 學分", "驗證 U2287、U3270"):
            with self.subTest(question=question):
                result = self.run_plan(question)
                self.assertEqual(result["replans"], 0)
                self.assertNotIn("replanning", result)
                self.assertEqual(len(validation_trace(result)), 1)


if __name__ == "__main__":
    unittest.main()
