"""Present a validated schedule or draft as a weekly timetable."""

import re
from collections import defaultdict
from html import escape

from .data import DAY_NAMES, WEEKS, Slot, clock, minutes


PERIODS = {
    (490, 540): "第 1 節",
    (550, 600): "第 2 節",
    (610, 660): "第 3 節",
    (670, 720): "第 4 節",
    (790, 840): "第 5 節",
    (850, 900): "第 6 節",
    (910, 960): "第 7 節",
    (970, 1020): "第 8 節",
    (1030, 1080): "第 9 節",
    (1110, 1330): "晚間",
}
LEGACY_SLOT = re.compile(rf"週([{DAY_NAMES}]) (\d{{2}}:\d{{2}})[–-](\d{{2}}:\d{{2}})")
WEEKDAY_COUNT = 5

STYLE = """
<style>
.ntpu-weekly-frame {
  overflow-x: auto; border: 1px solid #cadbd6; border-radius: 12px;
  background: #fff; margin: .45rem 0 1rem; color: #162d2c;
}
.ntpu-weekly { width: 100%; min-width: 690px; table-layout: fixed;
  border-collapse: separate; border-spacing: 0; font-size: .88rem; line-height: 1.42; }
.ntpu-weekly caption { text-align: left; padding: .78rem 1rem; color: #174a42;
  font-size: 1.04rem; font-weight: 700; }
.ntpu-weekly th, .ntpu-weekly td { border: 0; border-bottom: 1px solid #d9e6e1;
  border-right: 1px solid #d9e6e1; padding: .4rem; vertical-align: top; }
.ntpu-weekly thead th { background: #146c62; color: #fff; text-align: center;
  font-weight: 650; padding: .6rem .3rem; border-right-color: #3b857b; }
.ntpu-weekly thead th:first-child { width: 6.8rem; position: sticky; left: 0; z-index: 2; }
.ntpu-weekly tbody th { position: sticky; left: 0; z-index: 1; background: #e9f3f0;
  color: #174a42; text-align: left; padding: .6rem .65rem; vertical-align: middle; }
.ntpu-weekly tbody th small { display: block; font-size: .75rem; color: #3c5b55;
  font-weight: 500; white-space: nowrap; font-variant-numeric: tabular-nums; }
.ntpu-weekly td { background: #fff; height: 3.25rem; }
.ntpu-weekly tr.ntpu-evening td { background: #f2f7f5; }
.ntpu-weekly tr.ntpu-evening th { background: #dcece7; }
.ntpu-weekly tr:last-child > * { border-bottom: 0; }
.ntpu-weekly tr > :last-child { border-right: 0; }
.ntpu-weekly .ntpu-class { background: #e5f2ee; border-left: 3px solid #2a8477;
  border-radius: 6px; padding: .34rem .38rem; overflow-wrap: anywhere; }
.ntpu-weekly .ntpu-class + .ntpu-class { margin-top: .34rem; }
.ntpu-weekly .ntpu-class strong { display: block; color: #143d36; font-weight: 670; }
.ntpu-weekly .ntpu-class small { display: block; color: #365950; font-size: .72rem; }
.ntpu-weekly-pending { margin: .3rem 0 .75rem; }
</style>
"""


def _slot(meeting: dict) -> Slot | None:
    """Accept structured meetings and the labels in earlier schedule results."""
    try:
        if {"day", "start", "end"} <= meeting.keys():
            return Slot(day=meeting["day"], start=meeting["start"], end=meeting["end"],
                        weeks=meeting.get("weeks"))
        match = LEGACY_SLOT.fullmatch(meeting.get("label", ""))
        if match:
            day, start, end = match.groups()
            return Slot(day=DAY_NAMES.index(day) + 1, start=minutes(start), end=minutes(end),
                        weeks=meeting.get("weeks"))
    except ValueError:
        return None
    return None


