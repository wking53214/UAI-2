"""UAI-2 must import the CNS provider contract at the pinned revision.

Compares the bytes of the CNS files UAI-2 depends on with the same files at
CNS commit 921fbf170dbf4a1014be1a4cda2d92561a7b1b02 (see requirements.txt).
The check is by content, not by path, so a stale local copy fails wherever it
sits. anthropic.py is located and hashed without being imported, so the
Anthropic SDK is not needed to run this test.
"""

import hashlib
import importlib.util
import unittest
from pathlib import Path

PINNED_COMMIT = "921fbf170dbf4a1014be1a4cda2d92561a7b1b02"

# (package, file) -> SHA-256 of that file at PINNED_COMMIT
PINNED_FILES = {
    ("cns_composition.providers", "protocol.py"):
        "ba94ac9945b309dee03b22c0dac641678ad73c83406ae43b65a45cde947c1c3e",
    ("cns_composition.providers", "__init__.py"):
        "6d94e0f50d7b8da37ab7012e12910268897c5e8170bf090c6e1ba6756a94b812",
    ("cns_composition.providers", "anthropic.py"):
        "711967913b4976907813070670dcb558649ec59181b10e8b23fd007dedc24c9a",
    ("cns", "gate.py"):
        "d8c2d9c63b2d9bffa511150e3bf730ac620f6e4ed753c5bc36f390e477b6a111",
}


def _package_dir(package):
    spec = importlib.util.find_spec(package)
    if spec is None or spec.origin is None:
        raise AssertionError(f"{package} is not importable")
    return Path(spec.origin).parent


class CnsContractPinTests(unittest.TestCase):
    def test_imported_cns_files_match_the_pinned_revision(self):
        for (package, filename), expected in PINNED_FILES.items():
            path = _package_dir(package) / filename
            with self.subTest(file=f"{package}/{filename}"):
                self.assertTrue(path.is_file(), f"missing: {path}")
                self.assertEqual(
                    hashlib.sha256(path.read_bytes()).hexdigest(), expected,
                    f"{path} is not the file at CNS {PINNED_COMMIT[:7]}")


if __name__ == "__main__":
    unittest.main()
