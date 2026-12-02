"""Check input identity and summarize the paired results from both Podman images."""

import argparse
import json
from pathlib import Path


def observed(case):
    return {key: case[key] for key in ("status", "credits", "sections", "issues", "error", "passed",
                                       "hard_valid", "replans", "elapsed_ms", "replanning")}


def compare(before, after):
    if (before["variant"], after["variant"]) != ("baseline", "enhanced"):
        raise ValueError("Expected baseline and enhanced runs in that order")
    if before["input_hashes"] != after["input_hashes"] or before["dataset"] != after["dataset"]:
        raise ValueError("The two runs used different data or test harnesses")
    if before["agent_sha256"] == after["agent_sha256"]:
        raise ValueError("The two runs used identical Agent orchestration code")
    if len(before["cases"]) != 20 or len(after["cases"]) != 20:
        raise ValueError("The two runs must each contain 20 cases")
    rows = []
    for old, new in zip(before["cases"], after["cases"], strict=True):
        for key in ("id", "fixture", "year_level", "question", "input_sha256", "offerings_sha256",
                    "transcript_sha256", "expected", "known_feasible_case"):
            if old[key] != new[key]:
                raise ValueError(f"Input mismatch in {old['id']} ({key})")
        rows.append({"id": old["id"], "title": old["title"], "purpose": old["purpose"],
                     "fixture": old["fixture"], "known_feasible_case": old["known_feasible_case"],
                     "before": observed(old), "after": observed(new)})
    return {
        "dataset": before["dataset"], "exact_input_match": True, "input_hashes": before["input_hashes"],
        "agent_hashes": {"baseline": before["agent_sha256"], "enhanced": after["agent_sha256"]},
        "baseline": before["metrics"], "enhanced": after["metrics"],
        "improved": [row["id"] for row in rows if not row["before"]["passed"] and row["after"]["passed"]],
        "regressed": [row["id"] for row in rows if row["before"]["passed"] and not row["after"]["passed"]],
        "cases": rows,
    }


def markdown(result):
    before, after = result["baseline"], result["enhanced"]
    lines = ["# 配對實驗結果", "", "| 指標 | 作業二基準 | 作業三改進 |", "| --- | ---: | ---: |"]
    for label, value, total in (("整體預期一致", "passed", "cases"),
                                ("已知有解案例成功", "feasible_success", "known_feasible"),
                                ("回報可行方案通過獨立檢查", "hard_valid", "reported_feasible")):
        lines.append(f"| {label} | {before[value]}/{before[total]} | {after[value]}/{after[total]} |")
    for label, key in (("模型呼叫總數", "llm_calls"), ("重排總數", "replans"),
                       ("單案重排最大值", "max_replans"), ("回報可行但有違規的案例", "unsafe_feasible")):
        lines.append(f"| {label} | {before[key]} | {after[key]} |")
    for label, key in (("單題中位數毫秒", "median_elapsed_ms"), ("單題 P95 毫秒", "p95_elapsed_ms")):
        lines.append(f"| {label} | {before[key]:.2f} | {after[key]:.2f} |")
    lines += ["", "| 案例 | 描述 | 基準狀態／學分 | 改進狀態／學分 | 重排次數 |",
              "| --- | --- | --- | --- | ---: |"]
    for case in result["cases"]:
        old, new = case["before"], case["after"]
        old_credits = old["credits"] if old["credits"] is not None else "-"
        new_credits = new["credits"] if new["credits"] is not None else "-"
        lines.append(f"| {case['id']} | {case['title']} | {old['status']}／{old_credits} | "
                     f"{new['status']}／{new_credits} | {new['replans']} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    args = parser.parse_args()
    baseline = json.loads((args.results / "baseline.json").read_text(encoding="utf-8"))
    enhanced = json.loads((args.results / "enhanced.json").read_text(encoding="utf-8"))
    summary = compare(baseline, enhanced)
    (args.results / "comparison.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                                                   encoding="utf-8")
    table = markdown(summary)
    (args.results / "comparison.md").write_text(table, encoding="utf-8")
    print(table, end="")
    return int(summary["enhanced"]["passed"] != summary["enhanced"]["cases"] or bool(summary["regressed"]))


if __name__ == "__main__":
    raise SystemExit(main())
