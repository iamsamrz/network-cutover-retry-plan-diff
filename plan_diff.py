"""Compare retry windows, readiness blockers, and required checks."""

import argparse
from datetime import datetime, timedelta, timezone
from html import escape
import json
from pathlib import Path
import sys


SCHEDULE_LABELS = {
    "window_start": "Window start",
    "window_end": "Window end",
    "planned_finish": "Planned finish",
    "rollback_deadline": "Rollback cutoff",
    "rollback_slack_seconds": "Rollback slack (seconds)",
}


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("timestamps must include a UTC offset")
    parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    if parsed.utcoffset() is None:
        raise ValueError("timestamps must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def unique_keys(pairs):
    document = {}
    for key, value in pairs:
        if key in document:
            raise ValueError(f"duplicate JSON key: {key}")
        document[key] = value
    return document


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)


def same_value(first, second):
    return type(first) is type(second) and first == second


def read_bundle(directory):
    plan = read_json(directory / "plan.json")
    planner = read_json(directory / "planner-report.json")
    readiness = read_json(directory / "readiness-report.json")
    rules = read_json(directory / "check-rules.json")
    checks = read_json(directory / "checks.json")["checks"]

    start, end = timestamp(plan["window_start"]), timestamp(plan["window_end"])
    finish = timestamp(planner["planned_finish"])
    deadline = timestamp(planner["rollback_deadline"])
    durations = (plan["rollback_minutes"], plan["verification_minutes"])
    if start >= end or any(type(minutes) is not int or minutes <= 0 for minutes in durations):
        raise ValueError("plan needs an ordered window and positive rollback and verification durations")
    slack = (deadline - finish).total_seconds()
    if (deadline != end - timedelta(minutes=sum(durations))
            or not same_value(planner["rollback_slack_seconds"], int(slack))
            or slack != int(slack)
            or planner["status"] != ("fits" if slack >= 0 else "insufficient_rollback_time")):
        raise ValueError("planner report conflicts with its window or rollback allowance")

    if (timestamp(readiness["retry_start"]) != start
            or timestamp(readiness["planned_finish"]) != finish
            or timestamp(readiness["rollback_deadline"]) != deadline
            or not same_value(readiness["rollback_slack_seconds"], int(slack))):
        raise ValueError("readiness report conflicts with the plan or planner report")

    raw_blockers = readiness["blockers"]
    if (not isinstance(raw_blockers, list)
            or readiness["status"] != ("blocked" if raw_blockers else "ready_for_retry")):
        raise ValueError("readiness status conflicts with its blockers")
    blockers = {}
    for item in raw_blockers:
        code, check = item["code"], item.get("check", "")
        if (not isinstance(code, str) or not code.strip() or not isinstance(check, str)
                or (code, check) in blockers or not isinstance(item["reason"], str)):
            raise ValueError("readiness blockers need unique codes or code-and-check pairs and a reason")
        blockers[code, check] = item

    if not isinstance(rules, dict) or not rules or not isinstance(checks, dict) or rules.keys() != checks.keys():
        raise ValueError("check rules and evaluated results must cover the same checks")
    expected_blocked_checks = set()
    for name, result in checks.items():
        rule = rules[name]
        if (not name.strip() or not isinstance(rule, dict)
                or rule.keys() != {"metric", "expected", "max_age_seconds"}
                or not isinstance(rule["metric"], str) or not rule["metric"].strip()
                or type(rule["expected"]) not in (str, int, bool)
                or type(rule["max_age_seconds"]) is not int or rule["max_age_seconds"] < 0
                or result not in ("pass", "fail", "pending")):
            raise ValueError("invalid check rule or evaluated result")
        if result != "pass":
            expected_blocked_checks.add(name)
    actual_blocked_checks = {check for code, check in blockers if code == "check_unresolved"}
    if (actual_blocked_checks != expected_blocked_checks
            or (("short_window", "") in blockers) != (slack < 0)):
        raise ValueError("readiness blockers conflict with the schedule or evaluated checks")

    return {
        "status": readiness["status"],
        "schedule": {
            "window_start": start.isoformat(), "window_end": end.isoformat(),
            "planned_finish": finish.isoformat(), "rollback_deadline": deadline.isoformat(),
            "rollback_slack_seconds": int(slack),
        },
        "rules": rules,
        "blockers": blockers,
    }


def compare(original, revised):
    before, after = original["rules"], revised["rules"]
    removed = sorted(before.keys() - after.keys())
    added = sorted(after.keys() - before.keys())
    changed = [name for name in sorted(before.keys() & after.keys())
               if any(not same_value(before[name][field], after[name][field]) for field in before[name])]
    old_blockers, new_blockers = original["blockers"], revised["blockers"]
    return {
        "status": "review_required" if new_blockers or removed or changed else "clear",
        "readiness": {"before": original["status"], "after": revised["status"]},
        "schedule": {field: {"before": original["schedule"][field], "after": revised["schedule"][field]}
                     for field in SCHEDULE_LABELS},
        "checks": {
            "removed": [{"name": name, "before": before[name]} for name in removed],
            "added": [{"name": name, "after": after[name]} for name in added],
            "changed": [{"name": name, "before": before[name], "after": after[name]} for name in changed],
        },
        "resolved_blockers": [old_blockers[key] for key in sorted(old_blockers.keys() - new_blockers.keys())],
        "current_blockers": [new_blockers[key] for key in sorted(new_blockers)],
    }


def markdown_text(value):
    return "".join("\\" + char if char in "\\`*_{}[]~|" else char
                   for char in escape(" ".join(value.split()), quote=False))


def markdown(report):
    title = "CLEAR" if report["status"] == "clear" else "REVIEW REQUIRED"
    lines = [
        "# Cutover retry plan diff", "", f"**{title}**", "",
        f"- Upstream readiness before: {report['readiness']['before']}",
        f"- Upstream readiness after: {report['readiness']['after']}",
        "", "## Schedule (UTC)", "",
        "| Field | Original | Revised |", "| --- | --- | --- |",
    ]
    for field, label in SCHEDULE_LABELS.items():
        values = report["schedule"][field]
        lines.append(f"| {label} | {values['before']} | {values['after']} |")
    lines.extend(["", "## Required checks", ""])
    checks = report["checks"]
    if not any(checks.values()):
        lines.append("No check rule changes.")
    for kind in ("removed", "added", "changed"):
        for check in checks[kind]:
            lines.append(f"- **{kind.capitalize()}** {markdown_text(check['name'])}")
    for title, field in (("Resolved blockers", "resolved_blockers"), ("Current blockers", "current_blockers")):
        lines.extend(["", f"## {title}", ""])
        lines.extend([f"- {markdown_text(item['reason'])}" for item in report[field]] or ["None."])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", type=Path, required=True)
    parser.add_argument("--revised", type=Path, required=True)
    parser.add_argument("--format", choices=("json", "markdown"), default="markdown")
    args = parser.parse_args(argv)
    try:
        result = compare(read_bundle(args.original), read_bundle(args.revised))
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
        print(f"Invalid plan diff input: {exc}", file=sys.stderr)
        return 2
    print(markdown(result) if args.format == "markdown" else json.dumps(result, indent=2))
    return int(result["status"] == "review_required")


if __name__ == "__main__":
    sys.exit(main())
