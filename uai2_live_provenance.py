"""Live UAI-2 provenance runner.

Each execution writes one new, timestamped record under evidence/. Existing
files are never overwritten. Credentials are read from the environment or the
local credential file and are never printed or stored in records.

Every call goes through uai2_execute.execute(), the one execution entrypoint,
so the record names the CNS revision that actually ran (from the installed
cns package) and is validated, once, before execute() returns it. Valid
records, including valid provider-failure records, are written to evidence/.

A record that is not accepted raises ProvenanceIntegrityError, and the
candidate is quarantined in rejected/ in an artifact marked UNTRUSTED. It is
never written to evidence/ and is not valid execution evidence. Three
classifications are kept apart:
  RECORD_REJECTED  validation completed and returned errors
  VALIDATOR_ERROR  the validator raised; validation did not complete, which
                   does not establish that the record is malformed
  NO_RECORD        the execution produced no record to validate

File timestamps are taken after execute() completes, as in the original runner.

Modes per provider:
  positive  real credentials, benign fixed prompt
  negative  deliberately invalid credential, to capture a live failure path
Usage: PYTHONPATH=. .venv/bin/python -B uai2_live_provenance.py [provider ...]
"""

import os
import sys
from datetime import datetime, timezone

from cns_composition.providers.protocol import ModelRequest
from uai2_contract import ExecutionRequest
from uai2_execute import (NO_RECORD, RECORD_REJECTED, VALIDATOR_ERROR,
                          ProvenanceIntegrityError, execute)
from uai2_provenance import write_record

PROMPT = "UAI-2 provenance probe. Reply with the single word OK."
HERE = os.path.dirname(os.path.abspath(__file__))
EVIDENCE_DIR = os.path.join(HERE, "evidence")
REJECTED_DIR = os.path.join(HERE, "rejected")
CLOUDFLARE_ENV = os.path.expanduser("~/.config/stack-uai2/cloudflare.env")
INVALID_KEY = "invalid-probe-key-not-a-credential"

PROVIDERS = {
    "gemini": {
        "model": lambda env: "gemini-3.1-flash-lite",  # model in the earlier passing live record; env GEMINI_MODEL returned 404
        "required": ["GEMINI_API_KEY"],
        "invalid": {"GEMINI_API_KEY": INVALID_KEY},
    },
    "groq": {
        "model": lambda env: "openai/gpt-oss-120b",
        "required": ["GROQ_API_KEY"],
        "invalid": {"GROQ_API_KEY": INVALID_KEY},
    },
    "cloudflare": {
        "model": lambda env: "@cf/meta/llama-3.1-8b-instruct",
        "required": ["CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"],
        "invalid": {"CLOUDFLARE_API_TOKEN": INVALID_KEY},
    },
}


def load_env_file(path):
    values = {}
    if not os.path.exists(path):
        return values
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def credentials():
    env = dict(load_env_file(CLOUDFLARE_ENV))
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY"):
        if name in os.environ:
            env[name] = os.environ[name]
    return env


NOTICES = {
    RECORD_REJECTED: (
        "RECORD_REJECTED / UNTRUSTED. Validation completed and found errors in the "
        "candidate_record. It is kept only to diagnose the failure. It is not valid execution "
        "evidence and must not be counted, relied on, or moved into evidence/."
    ),
    VALIDATOR_ERROR: (
        "VALIDATOR_ERROR / UNTRUSTED / UNVERIFIED. The validator raised an exception, so "
        "validation did not complete. This does not establish that the candidate_record is "
        "malformed, and it does not establish that it is valid. It is not valid execution "
        "evidence and must not be counted, relied on, or moved into evidence/."
    ),
    NO_RECORD: (
        "NO_RECORD / UNTRUSTED. The execution produced no provenance record, so nothing was "
        "validated. There is no candidate_record. This is not valid execution evidence."
    ),
}


def _completion_stamp():
    """File-name timestamp. Call it after execute() has finished."""
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _is_inside(path, parent):
    path, parent = os.path.realpath(path), os.path.realpath(parent)
    return path == parent or path.startswith(parent + os.sep)


def quarantine(name, mode, stamp, exc):
    """Write a not-accepted candidate to rejected/ and return its path.

    The artifact is not a provenance record: it has no record schema at its top
    level, and it is marked UNTRUSTED with its classification. It is never
    written under evidence/.
    """
    if _is_inside(REJECTED_DIR, EVIDENCE_DIR):
        raise RuntimeError("rejected/ must not be, or sit inside, evidence/")
    os.makedirs(REJECTED_DIR, exist_ok=True)
    artifact = {
        "status": exc.classification,
        "trust": "UNTRUSTED",
        "notice": NOTICES[exc.classification],
        "rejected_at_utc": datetime.now(timezone.utc).isoformat(),
        "provider": name,
        "mode": mode,
        "failure": str(exc),
        "validation_errors": list(exc.errors),
        "validator_exception": exc.validator_exception,
        "candidate_record": exc.record,
    }
    path = os.path.join(REJECTED_DIR, f"uai2-{exc.classification}-{name}-{mode}-{stamp}.json")
    write_record(path, artifact)
    return path


def run_once(name, mode, env):
    spec = PROVIDERS[name]
    model = spec["model"](env)
    config = dict(env) if mode == "positive" else {**env, **spec["invalid"]}
    request = ExecutionRequest(
        ModelRequest(
            model=model,
            system_instruction="",
            user_messages=(PROMPT,),
            max_output_tokens=512,
            generation_settings={},
        ),
        name,
    )
    try:
        result = execute(request, environ=config)
    except ProvenanceIntegrityError as exc:
        rejected = quarantine(name, mode, _completion_stamp(), exc)
        print(f"{exc.classification} {name} {mode}: quarantined as {os.path.basename(rejected)} "
              f"(UNTRUSTED, not evidence)")
        for message in exc.errors:
            print("  - " + message)
        if exc.validator_exception:
            print(f"  - validator raised {exc.validator_exception['type']}: "
                  f"{exc.validator_exception['message']}")
        return False

    # execute() has already validated this record; it is not validated again here.
    record = dict(result.record)
    path = os.path.join(EVIDENCE_DIR, f"uai2-prov-{name}-{mode}-{_completion_stamp()}.json")
    write_record(path, record)
    print("PASS", os.path.basename(path), "outcome=" + record["outcome"])
    return True


def main(argv):
    env = credentials()
    selected = argv[1:] or list(PROVIDERS)
    all_ok = True
    for name in selected:
        spec = PROVIDERS[name]
        missing = [key for key in spec["required"] if not env.get(key)]
        if missing:
            print(f"SKIPPED {name}: credential not available: {', '.join(missing)}")
            continue
        for mode in ("positive", "negative"):
            all_ok = run_once(name, mode, env) and all_ok
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
