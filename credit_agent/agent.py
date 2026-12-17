"""A goal-directed agent with a bounded, observation-driven workflow."""

from __future__ import annotations

import hashlib
import re
import sqlite3
import time
from collections import Counter, deque
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from . import __version__
from .data import (
    DATA_DIR, DAY_NAMES, InputError, Profile, Slot, TranscriptRow, dump_json,
    import_offerings, import_transcript, load_rules, load_snapshot, match_rules,
)
from .tools import (
    REPLAN_NODE_LIMIT, Preferences, audit_credits, draft_schedule, find_offerings, lookup_rules,
    mentions_rule_id, normalized, replan_schedule, validate_schedule,
)

INTENT_TERMS = {
    "audit": ("畢業", "缺額", "缺哪些", "還缺", "稽核", "學分檢核", "已修", "採計"),
    "rules": ("規章", "課規", "條文", "規定", "門檻", "cpe", "外語", "通識"),
    "courses": ("開課", "查課", "課程查詢", "有哪些課", "流水號"),
    "plan": ("排課", "選課", "規劃", "安排", "課表", "可修"),
    "validate": ("驗證", "衝堂", "檢查課表"),
}
INTENT_NAMES = {"audit": "學分檢核", "rules": "規章查詢", "courses": "開課查詢",
                "plan": "排課", "validate": "驗證指定課表"}
CREDIT_DIGITS = dict(zip("零一二三四五六七八九", range(10), strict=True)) | {"〇": 0, "兩": 2}
CREDIT_SHORT_TENS = {"廿": 20, "卅": 30, "卌": 40}
CREDIT_CHARACTERS = "".join(CREDIT_DIGITS) + "十廿卅卌百千萬億點負"
ARABIC_AMOUNT = r"-?\d+(?:\.\d{1,2})?"
CREDIT_AMOUNT = rf"({ARABIC_AMOUNT}|-?[{CREDIT_CHARACTERS}]+)"
CREDIT_BOUNDARY = rf"(?<![\d.{CREDIT_CHARACTERS}])"
EXACT_CREDIT_CLAUSE = re.compile(
    rf"(?:^|[,;:])(?:恰好|剛好|正好|目標(?:為|是)?)?{CREDIT_AMOUNT}學分(?=$|[,;:])"
)
DAY = r"(?:週|周|星期|禮拜)([一二三四五六日天1-7])(上午|早上|下午|晚上|全天)?"
AVOID = r"(?:不要排課|不要排|不排課|不排|避開|禁排)"
DAY_WINDOWS = {"上午": (0, 720), "早上": (0, 720), "下午": (720, 1080),
               "晚上": (1080, 1440), "全天": (0, 1440), "": (0, 1440)}
SECTION = r"[a-z]\d{4}"
SECTION_LIST = rf"{SECTION}(?:(?:、|,|和|及|與)?{SECTION})*"
PIN = re.compile(rf"(?:保留|必選|固定)(?:班別)?[:]?({SECTION_LIST})(?![a-z0-9])")


@dataclass
class Session:
    profile: Profile
    preferences: Preferences = field(default_factory=Preferences)
    revision: int = 0
    last_task: str | None = None
    last_sections: list[str] = field(default_factory=list)
    recent: deque = field(default_factory=lambda: deque(maxlen=5))


def credit_number(value: str) -> Decimal:
    if re.fullmatch(ARABIC_AMOUNT, value):
        return Decimal(value)

    negative = value.startswith(("負", "-"))
    whole, point, fraction = (value[1:] if negative else value).partition("點")
    tens = re.fullmatch(r"([一二兩三四五六七八九]?)十([一二兩三四五六七八九]?)", whole)
    if whole and all(digit in CREDIT_DIGITS for digit in whole):
        integer = "".join(str(CREDIT_DIGITS[digit]) for digit in whole)
    elif tens:
        integer = str(10 * CREDIT_DIGITS.get(tens[1], 1) + CREDIT_DIGITS.get(tens[2], 0))
    elif whole[:1] in CREDIT_SHORT_TENS and whole[1:] in ("", *CREDIT_DIGITS):
        integer = str(CREDIT_SHORT_TENS[whole[0]] + CREDIT_DIGITS.get(whole[1:], 0))
    else:
        raise InputError("CREDIT_RANGE", "學分限制需介於 0 至 40，請確認數字。",
                         "例如「規劃二十學分」或「十六至十八學分」。")

    sign = "-" if negative else ""
    if not point:
        return Decimal(sign + integer)
    if not 1 <= len(fraction) <= 2 or any(digit not in CREDIT_DIGITS for digit in fraction):
        raise InputError("CREDIT_RANGE", "學分小數最多可輸入兩位。", "例如「二十點五學分」。")
    decimal_digits = "".join(str(CREDIT_DIGITS[digit]) for digit in fraction)
    return Decimal(f"{sign}{integer}.{decimal_digits}")


