"""Tests of the import boundary check, with negative fixtures."""

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import boundaries as bd  # noqa: E402


class RealTreeCase(unittest.TestCase):
    def test_the_scripts_directory_respects_the_boundaries(self):
        problems, checked, _ = bd.check_tree(HERE)
        self.assertEqual(problems, [])
        self.assertIn("aat", checked)
        self.assertIn("inspect_project", checked)

    def test_every_script_is_classified(self):
        names = {p.stem for p in HERE.glob("*.py") if not p.name.startswith("test_")}
        self.assertEqual({n for n in names if bd.classify(n) is None}, set())

    def test_orchestration_modules_sit_in_their_layers(self):
        # The runtime contract and the durable store are plain workflow code;
        # only the orchestrator wiring may reach Android discovery and the registry.
        self.assertEqual(bd.classify("runtime"), "workflow")
        self.assertEqual(bd.classify("checkpoint"), "workflow")
        self.assertEqual(bd.classify("orchestrator"), "wiring")
        self.assertTrue(any("workflow module runtime imports wiring module orchestrator" == p
                            for p in bd.check_module("runtime", "import orchestrator\n")))

    def test_capability_binding_stays_out_of_the_workflow_layer(self):
        # The binder reads the catalog in the toolkit layer and is injected by
        # the wiring; the runtime contract and the packet builder never import it.
        for name in ("runtime", "packets", "checkpoint", "recorder", "contracts"):
            with self.subTest(name):
                roots, _ = bd.imports_of((HERE / (name + ".py")).read_text(encoding="utf-8"))
                self.assertNotIn("registry", roots)
        roots, _ = bd.imports_of((HERE / "registry.py").read_text(encoding="utf-8"))
        self.assertLessEqual(roots - bd.STDLIB, {"inventory", "packs"})

    def test_layers_do_not_share_members(self):
        sets = [bd.WORKFLOW, bd.ANDROID, bd.WIRING, bd.TOOLKIT]
        for i, a in enumerate(sets):
            for b in sets[i + 1:]:
                self.assertEqual(a & b, frozenset())

    def test_the_wiring_still_reaches_the_android_discovery_code(self):
        # The real Android path stays connected: the command line loads the inspector by name.
        text = (HERE / "aat.py").read_text(encoding="utf-8")
        self.assertIn('_sibling("inspect_project")', text)


class NegativeFixtureCase(unittest.TestCase):
    def problems(self, name, source):
        return bd.check_module(name, source)

    def test_workflow_importing_android_fails(self):
        found = self.problems("runstore", "import sqlite3\nimport discovery_core\n")
        self.assertEqual(found, ["workflow module runstore imports android module discovery_core"])

    def test_workflow_importing_wiring_or_toolkit_fails(self):
        self.assertTrue(self.problems("scheduler", "from aat import main\n"))
        self.assertTrue(self.problems("scheduler", "import validate_toolkit\n"))

    def test_workflow_importing_a_provider_sdk_fails(self):
        for module in ("anthropic", "openai", "mcp", "requests"):
            with self.subTest(module):
                found = self.problems("worksource", "import %s\n" % module)
                self.assertTrue(any("neither the standard library" in p for p in found))

    def test_dynamic_imports_are_refused_outside_the_wiring(self):
        for source in ("import importlib\nimportlib.import_module('x')\n", "__import__('x')\n"):
            with self.subTest(source):
                self.assertTrue(any("dynamically" in p for p in self.problems("refine", source)))
        self.assertEqual(self.problems("aat", "import importlib\n"), [])

    def test_nested_and_from_imports_are_seen(self):
        source = "def f():\n    from discovery_core import x\n    return x\n"
        self.assertTrue(self.problems("packets", source))

    def test_android_may_use_workflow_but_not_the_wiring(self):
        self.assertEqual(self.problems("verifier", "import runstore\nimport json\n"), [])
        self.assertTrue(self.problems("verifier", "import aat\n"))

    def test_toolkit_scripts_stay_independent(self):
        self.assertTrue(self.problems("validate_toolkit", "import runstore\n"))
        self.assertEqual(self.problems("validate_toolkit", "import json, re\n"), [])

    def test_wiring_may_import_anything_local_but_not_a_third_party_package(self):
        self.assertEqual(self.problems("aat", "import runstore, verifier, validate_toolkit\n"), [])
        self.assertTrue(self.problems("aat", "import yaml\n"))

    def test_unclassified_and_unparsable(self):
        self.assertIn("not classified", self.problems("new_thing", "import json\n")[0])
        self.assertIn("cannot be parsed", self.problems("refine", "def (:\n")[0])

    def test_a_module_may_name_itself(self):
        self.assertEqual(self.problems("refine", "import refine\n"), [])

    def test_a_forbidden_import_in_a_tree_is_reported_and_the_files_are_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "runstore.py").write_text("import discovery_core\n", encoding="utf-8")
            Path(tmp, "intake.py").write_text("import re\n", encoding="utf-8")
            Path(tmp, "test_runstore.py").write_text("import discovery_core\n", encoding="utf-8")
            Path(tmp, "stray.py").write_text("import re\n", encoding="utf-8")
            problems, checked, skipped = bd.check_tree(tmp)
        self.assertEqual(checked, ["intake", "runstore", "stray"])
        self.assertTrue(any("runstore imports android module" in p for p in problems))
        self.assertTrue(any("stray is not classified" in p for p in problems))
        self.assertIn("scheduler", skipped)


if __name__ == "__main__":
    unittest.main()
