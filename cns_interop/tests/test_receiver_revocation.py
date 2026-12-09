"""Both receiver programs honour signed revocations, and refuse when they cannot rule one out.

Before this, `interop/act.py` and `interop/node/act.mjs` trusted every identity named on `--trust`, and a signed revocation of
one of them was not consulted (the README said so). Each receiver now takes `--revocations <file>`: one JSON object, exactly

    {"refreshed_at": <ms>, "statements": [<signed revocation statement>, ...]}

in the same format for both languages, with `--revocation-authority <id>[,<id>]` (who may revoke someone else) and
`--max-revocation-age-ms <ms>` (refuse when the list was refreshed longer ago than that). The file is the receiver's own:
a statement in it that cannot be read in full stops the receiver from starting, so a damaged list never reads as "nothing
revoked". Under UAI_PROFILE=production both flags are required.

Each scenario runs the real Python and Node programs on the same file and job. The outcome must be the same in both, and
equal to the one expected, so the two cannot agree on something wrong. Not shown: delivery of statements to the file (an
operator's channel, docs/KEY_CUSTODY.md), and a revocation store shared through PostgreSQL (neither language has one)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_act_policy import grants_file  # type: ignore[import-not-found]  # noqa: E402
from test_node_receiver_parity import ACT_MJS, NODE  # type: ignore[import-not-found]  # noqa: E402
from test_session import ACT_PY, DEC, REQ, act_job  # type: ignore[import-not-found]  # noqa: E402

from cns_interop.envelope import now_ms  # noqa: E402
from cns_interop.identity import Signer  # noqa: E402
from cns_interop.revocation import revoke, rotate  # noqa: E402

ROOT = ACT_PY.parents[1]
AUTHORITY = Signer(bytes([85] * 32))
STRANGER = Signer(bytes([86] * 32))
SUCCESSOR = Signer(bytes([87] * 32))
HOUR = 3_600_000
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")  # reported by conftest as a failure on skip


def revocations_file(d: Path, statements=(), *, refreshed_at=None, raw=None) -> Path:
    p = d / "revocations.json"
    doc = {"refreshed_at": now_ms() if refreshed_at is None else refreshed_at,
           "statements": [s.to_wire() for s in statements]}
    p.write_text(raw if raw is not None else json.dumps(doc), encoding="utf-8")
    return p


def outcome(impl: str, d: Path, job, extra: list, *, env_extra=None) -> str:
    """One receiver run with revocation options, read as `permitted`, `refused:<code>` or `exit2:<code>` (a start-up
    refusal)."""
    common = ["--acting-for", REQ.agent, "--capability", "income-screen", "--capability-version", "1", "--trust", DEC.agent,
              "--ledger", str(d / "spent.db"), "--grants", str(d / "grants.json"), "--grant-store", str(d / "grants.db"),
              "--action", "release-funds", "--audit", str(d / f"audit-{impl}.jsonl"), *extra]
    cmd = ([sys.executable, str(ACT_PY), "--ledger-backend", "sqlite", *common] if impl == "py"
           else [NODE, str(ACT_MJS), *common])
    done = subprocess.run(cmd, input=json.dumps(job), capture_output=True, text=True, timeout=90,
                          env={"PYTHONPATH": str(ROOT), "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(d),
                               **(env_extra or {})})
    assert done.stdout, f"{impl} printed nothing: {done.stderr}"
    out = json.loads(done.stdout.splitlines()[-1])
    if "refused" in out:
        return ("exit2:" if done.returncode == 2 else "refused:") + out["refused"]["code"]
    return "permitted" if out["permitted"] else "not-permitted"


def _with(statements, *, refreshed_at=None, extra=(), max_age=HOUR):
    def s(d, impl):
        f = revocations_file(d, statements, refreshed_at=refreshed_at)
        opts = ["--revocations", str(f), *(["--max-revocation-age-ms", str(max_age)] if max_age is not None else []), *extra]
        return outcome(impl, d, act_job(), opts)
    return s


def scenario_both(tmp_path, make, expect):
    got = {}
    for impl in ("py", "node"):
        d = tmp_path / impl
        d.mkdir()
        grants_file(d / "grants.json")
        got[impl] = make(d, impl)
    assert got["py"] == got["node"] == expect, got


def test_control_an_empty_fresh_list_still_permits_in_both(tmp_path):
    scenario_both(tmp_path, _with([]), "permitted")


def test_a_decider_that_revoked_its_own_key_is_refused_by_both(tmp_path):
    scenario_both(tmp_path, _with([revoke(DEC, DEC.agent, reason="key compromised")]), "refused:untrusted")


def test_a_listed_authority_revoking_the_decider_is_refused_by_both(tmp_path):
    scenario_both(tmp_path, _with([revoke(AUTHORITY, DEC.agent, reason="stolen")],
                                  extra=["--revocation-authority", AUTHORITY.agent]), "refused:untrusted")


def test_a_revocation_of_someone_else_leaves_the_decider_trusted(tmp_path):
    scenario_both(tmp_path, _with([revoke(STRANGER, STRANGER.agent, reason="not ours")]), "permitted")


def test_a_revocation_not_yet_in_effect_does_not_refuse(tmp_path):
    later = now_ms() + HOUR
    scenario_both(tmp_path, _with([revoke(DEC, DEC.agent, reason="planned", effective_at=later)]), "permitted")


def test_a_compromised_key_cannot_escape_through_a_rotation_both_refuse_it(tmp_path):
    scenario_both(tmp_path, _with([rotate(DEC, SUCCESSOR.agent, reason="moving on")]), "refused:untrusted")


def test_a_stale_list_refuses_as_unavailable_in_both(tmp_path):
    scenario_both(tmp_path, _with([], refreshed_at=now_ms() - 2 * HOUR), "refused:unavailable")


def test_a_stale_list_does_not_burn_the_decision(tmp_path):
    def s(d, impl):
        job = act_job()
        stale = revocations_file(d, refreshed_at=now_ms() - 2 * HOUR)
        first = outcome(impl, d, job, ["--revocations", str(stale), "--max-revocation-age-ms", str(HOUR)])
        fresh = revocations_file(d)
        return first, outcome(impl, d, job, ["--revocations", str(fresh), "--max-revocation-age-ms", str(HOUR)])
    scenario_both(tmp_path, s, ("refused:unavailable", "permitted"))


@pytest.mark.parametrize("why", ["unlisted signer", "forged signature", "not a statement", "extra key", "bad json",
                                 "refreshed in the future", "missing file"])
def test_a_list_the_receiver_cannot_fully_read_stops_it_from_starting_in_both(tmp_path, why):
    def s(d, impl):
        f = d / "revocations.json"
        if why == "unlisted signer":
            revocations_file(d, [revoke(STRANGER, DEC.agent, reason="I say so")])
        elif why == "forged signature":
            w = revoke(DEC, DEC.agent, reason="x").to_wire()
            w["sig"] = "00" * 64
            f.write_text(json.dumps({"refreshed_at": now_ms(), "statements": [w]}))
        elif why == "not a statement":
            f.write_text(json.dumps({"refreshed_at": now_ms(), "statements": [{"hello": 1}]}))
        elif why == "extra key":
            f.write_text(json.dumps({"refreshed_at": now_ms(), "statements": [], "note": "x"}))
        elif why == "bad json":
            f.write_text('{"refreshed_at": 1, "statements": [}')
        elif why == "refreshed in the future":
            revocations_file(d, refreshed_at=now_ms() + HOUR)
        opts = ["--revocations", str(f), "--max-revocation-age-ms", str(HOUR)]
        return outcome(impl, d, act_job(), opts)
    scenario_both(tmp_path, s, "exit2:config")


@pytest.mark.parametrize("opts", [["--max-revocation-age-ms", "1000"], ["--revocation-authority", AUTHORITY.agent],
                                  ["--revocations", "{f}", "--max-revocation-age-ms", "-1"],
                                  ["--revocations", "{f}", "--revocation-authority", "not-an-identity"]])
def test_revocation_options_that_do_not_make_sense_are_refused_at_start_in_both(tmp_path, opts):
    def s(d, impl):
        f = revocations_file(d)
        return outcome(impl, d, act_job(), [o.replace("{f}", str(f)) for o in opts])
    scenario_both(tmp_path, s, "exit2:config")


def test_without_a_maximum_age_a_list_is_used_however_old(tmp_path):
    scenario_both(tmp_path, _with([revoke(DEC, DEC.agent, reason="x")], refreshed_at=1, max_age=None), "refused:untrusted")


def test_without_any_revocation_options_the_default_profile_behaves_as_before(tmp_path):
    scenario_both(tmp_path, lambda d, impl: outcome(impl, d, act_job(), []), "permitted")


@pytest.fixture(scope="module")
def cluster():
    import pg_testclock  # type: ignore[import-not-found]
    from pg_cluster import Cluster  # type: ignore[import-not-found]
    c = Cluster().start()
    c.wait_ready()
    pg_testclock.install(c.dsn)
    yield c
    c.cleanup()


def revocation_args(home: Path, max_age_ms: int = HOUR) -> list:
    """Options for a receiver run with an empty, freshly refreshed list (for tests that need a production receiver to act)."""
    home.mkdir(parents=True, exist_ok=True)
    return ["--revocations", str(revocations_file(home)), "--max-revocation-age-ms", str(max_age_ms),
            "--revocation-authority", AUTHORITY.agent]  # step 1.2: production also needs a separate authority


@pytest.mark.parametrize("missing", ["both", "max age"])
def test_the_production_profile_requires_a_revocation_list_and_a_maximum_age_in_both(cluster, tmp_path, missing):
    """Checked after the ledger and clock start-up checks (so those refusals keep their order) and before any job is read.
    With a list and a maximum age, the same production receiver acts."""
    from test_clock_trust_production import PRODUCTION, publish, run_receiver, shared_policy_args  # type: ignore[import-not-found]
    pre = "rv_" + os.urandom(5).hex()
    publish(cluster, tmp_path, pre)
    f = revocations_file(tmp_path)
    extra = [] if missing == "both" else ["--revocations", str(f)]
    seen = {}
    for impl in ("py", "node"):
        rc, out, _ = run_receiver(impl, tmp_path / impl, [*shared_policy_args(tmp_path, pre), "--max-clock-skew-ms", "5000", *extra],
                                  act_job(), cluster.dsn, env_extra=PRODUCTION)
        seen[impl] = (rc, out.get("refused", {}).get("code"), "revocation" in out.get("refused", {}).get("reason", ""))
    assert seen["py"] == seen["node"] == (2, "config", True), seen
    for impl in ("py", "node"):
        rc, out, err = run_receiver(impl, tmp_path / impl, [*shared_policy_args(tmp_path, pre), "--max-clock-skew-ms", "5000",
                                                           *revocation_args(tmp_path)], act_job(), cluster.dsn, env_extra=PRODUCTION)
        assert rc == 0 and out.get("permitted") is True, (impl, out, err)


@pytest.mark.parametrize("authority,why", [(None, "--revocation-authority"), ("decider", "separate key")])
def test_the_production_profile_requires_a_revocation_authority_that_is_not_a_decider_in_both(cluster, tmp_path, authority, why):
    """Step 1.2 (audit finding 8): a stolen key can sign its own rotation, and only a listed authority can revoke it and
    withdraw the successor it named. So production refuses to start with no authority, or with a decider as its own
    authority. Checked after the ledger and clock start-up checks, before any job is read."""
    from test_clock_trust_production import PRODUCTION, publish, run_receiver, shared_policy_args  # type: ignore[import-not-found]
    pre = "ra_" + os.urandom(5).hex()
    publish(cluster, tmp_path, pre)
    opts = ["--revocations", str(revocations_file(tmp_path)), "--max-revocation-age-ms", str(HOUR)]
    if authority == "decider":
        opts += ["--revocation-authority", f"{AUTHORITY.agent},{DEC.agent}"]
    seen = {}
    for impl in ("py", "node"):
        rc, out, _ = run_receiver(impl, tmp_path / impl, [*shared_policy_args(tmp_path, pre), "--max-clock-skew-ms", "5000", *opts],
                                  act_job(), cluster.dsn, env_extra=PRODUCTION)
        seen[impl] = (rc, out.get("refused", {}).get("code"), why in out.get("refused", {}).get("reason", ""))
    assert seen["py"] == seen["node"] == (2, "config", True), seen