def preference_update(text: str, previous: Preferences) -> tuple[Preferences, bool]:
    bounds = re.search(CREDIT_BOUNDARY + CREDIT_AMOUNT + r"(?:至|到|~|–|—|-)" + CREDIT_AMOUNT + r"學分", text)
    lower = re.search(r"(?:至少|最少|下限(?:為|改成|改為)?)" + CREDIT_AMOUNT + r"學分", text)
    upper = re.search(r"(?:最多|至多|不超過|上限(?:為|改成|改為)?)" + CREDIT_AMOUNT + r"學分", text)
    minimum = credit_number(lower[1]) if lower else credit_number(bounds[1]) if bounds else previous.minimum
    maximum = credit_number(upper[1]) if upper else credit_number(bounds[2]) if bounds else previous.maximum
    has_range_change = bool(bounds or lower or upper)
    target = previous.target_credits
    exact = None
    if has_range_change:
        target = None
    else:
        exact = (
            re.search(r"(?:規劃|安排|排出?|想修|要修|希望修|改成|改為|調整成|調整為|課表|目標(?:為|是)?)(?:一份|一個)?"
                      + CREDIT_AMOUNT + r"學分", text)
            or re.search(rf"(?<![\d.\-大第{CREDIT_CHARACTERS}])" + CREDIT_AMOUNT + r"學分(?:的)?課表", text)
            or re.fullmatch(CREDIT_AMOUNT + r"學分[。！？!?]?", text)
        )
        if exact is None:
            for sentence in re.split(r"[。!?]", text):
                if any(term in sentence for term in INTENT_TERMS["plan"]):
                    exact = EXACT_CREDIT_CLAUSE.search(sentence)
                    if exact:
                        break
        if exact:
            target = credit_number(exact[1])
    if any(term in text for term in INTENT_TERMS["plan"]) or changed_credit_only(text):
        # Never silently reuse an old credit limit when a new amount is ambiguous.
        amounts = re.sub(r"(?:已修|取得|已採計|已通過)(?:總計|共)?[,：:]?" + CREDIT_AMOUNT + "學分", "", text)
        amounts = re.sub(CREDIT_BOUNDARY + CREDIT_AMOUNT + r"(?:至|到|~|–|—|-)" + CREDIT_AMOUNT + "學分",
                         "", amounts)
        other = re.findall(CREDIT_AMOUNT + "學分", amounts)
        if (len(other) > int(bool(lower)) + int(bool(upper)) + int(bool(exact))
                or (bounds and (lower or upper))
                or re.search(r"[\d一二三四五六七八九十](?:或|、|/)" + CREDIT_AMOUNT + "學分", text)):
            raise InputError("CREDIT_AMBIGUOUS", "無法確認唯一的學分目標。",
                             "請指定「規劃 20 學分」或「規劃 16 至 20 學分」，也可以使用快速試排。")
    if not 0 <= minimum <= maximum <= 40 or (target is not None and not 0 <= target <= 40):
        raise InputError("CREDIT_RANGE", "學分限制需介於 0 至 40，且下限不能大於上限。",
                         "請重述學分條件，例如「規劃 20 學分」或「16 至 18 學分」。")

    clear = "取消避開時段" in text or "清除避開時段" in text
    avoid_text = text.replace("取消避開時段", "").replace("清除避開時段", "")
    matches = re.findall(AVOID + DAY + "|" + DAY + AVOID, avoid_text)
    if len(re.findall(AVOID, avoid_text)) != len(matches) or (clear and matches):
        raise InputError("CONSTRAINT_UNSUPPORTED", "目前無法確認你要避開的時段。",
                         "請使用「避開週五下午」或「星期三不要排課」這類句型。")
    slots = []
    for first_day, first_part, second_day, second_part in matches:
        day, part = (first_day, first_part) if first_day else (second_day, second_part)
        day = "日" if day == "天" else day
        start, end = DAY_WINDOWS[part]
        slots.append(Slot(day=int(day) if day.isdigit() else DAY_NAMES.index(day) + 1,
                          start=start, end=end))
    priority = previous.prioritize_required
    priority_change = bool(re.search(r"優先(?:安排)?(?:缺少的)?必修", text))
    if priority_change:
        priority = "不優先" not in text
    pinned = previous.pinned
    unpin = "清除保留班別" in text or "取消保留班別" in text
    pin_text = text.replace("清除保留班別", "").replace("取消保留班別", "")
    pin_groups = PIN.findall(pin_text)
    if (len(re.findall("保留|必選|固定", pin_text)) != len(pin_groups) or (pin_groups and unpin)
            or (pin_groups and re.search(r"[、,和及與][a-z]\d", PIN.sub("", pin_text)))):
        raise InputError("PIN_FORMAT", "請指定要保留的班別流水號。",
                         "例如「保留 U2287、U2296」或「清除保留班別」。")
    if unpin:
        pinned = ()
    elif pin_groups:
        pinned = tuple(dict.fromkeys(key.upper() for group in pin_groups for key in re.findall(SECTION, group)))
    updated = replace(previous, minimum=minimum, maximum=maximum, pinned=pinned,
                      blocked=() if clear else tuple(slots) if matches else previous.blocked,
                      prioritize_required=priority, target_credits=target)
    return updated, bool(has_range_change or exact or matches or clear or priority_change or pin_groups or unpin)


