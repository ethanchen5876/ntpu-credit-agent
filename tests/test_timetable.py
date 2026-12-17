import unittest
from html.parser import HTMLParser

from credit_agent.agent import Session
from scripts.rule_baseline import RuleBaseline
from credit_agent.data import DATA_DIR, Profile
from credit_agent.timetable import timetable_html


ALL_WEEKS = list(range(1, 19))


class TimetableMarkup(HTMLParser):
    def __init__(self, value):
        super().__init__()
        self.start = self.day = None
        self.cells = {}
        self.row_starts = []
        self.elements = []
        self.text_nodes = []
        self.feed(value)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        self.elements.append((tag, attrs))
        if tag == "tr" and "data-start" in attrs:
            self.start = int(attrs["data-start"])
            self.row_starts.append(self.start)
        if tag == "td" and self.start is not None and "data-day" in attrs:
            self.day = int(attrs["data-day"])
            self.cells[self.start, self.day] = []
        if self.day is not None and "data-section" in attrs:
            self.cells[self.start, self.day].append(attrs["data-section"])

    def handle_endtag(self, tag):
        if tag == "td":
            self.day = None
        if tag == "tr":
            self.start = None

    def handle_data(self, data):
        self.text_nodes.append(data)

    @property
    def text(self):
        return " ".join(self.text_nodes)


def course(section, title, *meetings, class_name="測試班別"):
    return {"section_id": section, "title": title, "credits": 3,
            "class_name": class_name, "meetings": list(meetings)}


def meeting(day, start, end, weeks=ALL_WEEKS):
    return {"day": day, "start": start, "end": end, "weeks": weeks}


class TimetableTests(unittest.TestCase):
    def test_standard_rows_render_five_days_and_keep_multiple_periods(self):
        markup = TimetableMarkup(timetable_html([
            course("U2037", "機率", meeting(4, 790, 840), meeting(4, 850, 900), meeting(4, 910, 960)),
            course("X001", "週五班", meeting(5, 500, 520)),
        ], "115-1"))

        self.assertEqual(markup.row_starts, [490, 550, 610, 670, 790, 850, 910, 970, 1030, 1110])
        self.assertEqual(len(markup.cells), 50)
        self.assertEqual(markup.cells[490, 5], ["X001"])
        self.assertNotIn("星期六", markup.text)
        self.assertNotIn("星期日", markup.text)
        self.assertNotIn("週末課程", markup.text)
        for start in (790, 850, 910):
            self.assertEqual(markup.cells[start, 4], ["U2037"])
        self.assertEqual(markup.cells[790, 3], [])

    def test_shared_cell_preserves_all_sections_and_disambiguates_weeks(self):
        first = course("X101", "A 組課程", meeting(3, 550, 600, list(range(1, 19, 2))))
        second = course("X102", "B 組課程", meeting(3, 550, 600, list(range(2, 19, 2))))
        third = course("X103", "未確定班", meeting(3, 550, 600, None))
        markup = TimetableMarkup(timetable_html([first, second, third], "115-1"))

        self.assertCountEqual(markup.cells[550, 3], ["X101", "X102", "X103"])
        self.assertIn("待確認", markup.text)
        self.assertIn("單週", markup.text)
        self.assertIn("雙週", markup.text)

    def test_evening_and_nonstandard_times_preserve_their_actual_ranges(self):
        markup = TimetableMarkup(timetable_html([
            course("X201", "晚間班", meeting(1, 1210, 1270)),
            course("X202", "跨節班", meeting(3, 595, 625)),
            course("X203", "較晚班", meeting(5, 1340, 1380)),
        ], "115-1"))

        self.assertEqual(markup.cells[1110, 1], ["X201"])
        self.assertEqual(markup.cells[595, 3], ["X202"])
        self.assertEqual(markup.cells[1340, 5], ["X203"])
        self.assertEqual(markup.row_starts, sorted(markup.row_starts))
        for value in ("20:10", "21:10", "09:55", "10:25", "22:20", "23:00"):
            self.assertIn(value, markup.text)

    def test_legacy_meeting_labels_still_place_courses(self):
        markup = TimetableMarkup(timetable_html([
            course("X301", "既有班別", {"label": "週二 15:10–16:00", "weeks": ALL_WEEKS}),
        ], "115-1"))

        self.assertEqual(markup.cells[910, 2], ["X301"])

    def test_real_schedule_conflict_preserves_both_courses(self):
        agent = RuleBaseline()
        session = Session(Profile(department=agent.rules.department, admission_year=114,
                                  version=agent.rules.version))
        transcript = (DATA_DIR / "demo_transcript.csv").read_bytes()
        result = agent.run(session, "驗證 U2287、U3270", transcript)
        self.assertFalse(result["schedule"]["feasible"])
        self.assertIn("TIME_CONFLICT", {item["code"] for item in result["schedule"]["issues"]})

        markup = TimetableMarkup(timetable_html(result["schedule"]["classes"], result["term"]))
        for start in (550, 610, 670):
            self.assertCountEqual(markup.cells[start, 3], ["U2287", "U3270"])

    def test_weekend_meetings_appear_separately_with_time_and_weeks(self):
        markup = TimetableMarkup(timetable_html([
            course("X301", "週日選修", meeting(7, 1200, 1260, list(range(2, 19, 2)))),
            course("X302", "跨日班別", meeting(3, 550, 600), meeting(6, 615, 665)),
        ], "115-1"))

        self.assertEqual(len(markup.cells), 50)
        self.assertEqual(markup.cells[550, 3], ["X302"])
        self.assertNotIn(615, markup.row_starts)
        self.assertNotIn(1200, markup.row_starts)
        self.assertIn("週末課程", markup.text)
        self.assertIn("週六 10:15–11:05 · 跨日班別 · X302", markup.text)
        self.assertIn("週日 20:00–21:00 · 週日選修 · X301", markup.text)
        self.assertIn("雙週", markup.text)

    def test_courses_without_times_remain_visible_separately(self):
        markup = TimetableMarkup(timetable_html([course("X401", "未公告時段的課")], "115-1"))

        self.assertIn("未公告時段的課", markup.text)
        self.assertIn("待確認", markup.text)
        self.assertTrue(all(not sections for sections in markup.cells.values()))

    def test_dynamic_values_cannot_inject_html(self):
        title = "<script>alert(1)</script>"
        section = 'X501" onfocus="alert(2)'
        class_name = "<img src=x onerror=alert(3)>"
        markup = TimetableMarkup(timetable_html([
            course(section, title, meeting(1, 550, 600), class_name=class_name),
        ], "<script>alert(4)</script>"))

        self.assertEqual(markup.cells[550, 1], [section])
        self.assertIn(title, markup.text)
        self.assertIn(class_name, markup.text)
        self.assertFalse(any(tag in {"script", "img"} for tag, _ in markup.elements))
        self.assertFalse(any(attr.startswith("on") for _, attrs in markup.elements for attr in attrs))


if __name__ == "__main__":
    unittest.main()