def _week_label(weeks: frozenset[int] | None) -> str:
    if weeks is None:
        return "週次待確認"
    if weeks == WEEKS:
        return ""
    if weeks == frozenset(range(1, 19, 2)):
        return "單週"
    if weeks == frozenset(range(2, 19, 2)):
        return "雙週"
    runs = []
    for week in sorted(weeks):
        if runs and week == runs[-1][1] + 1:
            runs[-1][1] = week
        else:
            runs.append([week, week])
    parts = [str(first) if first == last else f"{first}–{last}" for first, last in runs]
    return f"第 {'、'.join(parts)} 週"


def _card(course: dict, slots: list[Slot], period: tuple[int, int]) -> str:
    section = escape(course["section_id"])
    title = escape(course["title"])
    class_name = escape(course["class_name"])
    notes = []
    for slot in sorted(slots, key=lambda value: (value.start, value.end)):
        actual = f"{clock(slot.start)}–{clock(slot.end)}" if (slot.start, slot.end) != period else ""
        note = " · ".join(part for part in (actual, _week_label(slot.weeks)) if part)
        if note and note not in notes:
            notes.append(note)
    details = "".join(f"<small>{escape(note)}</small>" for note in notes)
    return (f'<div class="ntpu-class" data-section="{section}">'
            f"<strong>{title}</strong><small>{section} · {class_name}</small>{details}</div>")


def _weekend_list(entries: list[tuple[Slot, dict]]) -> str:
    if not entries:
        return ""
    items = []
    for slot, course in sorted(entries, key=lambda entry: (entry[0].day, entry[0].start, entry[0].end)):
        details = [slot.label(), course["title"], course["section_id"], course["class_name"], _week_label(slot.weeks)]
        text = escape(" · ".join(part for part in details if part))
        items.append(f"<li>{text}</li>")
    return f'<div class="ntpu-weekly-pending"><strong>週末課程</strong><ul>{"".join(items)}</ul></div>'


def timetable_html(classes: list[dict], term: str) -> str:
    cells = defaultdict(dict)
    periods = set(PERIODS)
    unscheduled = []
    weekend = []
    for course in classes:
        slots = [_slot(meeting) for meeting in course["meetings"]]
        if not slots or None in slots:
            unscheduled.append(f"{escape(course['title'])}（{escape(course['section_id'])}）")
        for slot in (value for value in slots if value is not None):
            if slot.day > WEEKDAY_COUNT:
                weekend.append((slot, course))
                continue
            period = next((row for row in PERIODS if row[0] <= slot.start < slot.end <= row[1]),
                          (slot.start, slot.end))
            periods.add(period)
            _, meetings = cells[period, slot.day].setdefault(course["section_id"], (course, []))
            meetings.append(slot)

    days = "".join(f'<th scope="col">星期{day}</th>' for day in DAY_NAMES[:WEEKDAY_COUNT])
    rows = []
    for start, end in sorted(periods):
        period = (start, end)
        name = PERIODS.get(period, "其他時段")
        row_class = ' class="ntpu-evening"' if name == "晚間" else ""
        header = f'<th scope="row">{name}<small>{clock(start)}–{clock(end)}</small></th>'
        day_cells = []
        for day in range(1, WEEKDAY_COUNT + 1):
            cards = "".join(_card(course, slots, period)
                            for course, slots in cells.get((period, day), {}).values())
            day_cells.append(f'<td data-day="{day}">{cards}</td>')
        rows.append(f'<tr data-start="{start}" data-end="{end}"{row_class}>{header}{"".join(day_cells)}</tr>')

    pending = ""
    if unscheduled:
        items = "".join(f"<li>{name}</li>" for name in unscheduled)
        pending = f'<div class="ntpu-weekly-pending"><strong>時段待確認</strong><ul>{items}</ul></div>'
    return (f'{STYLE}<div class="ntpu-weekly-frame" role="region" aria-label="週課表" tabindex="0">'
            f'<table class="ntpu-weekly"><caption>{escape(term)} 週課表</caption>'
            f'<thead><tr><th scope="col">節次／時間</th>{days}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>{_weekend_list(weekend)}{pending}')
