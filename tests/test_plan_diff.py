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
