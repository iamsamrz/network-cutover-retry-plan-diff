import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from plan_diff import compare, main, read_bundle, read_json

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


class PlanDiffTests(unittest.TestCase):
    def test_two_site_schedule_fix_and_removed_check_in_both_formats(self):
        for case, code, status, title in [
            ("corrected", 0, "clear", "CLEAR"),
            ("missing-optics", 1, "review_required", "REVIEW REQUIRED"),
        ]:
            with self.subTest(case=case):
                args = ["--original", str(EXAMPLES / "original"), "--revised", str(EXAMPLES / case)]
                result = subprocess.run([sys.executable, str(ROOT / "plan_diff.py"), *args],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, code, result.stderr)
                for fmt in ("json", "markdown"):
                    with contextlib.redirect_stdout(io.StringIO()) as output:
                        self.assertEqual(main([*args, "--format", fmt]), code)
                    if fmt == "markdown":
                        self.assertEqual(result.stdout, output.getvalue())
                        self.assertIn(f"**{title}**", result.stdout)
                        self.assertIn("600 seconds past the rollback cutoff", result.stdout)
                        if code:
                            self.assertIn("**Removed** Site B replacement optics", result.stdout)
                    else:
                        report = json.loads(output.getvalue())
                        self.assertEqual(report["status"], status)
                        self.assertEqual(report["readiness"], {"before": "blocked", "after": "ready_for_retry"})
                        self.assertEqual(report["schedule"]["rollback_slack_seconds"], {"before": -600, "after": 0})
                        self.assertEqual(report["schedule"]["planned_finish"]["after"], "2026-12-20T04:45:00+00:00")
                        blocker, = report["resolved_blockers"]
                        self.assertEqual(blocker["code"], "short_window")
                        self.assertEqual(report["current_blockers"], [])
                        removed = [rule["name"] for rule in report["checks"]["removed"]]
                        self.assertEqual(removed, ["Site B replacement optics"] if code else [])

    def test_changed_rule_requires_review_and_added_rule_is_listed(self):
        before = read_bundle(EXAMPLES / "corrected")
        after = read_bundle(EXAMPLES / "corrected")
        after["rules"]["Site B replacement optics"]["max_age_seconds"] += 1
        after["rules"]["Site C optics"] = {"metric": "site-c.optics", "expected": True, "max_age_seconds": 60}
        report = compare(before, after)
        self.assertEqual(report["status"], "review_required")
        self.assertEqual(report["checks"]["changed"][0]["name"], "Site B replacement optics")
        self.assertEqual(report["checks"]["added"][0]["name"], "Site C optics")

    def test_unchanged_blocker_still_needs_review(self):
        bundle = read_bundle(EXAMPLES / "original")
        report = compare(bundle, bundle)
        self.assertEqual(report["status"], "review_required")
        self.assertEqual(report["resolved_blockers"], [])
        self.assertEqual(report["current_blockers"][0]["code"], "short_window")

    def test_mixed_bundles_and_invalid_input(self):
        with tempfile.TemporaryDirectory() as folder:
            bundle = Path(folder) / "bundle"
            shutil.copytree(EXAMPLES / "corrected", bundle)
            for file, fields in [
                ("plan.json", {"rollback_minutes": 0}),
                ("plan.json", {"window_start": None}),
                ("plan.json", {"window_start": "2026-12-20T04:00:00"}),
                ("planner-report.json", {"rollback_slack_seconds": False}),
                ("readiness-report.json", {"retry_start": "2026-12-20T04:01:00Z"}),
                ("readiness-report.json", {"rollback_slack_seconds": 1}),
                ("readiness-report.json", {"status": "blocked"}),
                ("readiness-report.json", {"status": "blocked", "blockers": [
                    {"code": "extra", "reason": "one"}, {"code": "extra", "reason": "two"},
                ]}),
                ("checks.json", {"checks": {}}),
                ("checks.json", {"checks": {"Site A replacement optics": "bad", "Site B replacement optics": "pass"}}),
                ("checks.json", {"checks": {"Site A replacement optics": "pass", "Site B replacement optics": "pending"}}),
            ]:
                with self.subTest(fields=fields):
                    path = bundle / file
                    original = read_json(path)
                    path.write_text(json.dumps({**original, **fields}))
                    with self.assertRaises(ValueError):
                        read_bundle(bundle)
                    path.write_text(json.dumps(original))

    def test_duplicate_json_produces_no_diff(self):
        with tempfile.TemporaryDirectory() as folder:
            bundle = Path(folder) / "bundle"
            bundle.mkdir()
            (bundle / "plan.json").write_text('{"x":1,"x":2}')
            with contextlib.redirect_stderr(io.StringIO()) as error, contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(["--original", str(bundle), "--revised", str(bundle)]), 2)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("duplicate JSON key", error.getvalue())
