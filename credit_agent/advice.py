"""Dispatch a second, locally chosen tool using only verified observations."""
from .data import DAY_NAMES, InputError
from .local_llm import infer


def weekly_load(result):
    meetings = [m for row in result["schedule"]["classes"] for m in row["meetings"]]
    days = sorted({m["day"] for m in meetings})
    labels = "、".join("週" + DAY_NAMES[i-1] for i in days)
    return f"這份課表有 {len(days)} 天上課，分布在{labels}。" if days else "目前沒有可列出的上課時段。"


def required_progress(result):
    missing = {c["course_id"] for c in result["audit"]["missing_required"]}
    selected = [c["title"] for c in result.get("schedule", {}).get("classes", [])
                if c["course_id"] in missing]
    if "projection" in result:
        return f"目前還缺 {len(missing)} 門系必修。這份課表包含其中 {len(selected)} 門，須通過後才能採計。"
    first = "、".join(c["title"] for c in result["audit"]["missing_required"][:3])
    return f"尚缺 {len(missing)} 門系必修，可先核對{first}。" if first else "已符合本版逐門系必修檢查。"


def credit_gap(result):
    audit = result["audit"]
    if "projection" in result:
        return (f"目前採計 {audit['total']} 學分，若本次全數通過，預估採計 {result['projection']['total']} "
                f"學分，距總門檻仍差 {result['projection']['missing_total']} 學分。")
    return f"目前距總門檻還差 {audit['missing_total']} 學分。必修及非學分條件須另行核對。"


def conflict_reason(result):
    return result["schedule"]["issues"][0]["message"]


def next_fix(result):
    return result["schedule"]["issues"][0]["remedy"]


def course_times(result):
    courses = result["courses"]
    if not courses:
        return "本學期沒有比對到開課班別。"
    c = courses[0]
    return f"首筆 {c['section_id']} {c['title']} 的上課時段為{'、'.join(c['meetings']) or '待確認'}。"


def course_credits(result):
    values = sorted({i["credits"] for i in result["courses"]})
    return "本次查到的單班學分有 " + "、".join(map(str, values)) + "。" if values else "沒有學分資料。"


def rule_location(result):
    r = result["rules"][0]
    return f"可先查閱 {r['rule_id']} 的原文位置「{r['locator']}」，連結在規章來源。"


def rule_summary(result):
    return result["rules"][0]["summary"]


# Only these functions are eligible. No model text is executed or used as arguments.
MENU = {
    "plan": [(weekly_load, "課表的上課日分布"), (required_progress, "這次涵蓋的缺修必修"),
             (credit_gap, "通過後的學分預估")],
    "audit": [(credit_gap, "距離畢業總學分的缺額"), (required_progress, "缺修必修課程")],
    "courses": [(course_times, "班別時間"), (course_credits, "班別學分")],
    "rules": [(rule_location, "原始條文位置"), (rule_summary, "規章重點")],
    "blocked": [(conflict_reason, "未通過原因"), (next_fix, "如何調整")],
}


def review(parser, run, question):
    result = run.result
    task = result["task"]
    group = "blocked" if result["status"] == "blocked_schedule" else "plan" if task == "validate" else task
    available = {func.__name__: (func, label) for func, label in MENU[group]}
    tools = {key: pair[1] for key, pair in available.items()}
    # Send aggregate values only. No raw CSV, student profile or tool text.
    observation = {"task": task, "status": result["status"], "replans": result["replans"]}
    if "schedule" in result:
        schedule = result["schedule"]
        observation.update(credits=schedule["credits"], feasible=schedule["feasible"],
                           issues=sorted({i["code"] for i in schedule["issues"]}))
    if "audit" in result:
        observation.update(total=result["audit"]["total"], missing=result["audit"]["missing_total"],
                           missing_required=len(result["audit"]["missing_required"]))
    if "projection" in result:
        observation["projected"] = result["projection"]["total"]
    if "courses" in result:
        observation["sections"] = len(result["courses"])
    if task == "rules":
        observation["references"] = len(result["rules"])
    selection = infer(run, "review", lambda: parser.select(question, observation, tools),
                      observation=observation, tools=tools)
    if selection.tool not in available:
        raise InputError("LLM_TOOL", "本機模型未選到可用工具。", "請重新執行。")
    func, label = available[selection.tool]
    run.step("decision", f"依模型選擇執行「{label}」", tool=selection.tool)
    note = run.tool(selection.tool, {"task": task}, lambda: func(result), lambda x: {"answer": x})
    result["advice"] = {"tool": selection.tool, "label": label, "answer": note}
