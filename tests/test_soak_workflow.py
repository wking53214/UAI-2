"""Step 4.8: the long-soak workflow (`.github/workflows/soak.yml`) runs only by hand, pins what it runs, and never pastes an
input into a shell command. Read as text: the repository adds no YAML parser for this."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOW = (ROOT / ".github" / "workflows" / "soak.yml").read_text(encoding="utf-8")


def _top(key: str) -> str:
    """The block under a top-level key, up to the next top-level key."""
    m = re.search(rf"^{key}:\n((?:(?: .*)?\n)*)", FLOW, re.M)  # indented or blank lines only
    assert m, key
    return m.group(1)


def test_it_runs_only_when_started_by_hand():
    triggers = set(re.findall(r"^  (\w+):", _top("on"), re.M))
    assert triggers == {"workflow_dispatch"}, triggers


def test_every_action_is_pinned_to_a_full_commit():
    uses = re.findall(r"uses:\s*(\S+)", FLOW)
    assert uses
    for u in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u), f"{u} is not pinned to a commit"


def test_no_input_or_event_text_is_pasted_into_a_shell_command():
    runs = re.findall(r"^( +)run: \|\n((?:\1  .*\n)+)|^ +run: (.+)$", FLOW, re.M)
    assert runs
    for _, block, line in runs:
        assert "${{" not in (block or line), f"an expression is pasted into a command:\n{block or line}"


def test_each_job_has_a_time_limit_below_githubs_and_keeps_its_report_when_it_fails():
    jobs = re.split(r"^  (?=\w+:\n)", _top("jobs"), flags=re.M)[1:]
    assert {j.split(":")[0] for j in jobs} == {"unbroken", "network"}
    for job in jobs:
        limit = re.search(r"timeout-minutes: (\d+)", job)
        assert limit and int(limit.group(1)) < 360
        assert re.search(r"- if: always\(\)\n\s+uses: actions/upload-artifact@", job)
    assert "--net-delay-ms" in FLOW and "--net-loss-pct" in FLOW and "--mid-commit" in FLOW
