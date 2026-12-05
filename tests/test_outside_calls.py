"""The documents that ask outsiders for work (Steps 3.2 and 3.3) point only at things that exist.

An outsider follows these pages without the repository's help, so a file, folder, section or command they name that is
not there sends them nowhere. Each test reads the page as a stranger would and checks every pointer against the tree.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CALL = ROOT / "docs" / "interop" / "CALL_FOR_IMPLEMENTERS.md"
PAGES = [CALL]
# Any backticked file or folder name. Folders a page tells the reader NOT to read count too: the warning means nothing
# if the folder is not there.
PATH = re.compile(r"`([\w.-]+(?:/[\w.-]*)+|[\w.-]+\.(?:md|py|mjs|go|json|txt|zip|sha\d+))`")
# Names that exist only inside a built kit, or that the reader makes: each must be one the kit builder writes or
# that the page itself tells the reader to create.
KIT_ONLY = {"uai2-kit/", "uai2-kit.zip", "uai1-kit.zip", "reproduce.py", "MANIFEST.sha256", "report.json"}


def _headings(rel: str) -> set:
    return {h.strip() for h in re.findall(r"^#+ (.+)$", (ROOT / rel).read_text(encoding="utf-8"), re.M)}


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_every_file_and_folder_the_page_names_exists(page):
    named = set(PATH.findall(page.read_text(encoding="utf-8")))
    assert named, f"{page.name} names no files"
    builder = (ROOT / "contracts" / "uai1" / "build_kit.py").read_text(encoding="utf-8")
    for n in named & KIT_ONLY:
        assert n in builder or n == "report.json", f"{page.name} names {n} as a kit file; the kit builder writes none"
    missing = sorted(n for n in named - KIT_ONLY if not (ROOT / n.rstrip("/")).exists())
    assert not missing, f"{page.name} names {missing}, which are not in the repository"


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_every_section_the_page_quotes_by_name_exists_in_the_file_it_names(page):
    text = page.read_text(encoding="utf-8")
    quoted = re.findall(r"`([\w/.-]+\.md)`,?\s+section\s+\"([^\"]+)\"|[Ss]ection\s+\"([^\"]+)\"\s+in\s+`([\w/.-]+\.md)`", text)
    pairs = [(a or d, " ".join((b or c).split())) for a, b, c, d in quoted]
    assert len(pairs) == len(re.findall(r"[Ss]ection\s+\"", text)), f"{page.name} quotes a section this test cannot place"
    for rel, name in pairs:
        assert name in _headings(rel), f"{page.name} sends the reader to section \"{name}\" of {rel}, which has none"


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_every_uai2_section_and_annex_item_the_page_cites_exists(page):
    text = page.read_text(encoding="utf-8")
    spec = (ROOT / "docs" / "interop" / "UAI-2.md").read_text(encoding="utf-8")
    numbered = set(re.findall(r"^#+ (\d+(?:\.\d+)?)\.? ", spec, re.M))
    for s in re.findall(r"\bsection (\d+(?:\.\d+)?)\b", text):
        assert s in numbered, f"{page.name} cites UAI-2 section {s}, which does not exist"
    annex_b = spec[spec.index("## Annex B"):spec.index("### Open items for later revisions")]
    items = len(re.findall(r"\n\d+\. \*\*", annex_b))
    for lo, hi in re.findall(r"Annex B items? (\d+)(?: to (\d+))?", text):
        assert 1 <= int(lo) <= int(hi or lo) <= items, f"{page.name} cites Annex B {lo}-{hi}; there are {items} items"
    for a in re.findall(r"Annex ([A-Z])\b", text):
        assert f"## Annex {a} " in spec, f"{page.name} cites Annex {a}, which does not exist"


def test_the_call_gives_the_kit_command_the_builder_accepts_and_the_crosswalk_state_it_quotes():
    text = CALL.read_text(encoding="utf-8")
    builder = (ROOT / "contracts" / "uai1" / "build_kit.py").read_text(encoding="utf-8")
    assert "python contracts/uai1/build_kit.py --kit uai2 --out uai2-kit.zip" in text
    assert "--kit uai2 --out uai2-kit.zip" in builder and 'PREFIX = "uai2-kit/"' in builder
    assert 'python reproduce.py --cmd "<your adapter command>" --out report.json' in text
    row = next(line for line in (ROOT / "CLAIM_EVIDENCE_CROSSWALK.md").read_text(encoding="utf-8").splitlines()
               if line.startswith("| The provider interface can be implemented independently "))
    assert "NOT ESTABLISHED" in row and "**NOT ESTABLISHED**" in text, "the call and the crosswalk disagree on the claim's state"
