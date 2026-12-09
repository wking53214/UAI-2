"""The UAI-1 implementer kit (contracts/uai1/build_kit.py): what it contains, what it must not, and that it works on its own.

This holds the PACKAGE. It does not show that anyone outside the project can implement UAI-1 from it; nobody has tried yet.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "contracts" / "uai1"))

import build_kit  # type: ignore[import-not-found]  # noqa: E402

SUITE = json.loads((ROOT / "contracts" / "uai1" / "conformance-suite.json").read_text(encoding="utf-8"))


def _extract(tmp_path: Path) -> Path:
    z = tmp_path / "kit.zip"
    z.write_bytes(build_kit.build())
    out = tmp_path / "kit"
    with zipfile.ZipFile(z) as zf:
        zf.extractall(out)
    return out / "uai1-kit"


def test_the_kit_is_built_the_same_way_every_time():
    assert build_kit.build() == build_kit.build()


def test_the_kit_holds_the_documents_and_no_implementation_source(tmp_path):
    kit = _extract(tmp_path)
    names = {str(p.relative_to(kit)) for p in kit.rglob("*") if p.is_file()}
    assert set(build_kit.FILES) | set(build_kit.TOP_LEVEL) | {"KIT_README.md", "MANIFEST.sha256"} == names
    py = {n for n in names if n.endswith((".py", ".mjs", ".js", ".go", ".rs"))}
    assert py == {"contracts/uai1/run_conformance.py", "reproduce.py"}, f"the kit must hold no implementation, found {sorted(py)}"
    for n in names:
        assert not n.startswith(("cns_interop", "interop")), n
    # The runner is standard library only: nothing in it imports the project's own packages.
    runner = (kit / "contracts/uai1/run_conformance.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import)\s+(cns|cns_interop|uai|interop)\b", runner, re.M)


def test_every_manifest_hash_matches_its_file(tmp_path):
    kit = _extract(tmp_path)
    lines = (kit / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines()
    listed = {}
    for line in lines:
        digest, name = line.split("  ", 1)
        listed[name] = digest
    assert set(listed) == {str(p.relative_to(kit)) for p in kit.rglob("*") if p.is_file() and p.name != "MANIFEST.sha256"}
    for name, digest in listed.items():
        assert hashlib.sha256((kit / name).read_bytes()).hexdigest() == digest, name


def test_the_kits_own_runner_checks_the_reference_adapter_with_nothing_else_from_the_repository(tmp_path):
    """Run the runner from inside the extracted kit, on the kit's own copy of the suite, against the Python reference adapter."""
    kit = _extract(tmp_path)
    adapter = ROOT / "interop" / "conformance" / "reference_adapter.py"
    res = subprocess.run([sys.executable, "-I", str(kit / "contracts/uai1/run_conformance.py"), "--cmd", f"{sys.executable} {adapter}",
                          "--suite", str(kit / "contracts/uai1/conformance-suite.json"), "--json"],
                         capture_output=True, text=True, cwd=kit, timeout=300)
    assert res.returncode == 0, res.stdout[-800:] + res.stderr[-800:]
    assert str(len(SUITE["cases"])) in res.stdout


def test_files_the_guide_names_are_in_the_kit_or_named_as_left_out():
    guide = (ROOT / "docs/interop/implementers/README.md").read_text(encoding="utf-8")
    table = guide.split("## What you get", 1)[1].split("## Minimal implementation", 1)[0]
    named = set(re.findall(r"`((?:docs|contracts|interop)/[^`]+)`", table))
    assert named, "the guide's file table could not be read"
    for n in sorted(named):
        in_kit = n in build_kit.FILES
        excluded = any(n.startswith(e) or n == e for e in build_kit.EXCLUDED)
        assert in_kit or excluded or n == "contracts/uai1/build_kit.py", f"{n} is named by the guide but is neither in the kit nor listed as left out"


def test_no_prose_states_a_case_count_other_than_the_suites():
    # README.md describes both suites: UAI-1's and the provider interface's (contracts/uai2). A number it states must be
    # the size of one of them; the implementers' guide is about UAI-1 only.
    n = len(SUITE["cases"])
    n2 = len(json.loads((ROOT / "contracts/uai2/conformance-suite.json").read_text(encoding="utf-8"))["cases"])
    for rel, allowed in (("README.md", {n, n2}), ("docs/interop/implementers/README.md", {n})):
        text = (ROOT / rel).read_text(encoding="utf-8")
        counts = {int(x) for x in re.findall(r"\b(\d+)[- ]cases?\b", text)}
        assert counts <= allowed, f"{rel} states case counts {sorted(counts)}, the suites have {sorted(allowed)}"


