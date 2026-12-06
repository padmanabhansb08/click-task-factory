"""Tiny pytest plugin: record one outcome per test node id as JSON.

Loaded with ``-p outcomes_plugin`` (the directory holding this file must be on
PYTHONPATH). The output path is read from the OUTCOMES_JSON env var.

Outcomes: passed, failed, error, skipped, xfail, xpass, collection_error.
Shared by the factory's validator and by every task's tests/grade.py, so the
pipeline and the Harbor verifier classify tests in exactly the same way.
"""

from __future__ import annotations

import json
import os

_results: dict[str, str] = {}


def pytest_runtest_logreport(report):  # type: ignore[no-untyped-def]
    nodeid = report.nodeid
    previous = _results.get(nodeid)

    if report.when == "call":
        if hasattr(report, "wasxfail"):
            outcome = "xfail" if report.skipped else "xpass"
        else:
            outcome = report.outcome
    elif report.failed:
        outcome = "error"
    elif report.skipped:
        outcome = "skipped"
    else:
        _results.setdefault(nodeid, "pending")
        return

    if previous in ("failed", "error"):
        return

    _results[nodeid] = outcome


def pytest_collectreport(report):  # type: ignore[no-untyped-def]
    if report.failed:
        _results[report.nodeid or "<collection>"] = "collection_error"


def pytest_sessionfinish(session, exitstatus):  # type: ignore[no-untyped-def]
    path = os.environ.get("OUTCOMES_JSON")

    if path:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(_results, f, indent=1, sort_keys=True)
