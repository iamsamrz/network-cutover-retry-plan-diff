# Network Cutover Retry Plan Diff

[![Tests](https://github.com/iamsamrz/network-cutover-retry-plan-diff/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/iamsamrz/network-cutover-retry-plan-diff/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/iamsamrz/network-cutover-retry-plan-diff)](https://github.com/iamsamrz/network-cutover-retry-plan-diff/releases/latest)
[![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue)](#quick-start)
[![Coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fiamsamrz%2Fnetwork-cutover-retry-plan-diff%2Fcoverage-badge%2Fcoverage-badge.json)](https://github.com/iamsamrz/network-cutover-retry-plan-diff/actions/workflows/tests.yml)

Review a revised retry window, see what happened to the readiness blockers, and spot changes to required checks. The offline CLI exports Markdown for review and JSON for automation.

## Quick start

Use Python 3.9 or later from the repository root. The CLI uses the standard library.

```sh
python3 plan_diff.py --original examples/original --revised examples/corrected > schedule-review.md
python3 plan_diff.py --original examples/corrected --revised examples/missing-optics \
  --format json > check-review.json
```

In the fictional two-site demo, extending the window by ten minutes moves the rollback cutoff from 11:35 p.m. to 11:45 p.m. local time (UTC−05:00). The planned finish stays at 11:45 p.m. The schedule blocker clears with zero slack, and the diff exits 0.

The next revision drops the Site B replacement optics check. Upstream readiness still reports `ready_for_retry`. The diff lists the removed check, returns **REVIEW REQUIRED**, and exits 1.

## Inputs and exit codes

Each input directory contains:

- `plan.json` and `planner-report.json` from [Change Window Planner](https://github.com/iamsamrz/network-change-window-planner).
- `readiness-report.json` from [Retry Readiness Checker](https://github.com/iamsamrz/network-cutover-retry-readiness-checker).
- `check-rules.json` and `checks.json` for [Check Evaluator](https://github.com/iamsamrz/network-cutover-check-evaluator).

Compare bundles for the same cutover. The diff validates agreement between the supplied schedule, readiness, and check reports. CI regenerates the reports from pinned v1.0.0 tools. Schedule timestamps in the outputs use UTC.

Exit 0 means the revision has no current blockers and no removed or changed check rules. Exit 1 means review is required. Invalid or inconsistent input exits 2 with an error on stderr. Added checks are listed, and failed or pending checks appear through their readiness blockers.

See the [changelog](CHANGELOG.md) and [contribution guide](CONTRIBUTING.md).
