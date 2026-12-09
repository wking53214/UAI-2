"""Prose that states a number the code decides is held to the code. Today: how many provider routes `uai.connect` offers."""

from __future__ import annotations

import re
from pathlib import Path

import uai

ROOT = Path(__file__).resolve().parents[1]
WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def test_the_route_count_the_docs_state_for_connect_is_the_number_of_distinct_routes():
    distinct = len({id(spec) for spec in uai.PROVIDERS.values()})   # `copilot` is a second name for the Azure OpenAI route
    assert distinct == 7
    stated = []
    for rel in ("README.md", "CHANGELOG.md"):
        for line in (ROOT / rel).read_text(encoding="utf-8").splitlines():
            if "uai.connect" in line:
                for w in re.findall(r"\b(\w+) provider routes\b", line):
                    stated.append((rel, w))
    assert stated, "no doc states how many routes uai.connect offers"
    for rel, w in stated:
        assert WORDS.get(w, w) == distinct or str(w) == str(distinct), f"{rel} says {w} provider routes, uai.connect has {distinct}"


def test_every_uai2_annex_b_item_records_a_decision():
    """Each Annex B item is either settled by a change or decided without one, with its date (step 2.7, 2026-12-04)."""
    text = (ROOT / "docs" / "interop" / "UAI-2.md").read_text(encoding="utf-8")
    annex = text[text.index("## Annex B"):text.index("### Open items for later revisions")]
    items = re.split(r"\n(?=\d+\. \*\*)", annex)[1:]
    assert len(items) == 17
    for item in items:
        assert re.search(r"\*\*(Settled|Decided) 20\d\d-\d\d-\d\d", item), item[:80]


def test_the_implementers_guide_states_the_uai1_suite_scope_and_names_only_tests_that_exist():
    """Step 2.8: the guide an outsider reads says the suite covers receiving only, and points at real in-repo tests."""
    text = (ROOT / "docs" / "interop" / "implementers" / "README.md").read_text(encoding="utf-8")
    assert "The suite covers one operation: **receiving**." in text
    named = set(re.findall(r"`((?:cns_interop/)?tests/test_\w+\.py)`", text))
    assert len(named) >= 10
    assert [n for n in sorted(named) if not (ROOT / n).is_file()] == []


def test_the_deferred_refusal_category_has_a_revisit_trigger_and_says_what_it_would_not_catch():
    """Step 3.5: Annex B item 2 is deferred with a dated trigger, not open-ended, and names the refusals a category misses."""
    text = (ROOT / "docs" / "interop" / "UAI-2.md").read_text(encoding="utf-8")
    annex = text[text.index("## Annex B"):text.index("### Open items for later revisions")]
    item = " ".join(re.split(r"\n(?=\d+\. \*\*)", annex)[2].split())
    assert item.startswith("2. **Refusals"), item[:60]
    decided = re.search(r"\*\*Decided (20\d\d-\d\d-\d\d): deferred", item)
    trigger = re.search(r"\*\*Revisit trigger, set (20\d\d-\d\d-\d\d):\*\* .*?first outside implementation report .*?"
                        r"or on (20\d\d-\d\d-\d\d), whichever comes first", item)
    assert decided and trigger, "Annex B item 2 must be deferred with a dated revisit trigger"
    assert decided.group(1) <= trigger.group(1) < trigger.group(2), "the revisit date must come after the decision"
    assert "declines in plain text" in item and "`complete`" in item