def changed_credit_only(text: str) -> bool:
    return bool(re.match(r"(?:改成|改為|調整成|調整為|目標)", text) or re.fullmatch(
        rf"(?:{CREDIT_AMOUNT}(?:學分)?(?:或|、|/))?{CREDIT_AMOUNT}學分[。!?]?", text))


def input_hash(question: str, session: Session, transcript: bytes | None, offerings: bytes | None) -> str:
    digest = hashlib.sha256()
    for value in (question.encode("utf-8"), session.profile.model_dump_json().encode("utf-8"),
                  dump_json(session.preferences.summary()).encode("utf-8"),
                  transcript or b"", offerings or b""):
        digest.update(hashlib.sha256(value).digest())
    return digest.hexdigest()


class Run:
    def __init__(self, result: dict):
        self.result = result
        self.deadline = time.monotonic() + 60

    def step(self, event: str, message: str, **payload) -> None:
        self.result["trace"].append({"step": len(self.result["trace"]) + 1, "event": event,
                                     "message": message, **payload})

    def tool(self, name, arguments, function, summarize):
        self.step("tool_call", name, arguments=arguments)
        started = time.perf_counter()
        try:
            if time.monotonic() >= self.deadline:
                raise InputError("TIME_BUDGET", "已達單題時間上限。", "縮小輸入後重新執行。")
            value = function()
            if time.monotonic() >= self.deadline:
                raise InputError("TIME_BUDGET", "工具執行逾時。", "縮小輸入後重新執行。")
        except InputError as error:
            self.step("observation", name, status="error", error=error.details(),
                      elapsed_ms=round((time.perf_counter() - started) * 1000, 2))
            raise
        self.step("observation", name, status="ok", output=summarize(value),
                  elapsed_ms=round((time.perf_counter() - started) * 1000, 2))
        return value