def test_every_section_the_suite_points_to_exists_in_the_specification():
    spec = (ROOT / "docs/interop/UAI-1.md").read_text(encoding="utf-8")
    headings = set(re.findall(r"^## (\d+)[a-z]?\.", spec, re.M))
    for case in SUITE["cases"]:
        for sec in re.findall(r"UAI-1\.md section (\d+)", case.get("spec", "")):
            assert sec in headings, f"{case['name']} points to section {sec}, which UAI-1.md does not have"


# ------------------------------------------------------------------------------- the UAI-2 kit and reproduce.py (step 3.1)
def _extract_kit(tmp_path: Path, kit: str) -> Path:
    out = tmp_path / kit
    with zipfile.ZipFile(io.BytesIO(build_kit.build(kit))) as zf:
        zf.extractall(out)
    return out / f"{kit}-kit"


def _reproduce(kit_dir: Path, adapter: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(kit_dir / "reproduce.py"), "--cmd", f"{sys.executable} {adapter}"],
                          capture_output=True, text=True, cwd=kit_dir, timeout=600)


def test_the_uai2_kit_is_built_the_same_way_every_time_and_holds_no_implementation_source(tmp_path):
    assert build_kit.build("uai2") == build_kit.build("uai2")
    kit = _extract_kit(tmp_path, "uai2")
    names = {str(p.relative_to(kit)) for p in kit.rglob("*") if p.is_file()}
    assert set(build_kit.UAI2_FILES) | set(build_kit.TOP_LEVEL) | {"KIT_README.md", "MANIFEST.sha256"} == names
    code = {n for n in names if n.endswith((".py", ".mjs", ".js", ".go", ".rs"))}
    assert code == {"contracts/uai2/run_conformance.py", "reproduce.py"}, sorted(code)
    for n in ("contracts/uai2/run_conformance.py", "reproduce.py"):
        text = (kit / n).read_text(encoding="utf-8")
        assert not re.search(r"^\s*(from|import)\s+(cns|cns_interop|uai|interop)\b", text, re.M), n


@pytest.mark.parametrize("kit,adapter,cases", [
    ("uai1", "interop/conformance/reference_adapter.py", len(SUITE["cases"])),
    ("uai2", "interop/conformance/uai2_reference_adapter.py",
     len(json.loads((ROOT / "contracts/uai2/conformance-suite.json").read_text(encoding="utf-8"))["cases"])),
])
def test_reproduce_checks_the_kit_and_runs_its_suite_from_the_kit_alone(tmp_path, kit, adapter, cases):
    kit_dir = _extract_kit(tmp_path, kit)
    res = _reproduce(kit_dir, ROOT / adapter)
    assert res.returncode == 0, res.stdout[-1500:] + res.stderr[-800:]
    report = json.loads(res.stdout)
    assert report["ok"] is True and report["kit_problems"] == []
    assert report["manifest_sha256"] == hashlib.sha256((kit_dir / "MANIFEST.sha256").read_bytes()).hexdigest()
    (suite,) = report["suites"].values()
    assert suite["exit_status"] == 0 and suite["summary"]["cases"] == cases


def test_reproduce_refuses_a_kit_whose_files_do_not_match_the_manifest_and_runs_nothing(tmp_path):
    kit_dir = _extract_kit(tmp_path, "uai2")
    suite = kit_dir / "contracts/uai2/conformance-suite.json"
    suite.write_text(suite.read_text(encoding="utf-8").replace('"max_tokens"', '"complete"', 1), encoding="utf-8")
    res = _reproduce(kit_dir, ROOT / "interop/conformance/uai2_reference_adapter.py")
    report = json.loads(res.stdout)
    assert res.returncode == 1 and report["ok"] is False and report["suites"] == {}
    assert report["kit_problems"] == ["contracts/uai2/conformance-suite.json does not match MANIFEST.sha256"]


def test_known_ambiguities_points_only_to_annex_b_items_that_are_decided_without_a_change():
    text = (ROOT / "docs/interop/implementers/KNOWN_AMBIGUITIES.md").read_text(encoding="utf-8")
    spec = (ROOT / "docs/interop/UAI-2.md").read_text(encoding="utf-8")
    annex = spec[spec.index("## Annex B"):spec.index("### Open items for later revisions")]
    for n in sorted(set(re.findall(r"Annex B item (\d)", text))):
        item = re.search(rf"\n{n}\. \*\*(.*?)(?=\n\d\. \*\*|\Z)", annex, re.S)
        assert item and "Decided 20" in item.group(1), f"Annex B item {n} is cited as open but is not decided without a change"
