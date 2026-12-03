"""Static check: provider adapters are reached only through execute().

Parses every top-level module of the repository (tests excluded) and asserts
the exact set of files that import adapters, import the factory, and call
generate_traced. Adding any new invocation path fails this test.

The live runner (uai2_live_provenance.py) calls execute() like any other
caller, so it has no exception here.
"""

import ast
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ADAPTER_MODULES = {"uai2_gemini", "uai2_groq", "uai2_cloudflare"}
FACTORY_MODULE = "uai2_factory"


def _modules():
    for path in sorted(REPO.glob("*.py")):
        yield path.name, ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _imported(tree):
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def _calls_attribute(tree, attribute):
    return any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
               and node.func.attr == attribute for node in ast.walk(tree))


def _calls_name(tree, name):
    return any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
               and node.func.id == name for node in ast.walk(tree))


class SingleEntrypointTests(unittest.TestCase):
    def setUp(self):
        self.modules = dict(_modules())
        self.assertIn("uai2_execute.py", self.modules)

    def test_only_the_factory_imports_provider_adapters(self):
        importers = {name for name, tree in self.modules.items()
                     if _imported(tree) & ADAPTER_MODULES and name[:-3] not in ADAPTER_MODULES}
        self.assertEqual(importers, {"uai2_factory.py"})

    def test_only_execute_imports_the_factory(self):
        importers = {name for name, tree in self.modules.items()
                     if FACTORY_MODULE in _imported(tree)}
        self.assertEqual(importers, {"uai2_execute.py"})

    def test_only_execute_calls_create_provider(self):
        callers = {name for name, tree in self.modules.items()
                   if name != "uai2_factory.py" and _calls_name(tree, "create_provider")}
        self.assertEqual(callers, {"uai2_execute.py"})

    def test_only_the_bridge_and_execute_call_generate_traced(self):
        callers = {name for name, tree in self.modules.items()
                   if _calls_attribute(tree, "generate_traced")}
        self.assertEqual(callers, {"uai2_bridge.py", "uai2_execute.py"})


if __name__ == "__main__":
    unittest.main()