class Agent:
    def __init__(self, data_dir: Path = DATA_DIR, database: Path | None = None, *, interpreter=None):
        from .local_llm import LocalParser
        self.interpreter = LocalParser() if interpreter is None else interpreter
        self.rules = load_rules(data_dir)
        self.snapshot = load_snapshot(data_dir)
        self.public_offerings = (data_dir / "offerings.csv").read_bytes()
        self.database = database

    def run(self, session: Session, question: str, transcript: bytes | None = None,
            offerings: bytes | None = None, *, form: bool = False) -> dict:
        started = time.perf_counter()
        result = {"run_id": uuid4().hex[:16], "created_at": datetime.now(timezone.utc).isoformat(),
                  "agent_version": __version__, "rule_version": self.rules.version,
                  "term": self.snapshot.term, "snapshot": self.snapshot.model_dump(),
                  "input_sha256": input_hash(question, session, transcript, offerings),
                  "status": "ok", "trace": [], "llm_calls": 0, "replans": 0}
        run = Run(result)
        result["snapshot"]["input"] = "內建校方快照" if offerings is None else "使用者匯入"
        run.step("input", "收到本次問題及資料設定", sha256=result["input_sha256"])
        try:
            # Commit only after the full workflow succeeds. A failed review must not
            # leave stale preferences or expose a partial schedule as a final answer.
            pending = replace(session, last_sections=session.last_sections.copy())
            self._execute(run, pending, question, transcript, offerings, form=form)
            self._review(run, question)
            session.preferences, session.revision = pending.preferences, pending.revision
            session.last_task, session.last_sections = pending.last_task, pending.last_sections
        except InputError as error:
            for key in ("schedule", "projection", "audit", "courses", "rules", "replanning", "excluded", "advice"):
                result.pop(key, None)
            result.update(status="needs_action", error=error.details(), message=error.message)
            run.step("decision", "資料或條件需要補正，停止目前工作流", code=error.code)
        result["revision"] = session.revision
        result["preferences"] = session.preferences.summary()
        run.step("result", result["message"], status=result["status"])
        result["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 2)
        summary = {key: result[key] for key in ("run_id", "created_at", "rule_version", "term",
                                               "input_sha256", "status", "elapsed_ms", "llm_calls")}
        summary.update(task=result.get("task"), revision=session.revision, agent_version=__version__,
                       error_code=result.get("error", {}).get("code"))
        session.recent.append(summary)
        if self.database is not None:
            try:
                write_summary(self.database, summary)
            except (OSError, sqlite3.Error):
                result["log_status"] = "本次執行摘要無法寫入 SQLite。"
        return result

    def _review(self, run, question):
        from .advice import review
        review(self.interpreter, run, question)

    def _parse(self, run, session, question, section_ids, form):
        from .local_llm import interpret
        return interpret(self.interpreter, run, session, question, section_ids, self._route, form=form)

    def _execute(self, run: Run, session: Session, question: str,
                 transcript: bytes | None, imported_offerings: bytes | None, *, form: bool) -> None:
        result = run.result
        if not question.strip() or len(question) > 600:
            raise InputError("QUESTION_LENGTH", "請輸入 1 至 600 字的問題。",
                             "例如「我還缺哪些畢業要求？」。")
        run.step("decision", "確認適用的課規版本，再決定要用哪些工具")
        rules = run.tool("match_rules", {"department": "資工系學士班", "admission_year": session.profile.admission_year},
                         lambda: match_rules(session.profile, self.rules),
                         lambda value: {"version": value.version, "course_count": len(value.catalog)})
        text = normalized(question)
        separated = re.sub(r"(?i)([a-z]\d{4})\s+(?=[a-z]\d{4})", r"\1、", question)
        section_ids = list(dict.fromkeys(value.upper() for value in re.findall(
            rf"(?<![a-z0-9]){SECTION}(?![a-z0-9])", normalized(separated))))
        preferences, changed, task = self._parse(run, session, question, section_ids, form)
        result["task"] = task
        if task in {"courses", "plan", "validate"}:
            self._check_term(text)
        if task == "plan" and set(section_ids) - set(preferences.pinned):
            raise InputError("PIN_FORMAT", "請說明要保留或驗證哪些班別。",
                             "例如「規劃 20 學分，保留 U2287」或「驗證 U2287、U2296」。")
        old_revision = session.revision
        if preferences != session.preferences:
            session.preferences = preferences
            session.revision += 1
        run.step("decision", f"執行{INTENT_NAMES[task]}工作流", task=task,
                 previous_revision=old_revision, revision=session.revision,
                 invalidated_previous_schedule=old_revision != session.revision)
        defaults = (rules.total_rule_id, "GEN-DIM") if task == "rules" else (rules.total_rule_id,)
        if task in {"plan", "validate"}:
            defaults += ("ENROLL-MIN", "PREREQ-DATA", "PREREQ-AI")
        result["rules"] = run.tool("lookup_rules", {"version": rules.version, "default_rule_ids": defaults},
                                   lambda: lookup_rules(rules, text, defaults),
                                   lambda values: {"rule_ids": [value["rule_id"] for value in values]})
        if task == "rules":
            result["message"] = f"找到 {len(result['rules'])} 則相關規章摘要。"
            return
        if task != "courses":
            if transcript is None:
                raise InputError("TRANSCRIPT_REQUIRED", "學分檢核和排課需要修課紀錄。",
                                 "用課名登錄、匯入去識別 CSV，或使用示範資料。")
            rows = run.tool("import_transcript", {"format": "UTF-8 CSV"},
                            lambda: import_transcript(transcript, rules), lambda value: {"rows": len(value)})
            audit = run.tool("audit_credits", {"row_count": len(rows), "version": rules.version},
                             lambda: audit_credits(rules, session.profile, rows),
                             lambda value: {"counted": value.report["total"], "status": value.report["status"],
                                            "required_missing": len(value.report["missing_required"]),
                                            "evidence_pending": sum(e["state"] == "unknown"
                                                                    for e in value.report["evidence"])})
            result["audit"] = audit.report
            if task == "audit":
                result["message"] = f"目前採計 {audit.report['total']}／{rules.total} 學分，檢核結果為{audit.report['status']}。"
                return
        data = self.public_offerings if imported_offerings is None else imported_offerings
        enrolled = run.tool("import_offerings", {"term": self.snapshot.term, "input": result["snapshot"]["input"]},
                            lambda: import_offerings(data, rules, self.snapshot.term), lambda value: {"sections": len(value)})
        result["snapshot"]["section_count"] = len(enrolled)
        if task == "courses":
            found = [item for item in enrolled.values()
                     if item.section_id in section_ids or normalized(rules.catalog[item.course_id].title) in text]
            if set(section_ids) - enrolled.keys():
                raise InputError("UNKNOWN_SECTION", "查無指定流水號。",
                                 "請核對 115-1 的開課清單。")
            result["courses"] = [{"section_id": item.section_id, "course_id": item.course_id,
                                  "title": rules.catalog[item.course_id].title, "class_name": item.class_name,
                                  "credits": rules.catalog[item.course_id].credits,
                                  "meetings": [slot.label() for slot in item.meetings], "review": item.review}
                                 for item in (found or list(enrolled.values()))]
            result["message"] = f"{self.snapshot.term} 開課清單有 {len(result['courses'])} 筆符合顯示條件。"
            return
        def validate(ids: list[str]) -> dict:
            return run.tool("validate_schedule", {"section_ids": ids, **preferences.summary()},
                            lambda: validate_schedule(ids, enrolled, rules, session.profile, audit, preferences),
                            lambda value: {"feasible": value["feasible"], "credits": value["credits"],
                                           "issues": [item["code"] for item in value["issues"]]})

        if task == "validate":
            selected = section_ids or (session.last_sections if changed else [])
            if not selected:
                raise InputError("SECTIONS_REQUIRED", "驗證課表需要開課流水號。",
                                 "例如「驗證 U2287、U2345」。")
        else:
            if preferences.pinned:
                run.step("decision", "先驗證保留班別，只允許尚待補足學分的組合進入試排")
                fixed = validate(list(preferences.pinned))
                if any(issue["code"] != "CREDIT_MIN" for issue in fixed["issues"]):
                    session.last_task, session.last_sections = task, []
                    result.update(status="blocked_schedule", schedule=fixed,
                                  message="保留班別未通過驗證。請調整班別或條件後再試排。")
                    run.step("decision", "保留班別與限制互斥，停止試排，保留原始選擇")
                    return
            run.step("decision", "已取得學分缺額，搜尋同學期班別並套用先修與時段條件")
            available, excluded = run.tool(
                "find_offerings", {"sections": len(enrolled), **preferences.summary()},
                lambda: find_offerings(enrolled, rules, session.profile, audit, preferences),
                lambda value: {"eligible_sections": len(value[0]),
                               "excluded_reasons": dict(Counter(item["code"] for item in value[1]))},
            )
            run.step("decision", "根據缺額與可用班別產生一份排序式草案")
            selected, skipped = run.tool(
                "draft_schedule", {"eligible_sections": len(available), **preferences.summary()},
                lambda: draft_schedule(available, rules, audit, preferences),
                lambda value: {"section_ids": value[0], "skipped_conflicts": len(value[1])},
            )
            result["excluded"] = excluded + skipped
        run.step("decision", "用獨立檢查重新驗證整份課表")
        schedule = validate(selected)
        if task == "plan" and {issue["code"] for issue in schedule["issues"]} == {"CREDIT_MIN"}:
            minimum = schedule["effective_minimum"]
            run.step("decision", "第一版只差學分，保留條件並搜尋其他班別組合",
                     trigger="CREDIT_MIN", current_credits=schedule["credits"], effective_minimum=minimum)
            result["replans"] += 1
            search = run.tool(
                "replan_schedule", {"eligible_sections": len(available), "effective_minimum": minimum,
                                    "node_limit": REPLAN_NODE_LIMIT, **preferences.summary()},
                lambda: replan_schedule(available, rules, audit, preferences, minimum, node_limit=REPLAN_NODE_LIMIT),
                lambda value: value.summary(),
            )
            replanning = result["replanning"] = {
                **search.summary(), "trigger": "CREDIT_MIN", "baseline_sections": selected,
                "baseline_credits": schedule["credits"],
            }
            if search.candidate_sections is not None:
                run.step("decision", "對重排候選課表再執行獨立驗證")
                candidate = validate(list(search.candidate_sections))
                replanning["status"] = "recovered" if candidate["feasible"] else "validation_failed"
                if candidate["feasible"]:
                    schedule = candidate
                    result["excluded"] = excluded

        result["schedule"] = schedule
        session.last_task, session.last_sections = task, selected if task == "validate" else []
        if schedule["feasible"]:
            run.step("decision", "草案通過，另算所有候選課通過後的學分")
            assumed = tuple(TranscriptRow(course_id=item["course_id"], term=self.snapshot.term,
                                         credits=item["credits"], status="passed") for item in schedule["classes"])
            estimate = run.tool("audit_credits", {"basis": "所有候選班別通過", "added": len(assumed)},
                                lambda: audit_credits(rules, session.profile, rows + assumed),
                                lambda value: {"projected_total": value.report["total"]})
            result["projection"] = {k: estimate.report[k] for k in ("total", "missing_total", "categories")}
            result["message"] = f"課表通過已載明條件驗證，共 {schedule['credits']} 學分。"
        else:
            run.step("decision", "有未滿足條件，保留草案與原因並結束本次排課")
            result["status"] = "blocked_schedule"
            status = result.get("replanning", {}).get("status")
            result["message"] = {
                "node_limit": "重排已達搜尋上限，尚未找到符合條件的課表。",
                "search_exhausted": "目前候選班別無法組成符合條件的課表。請依驗證結果調整限制或班別。",
                "validation_failed": "重排候選課表未通過獨立驗證。請依驗證結果調整限制或班別。",
            }.get(status, "草案未通過。請依驗證結果調整限制或班別。")

    def _check_term(self, text: str) -> None:
        requested = re.findall(r"(?<!\d)(\d{3})[-年學年度]+(?:第)?([12])(?:學期)?(?!\d)", text)
        if any(f"{year}-{term}" != self.snapshot.term for year, term in requested) or (
            "下學期" in text and not requested
        ):
            raise InputError("TERM_UNAVAILABLE", f"目前收錄的校方開課快照是 {self.snapshot.term}。",
                             f"請指定 {self.snapshot.term} 試排。其他學期須先建檔。")

    def _route(self, session: Session, text: str, changed: bool, sections: list[str]) -> str:
        signals = {task: any(word in text for word in words) for task, words in INTENT_TERMS.items()}
        if text.startswith("驗證") or (sections and signals["validate"]):
            return "validate"
        if any(word in text for word in ("保留", "必選", "固定")):
            return "plan"
        if changed and not signals["plan"] and not signals["validate"] and session.last_task:
            return session.last_task
        if signals["plan"] and not (signals["courses"] and not changed and not signals["audit"]):
            return "plan"
        if signals["courses"]:
            return "courses"
        if changed:
            return "plan"
        if signals["audit"]:
            return "audit"
        if signals["rules"] or any(mentions_rule_id(key, text) for key in self.rules.references):
            return "rules"
        raise InputError("NEED_INTENT", "請指出要查規章、檢核學分、查開課或規劃課表。",
                         "例如「我還缺哪些畢業要求？」或「查詢開課」。")


def write_summary(database: Path, summary: dict) -> None:
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database, timeout=2)) as connection:
        with connection:
            connection.execute("CREATE TABLE IF NOT EXISTS agent_runs (run_id TEXT PRIMARY KEY, summary TEXT NOT NULL)")
            connection.execute("INSERT INTO agent_runs VALUES (?, ?)", (summary["run_id"], dump_json(summary)))
