"""Tests of the permission manifest, SBOM, secret redaction, permission denial
and `aat security-audit`.

Run from the repository root:
    python -m unittest scripts.test_security_audit

Secret-looking fixture values are assembled from parts so that no file in
the repository holds one.
"""

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import aat  # noqa: E402
import boundaries  # noqa: E402
import checkpoint  # noqa: E402
import redaction  # noqa: E402
import security_audit as sa  # noqa: E402


def fake(*parts):
    return "".join(parts)


GITHUB_TOKEN = fake("gh", "p_", "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0")
ANTHROPIC_KEY = fake("sk-", "ant-", "api03-", "Zx9Yw8Vu7Ts6Rq5Po4Nm3")
AWS_KEY = fake("AK", "IA", "ABCDEFGHIJKLMNOP")
PRIVATE_KEY = fake("-----", "BEGIN RSA PRIVATE", " KEY-----\nMIIBOgIBAAJBAK\n-----", "END RSA PRIVATE",
                   " KEY-----")
BEARER = fake("Authorization: Bear", "er ", "abcDEF0123456789ghiJKL")
URL_CREDS = fake("https://deploy:", "Pa55w0rdValue", "@repo.example.invalid/x.git")
ASSIGNMENT = fake("db_pass", "word = ", "s3cr3tValue99")
JWT = fake("ey", "JhbGciOiJIUzI1NiJ9.", "ey", "JzdWIiOiIxMjM0NTY3ODkwIn0.", "dozjgNryP4J3jVmNHl0w5N")
INLINE_IMAGE = "data:image/png;base64," + "iVBORw0KGgo" * 8


AGENT_RO = """---
name: reader
description: Reads.
tools: Read, Glob, Grep
---

Body.
"""
SKILL = """---
name: helper
description: Helps.
allowed-tools: Read Glob Grep
---

Body.
"""
COMMAND = """---
description: Find.
allowed-tools:
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" find *)'
---

Run it.
"""


def write(root, rel, text):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_toolkit(root):
    """A small toolkit tree that passes every audit check once manifests are written."""
    root = Path(root)
    write(root, ".claude-plugin/plugin.json", json.dumps(
        {"name": "fixture-kit", "version": "9.9.9", "license": "Apache-2.0"}))
    write(root, "LICENSE", "Apache License\nVersion 2.0\n")
    write(root, "NOTICE", "Fixture notice.\n")
    write(root, ".claude/agents/reader.md", AGENT_RO)
    write(root, ".claude/skills/helper/SKILL.md", SKILL)
    write(root, ".claude/skills/helper/references/notes.md", "Notes.\n")
    write(root, "commands/find.md", COMMAND)
    write(root, "packs/pack-x/pack.json", json.dumps({"id": "pack-x", "version": "0.0.1"}))
    write(root, "packs/pack-x/agents/pack-reader.md", AGENT_RO.replace("reader", "pack-reader"))
    write(root, "scripts/pure.py", "import json\n\n\ndef f():\n    return json.dumps({})\n")
    write(root, "catalog/README.md", "Catalog.\n")
    for rel in ("SECURITY.md", "docs/security.md", "docs/security/threat-model.md"):
        write(root, rel, (ROOT / rel).read_text(encoding="utf-8"))
    return root


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.kit = make_toolkit(self.tmp / "kit")


class RedactionCase(unittest.TestCase):
    SAMPLES = (("github-token", GITHUB_TOKEN), ("anthropic-key", ANTHROPIC_KEY),
               ("aws-key-id", AWS_KEY), ("private-key", PRIVATE_KEY),
               ("bearer-header", BEARER), ("url-credentials", URL_CREDS),
               ("credential-assignment", ASSIGNMENT), ("jwt", JWT),
               ("inline-image", INLINE_IMAGE))

    def test_fingerprint_is_a_deterministic_key_derivation_not_a_plain_digest(self):
        value = "made-up-fixture-value"
        expected = hashlib.pbkdf2_hmac("sha256", value.encode("utf-8"),
                                       redaction.FINGERPRINT_SALT,
                                       redaction.FINGERPRINT_ITERATIONS).hex()
        self.assertEqual(redaction.fingerprint(value), expected[:redaction.FINGERPRINT_LENGTH])
        self.assertEqual(redaction.fingerprint(value), redaction.fingerprint(value))
        self.assertEqual(len(redaction.fingerprint(value)), redaction.FINGERPRINT_LENGTH)
        self.assertNotEqual(redaction.fingerprint(value),
                            hashlib.sha256(value.encode("utf-8")).hexdigest()[:12])
        self.assertGreaterEqual(redaction.FINGERPRINT_ITERATIONS, 100_000)

    def test_fingerprint_keeps_no_process_wide_cache_of_values(self):
        self.assertFalse(hasattr(redaction.fingerprint, "cache_info"))

    def test_scan_limit_fingerprints_only_the_first_spans(self):
        text = "\n".join([GITHUB_TOKEN, ANTHROPIC_KEY, AWS_KEY])
        found = redaction.scan_for_secrets(text, limit=1)
        self.assertEqual(len(found), 3)
        self.assertIsNotNone(found[0]["fingerprint"])
        self.assertEqual([f["fingerprint"] for f in found[1:]], [None, None])

    def test_each_kind_is_found_and_redacted_without_returning_the_value(self):
        for kind, sample in self.SAMPLES:
            with self.subTest(kind):
                text = "before %s after" % sample
                found = redaction.scan_for_secrets(text)
                self.assertEqual([f["kind"] for f in found], [kind])
                self.assertNotIn(sample, json.dumps(found))
                redacted = redaction.redact_secrets(text)
                self.assertIn("[redacted:%s]" % kind, redacted)
                self.assertEqual(redaction.scan_for_secrets(redacted), [])
                self.assertTrue(redacted.startswith("before ") and redacted.endswith(" after"))

    def test_placeholders_and_ordinary_text_are_not_secrets(self):
        for text in ("password: <your-password>", "token = ${GITHUB_TOKEN}",
                     "api_key: example-key-value", "Bearer authentication is used",
                     "password: required", "https://example.invalid/path",
                     "sha " + "a" * 64, "see docs/security.md"):
            with self.subTest(text):
                self.assertEqual(redaction.scan_for_secrets(text), [])

    def test_sensitive_environment_values_are_found_by_value(self):
        env = {"SERVICE_TOKEN": "plainLongValue", "HOME_DIR": "otherLongValue", "X_KEY": "short"}
        found = redaction.scan_for_secrets("log: plainLongValue and otherLongValue short", env)
        self.assertEqual([f["kind"] for f in found], ["environment-value"])
        self.assertEqual(redaction.redact_secrets("v=plainLongValue", env),
                         "v=[redacted:environment-value]")

    def test_structures_are_redacted_by_key_and_value(self):
        data = {fake("api", "Key"): "anything", "nested": [{"note": "x " + GITHUB_TOKEN}],
                "password": "<placeholder>", "count": 3}
        clean = redaction.redact_structure(data)
        self.assertEqual(clean["apiKey"], "[redacted:credential-field]")
        self.assertEqual(clean["nested"][0]["note"], "x [redacted:github-token]")
        self.assertEqual((clean["password"], clean["count"]), ("<placeholder>", 3))
        paths = [f["path"] for f in redaction.structure_findings(data)]
        self.assertEqual(paths, ["/apiKey", "/nested/0/note"])
        self.assertEqual(redaction.structure_findings(clean), [])

    def test_assert_artifact_clean_fails_closed_without_the_value(self):
        self.assertEqual(redaction.assert_artifact_clean(b"plain text"), [])
        for data in (BEARER.encode(), {"k": [ANTHROPIC_KEY]}, "x " + AWS_KEY):
            with self.subTest(type(data).__name__):
                with self.assertRaises(redaction.SecretLeakError) as caught:
                    redaction.assert_artifact_clean(data, "summary")
                self.assertNotIn("abcDEF0123456789", str(caught.exception))
                self.assertIn("summary holds 1 secret-like value", str(caught.exception))

    def test_sensitive_key_names_are_matched_in_linear_time(self):
        key = "aVeryLongCamelCaseConfigurationKeyNameXy"
        self.assertEqual(len(key), 40)
        for probe in (key, key[:39] + "!", "a" * 39 + "!", "a_" * 20 + "!"):
            with self.subTest(probe=probe):
                started = time.perf_counter()
                self.assertIsNone(redaction.SENSITIVE_KEY.match(probe))
                self.assertLess(time.perf_counter() - started, 0.1)

    def test_token_keys_are_credentials_and_token_counters_are_not(self):
        for key in ("token", "githubToken", "access_token", "refresh-token", "Authorization",
                    "storePassword", "api_key", "clientSecrets"):
            with self.subTest(key=key):
                self.assertTrue(redaction.SENSITIVE_KEY.match(key))
        for key in ("tokens", "tokensUsed", "tokenCount", "maxTokens", "usedTokens",
                    "promptTokens", "completionTokens", "tokenBudget", "secretary", "name"):
            with self.subTest(key=key):
                self.assertIsNone(redaction.SENSITIVE_KEY.match(key))
        value = fake("a1b2", "c3d4e5")
        clean = redaction.redact_structure({"token": value, "githubToken": value,
                                            "maxTokens": 400, "tokensUsed": "12"})
        self.assertEqual(clean, {"token": "[redacted:credential-field]",
                                 "githubToken": "[redacted:credential-field]",
                                 "maxTokens": 400, "tokensUsed": "12"})

    def test_groovy_signing_assignments_separated_by_whitespace(self):
        value = fake("abc", "12345678")
        for line in ("storePassword '%s'" % value, 'keyPassword "%s"' % value,
                     "    storePassword  '%s'" % value):
            with self.subTest(line=line):
                self.assertEqual([f["kind"] for f in redaction.scan_for_secrets(line)],
                                 ["credential-assignment"])
                self.assertNotIn(value, redaction.redact_secrets(line))
        for line in ('storePassword System.getenv("STORE_PASSWORD")',
                     "the password reset link expires in 30 minutes"):
            with self.subTest(line=line):
                self.assertEqual(redaction.scan_for_secrets(line), [])

    def test_json_text_is_checked_by_key_name(self):
        text = json.dumps({"client_secret": "abc"})
        self.assertEqual([f["kind"] for f in redaction.scan_json_text(text)], ["credential-field"])
        self.assertEqual(redaction.scan_json_text("{not json"), [])


class CheckpointSanitizationCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = checkpoint.RunStore(Path(self._tmp.name) / "store", clock=lambda: 5.0, pid=1)
        self.run = "ORC-0123456789ab"
        self.state = {"schemaVersion": 1, "runId": self.run, "status": "running"}

    def test_records_are_redacted_before_they_are_written(self):
        self.store.save(dict(self.state), {"summary": "used " + GITHUB_TOKEN, "token": "abc"})
        text = (self.store.run_dir(self.run) / "record.json").read_text(encoding="utf-8")
        self.assertNotIn(GITHUB_TOKEN, text)
        self.assertEqual(self.store.audit_clean(self.run), [])

    def test_a_secret_left_in_a_run_directory_is_found(self):
        self.store.save(dict(self.state))
        with open(self.store.run_dir(self.run) / "events.jsonl", "a", encoding="ascii") as out:
            out.write(json.dumps({"kind": "note", "detail": "header " + BEARER}) + "\n")
        found = self.store.audit_clean(self.run)
        self.assertEqual([(f["file"], f["kind"]) for f in found],
                         [("events.jsonl", "bearer-header")])
        self.assertTrue(sa.checkpoint_sanitization_problems(found))

    def test_events_are_redacted_before_they_are_appended(self):
        self.store.save(dict(self.state))
        self.store.event(self.run, "note", "T1", detail="header " + BEARER,
                         nested={"password": fake("hunter", "2hunter2")},
                         items=["key " + ANTHROPIC_KEY])
        text = (self.store.run_dir(self.run) / "events.jsonl").read_text(encoding="ascii")
        for secret in (BEARER.split()[-1], "hunter2hunter2", ANTHROPIC_KEY):
            self.assertNotIn(secret, text)
        event = self.store.events(self.run)[0]
        self.assertEqual(event["nested"]["password"], "[redacted:credential-field]")
        self.assertEqual((event["kind"], event["taskId"]), ("note", "T1"))
        self.assertEqual(self.store.audit_clean(self.run), [])

    def test_checkpoints_are_redacted_before_they_are_sealed(self):
        state = dict(self.state, note="used " + GITHUB_TOKEN,
                     settings={"apiKey": fake("abcd", "1234efgh")}, maxTokens=400)
        self.store.save(state)
        self.store.save(state)
        directory = self.store.run_dir(self.run)
        for name in ("checkpoint.json", "checkpoint.prev.json"):
            text = (directory / name).read_text(encoding="utf-8")
            self.assertNotIn(GITHUB_TOKEN, text, name)
            self.assertNotIn("abcd1234efgh", text, name)
        loaded = self.store.load(self.run)
        self.assertEqual(loaded["note"], "used [redacted:github-token]")
        self.assertEqual(loaded["settings"]["apiKey"], "[redacted:credential-field]")
        self.assertEqual(loaded["maxTokens"], 400)
        self.assertEqual(state["note"], "used " + GITHUB_TOKEN)
        self.assertEqual(self.store.audit_clean(self.run), [])

    def test_a_dirty_artifact_is_refused_and_not_written(self):
        self.store.save(dict(self.state))
        with self.assertRaises(redaction.SecretLeakError):
            self.store.write_artifact(self.run, "summary", "key " + ANTHROPIC_KEY,
                                      require_clean=True)
        self.assertFalse((self.store.run_dir(self.run) / "artifacts").exists())
        ref = self.store.write_artifact(self.run, "summary", "clean", require_clean=True)
        self.assertEqual(self.store.read_artifact(self.run, ref["name"]), b"clean")

    def test_seal_detects_tampering_and_the_caller_state_is_unsealed(self):
        state = dict(self.state)
        self.store.save(state)
        self.assertNotIn(checkpoint.SEAL, state)
        path = self.store.run_dir(self.run) / "checkpoint.json"
        data = json.loads(path.read_text())
        self.assertEqual(data[checkpoint.SEAL], checkpoint.seal_digest(data))
        data["status"] = "completed"
        path.write_text(json.dumps(data))
        with self.assertRaises(checkpoint.CheckpointError):
            self.store.load(self.run)


class ManifestCase(Base):
    def test_every_component_is_listed_sorted_and_deterministic(self):
        first = sa.build_permission_manifest(self.kit)
        second = sa.build_permission_manifest(self.kit)
        self.assertEqual(sa.render_json(first), sa.render_json(second))
        ids = [c["id"] for c in first["components"]]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(set(ids), {"agent:reader", "agent:pack-reader", "command:find",
                                    "script:pure", "skill:helper"})
        self.assertEqual(first["counts"]["total"], 5)
        self.assertEqual(len(first["contentSha256"]), 64)
        by_id = {c["id"]: c for c in first["components"]}
        self.assertEqual(by_id["agent:pack-reader"]["pack"], "pack-x")
        self.assertEqual(by_id["command:find"]["executes"], "pinned:aat find")
        self.assertTrue(all(c["readOnly"] for c in first["components"]))

    def test_written_manifest_verifies_and_drift_is_reported(self):
        sa.write_manifests(self.kit)
        self.assertEqual(sa.verify_permission_manifest(self.kit), [])
        write(self.kit, ".claude/agents/reader.md", AGENT_RO + "More.\n")
        write(self.kit, "scripts/extra.py", "x = 1\n")
        (self.kit / "commands/find.md").unlink()
        found = " | ".join(sa.verify_permission_manifest(self.kit))
        self.assertIn("agent:reader changed without a manifest update", found)
        self.assertIn("script:extra is not in the manifest", found)
        self.assertIn("command:find is in the manifest but not in the repository", found)

    def test_skill_supporting_files_are_part_of_its_digest(self):
        sa.write_manifests(self.kit)
        write(self.kit, ".claude/skills/helper/references/notes.md", "Changed.\n")
        self.assertIn("skill:helper changed without a manifest update",
                      sa.verify_permission_manifest(self.kit))

    def test_hand_edited_manifest_is_refused(self):
        sa.write_manifests(self.kit)
        path = self.kit / sa.MANIFEST_PATH
        data = json.loads(path.read_text())
        data["components"][0]["readOnly"] = False
        path.write_text(json.dumps(data))
        found = " | ".join(sa.verify_permission_manifest(self.kit))
        self.assertIn("contentSha256 does not match", found)
        self.assertIn("permissions differ from the manifest", found)
        path.write_text("{")
        self.assertIn("is not valid JSON", sa.verify_permission_manifest(self.kit)[0])
        path.unlink()
        self.assertIn("is missing", sa.verify_permission_manifest(self.kit)[0])

    def test_line_endings_do_not_change_digests(self):
        before = sa.build_permission_manifest(self.kit)["contentSha256"]
        path = self.kit / ".claude/agents/reader.md"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(sa.build_permission_manifest(self.kit)["contentSha256"], before)

    def test_read_only_defaults_are_enforced(self):
        cases = {
            "writer": ("tools: Read, Edit\n", "may write files without a justification"),
            "inherits": ("", "declares no tools and inherits every tool"),
            "shell": ("tools: Read, Bash\n", "may run any command"),
            "fetcher": ("tools: Read, WebFetch\n", "may reach the network"),
            "spawner": ("tools: Read, Agent\n", "may start other agents"),
            "odd": ("tools: Read, Teleport\n", "declares unknown tools"),
        }
        for name, (line, message) in cases.items():
            with self.subTest(name):
                write(self.kit, ".claude/agents/%s.md" % name,
                      "---\nname: %s\ndescription: d\n%s---\n\nBody.\n" % (name, line))
                manifest = sa.build_permission_manifest(self.kit)
                found = " | ".join(sa.read_only_problems(manifest))
                self.assertIn("agent:%s" % name, found)
                self.assertIn(message, found)
                (self.kit / (".claude/agents/%s.md" % name)).unlink()

    def test_a_command_that_runs_a_writing_subcommand_is_not_read_only(self):
        write(self.kit, "commands/enable.md", COMMAND.replace(" find *", " packs *"))
        manifest = sa.build_permission_manifest(self.kit)
        self.assertIn("command:enable runs an aat subcommand that is not read-only",
                      sa.read_only_problems(manifest))

    def test_script_facts(self):
        facts = sa.script_facts(
            "import subprocess\nimport urllib.request\nfrom pathlib import Path\n"
            "Path('x').write_text('y')\nopen('f', 'a')\nopen('g')\n")
        self.assertEqual(facts["writes"], ["open:a", "path.write_text"])
        self.assertEqual(facts["processes"], ["subprocess"])
        self.assertEqual(facts["network"], ["urllib.request"])
        self.assertEqual(sa.script_facts("import socket\nsocket.gethostname()\n")["network"], [])
        self.assertEqual(sa.script_facts("import socket\nsocket.create_connection(1)\n")["network"],
                         ["socket"])
        self.assertEqual(sa.script_facts("from urllib.parse import quote\n")["network"], [])

    def test_script_facts_resolve_import_aliases(self):
        cases = (("import shutil as sh\nsh.rmtree(p)\n", "shutil.rmtree"),
                 ("from shutil import rmtree\nrmtree(p)\n", "shutil.rmtree"),
                 ("from shutil import copytree as ct\nct(a, b)\n", "shutil.copytree"),
                 ("import os as o\no.remove(p)\n", "os.remove"),
                 ("from os import replace as r\nr(a, b)\n", "os.replace"),
                 ("import tempfile as t\nt.mkdtemp()\n", "tempfile.mkdtemp"),
                 ("from io import open as op\nop(p, 'w')\n", "io.open:w"))
        for source, evidence in cases:
            with self.subTest(source=source):
                self.assertEqual(sa.script_facts(source)["writes"], [evidence])

    def test_script_facts_count_delegated_effects(self):
        # A reference to verifier.verify, called or kept for later, carries the
        # verifier's Gradle run and stale result removal.
        for source in ("import verifier\nverifier.verify(r, t, c, s)\n",
                       "import verifier\nrun = None or verifier.verify\n",
                       "from verifier import verify\n"):
            with self.subTest(source=source):
                facts = sa.script_facts(source)
                self.assertEqual(facts["writes"], ["delegates:verifier.verify"])
                self.assertEqual(facts["processes"], ["delegates:verifier.verify"])
        facts = sa.script_facts("import verifier\nverifier.git_revision(r)\n")
        self.assertEqual((facts["writes"], facts["processes"]),
                         ([], ["delegates:verifier.git_revision"]))
        self.assertEqual(sa.script_facts("import verifier\nverifier.PASSED\n")["processes"], [])

    def test_cli_shortcuts_manifest_entry_records_delegated_effects(self):
        manifest = sa.build_permission_manifest(ROOT)
        entry = next(c for c in manifest["components"] if c["id"] == "script:cli_shortcuts")
        self.assertFalse(entry["readOnly"])
        self.assertTrue(entry["writes"])
        self.assertEqual(entry["executes"], "process")
        self.assertIn("delegates:verifier.verify", entry["writeEvidence"])
        self.assertEqual(sa.component_violations(entry), [])

    def test_script_facts_open_modes(self):
        cases = (("from pathlib import Path\nPath(p).open('w')\n", ["path.open:w"]),
                 ("from pathlib import Path\nPath(p).open(mode='ab')\n", ["path.open:ab"]),
                 ("from pathlib import Path\nPath(p).open(mode)\n", ["path.open:?"]),
                 ("import io\nio.open(p, 'r+')\n", ["io.open:r+"]),
                 ("import io\nio.open(p, mode=m)\n", ["io.open:?"]),
                 ("open(p, m)\n", ["open:?"]),
                 ("open(p, mode=m)\n", ["open:?"]),
                 ("from pathlib import Path\nPath(p).open()\nPath(p).open('rb')\n", []),
                 ("import io\nio.open(p)\nopen(p, 'r')\n", []))
        for source, writes in cases:
            with self.subTest(source=source):
                self.assertEqual(sa.script_facts(source)["writes"], writes)

    def test_script_facts_asyncio_and_dynamic_imports_reach_the_network(self):
        cases = (("import asyncio\nasyncio.open_connection('h', 1)\n",
                  ["asyncio.open_connection"]),
                 ("import asyncio as aio\naio.start_server(cb, 'h', 1)\n",
                  ["asyncio.start_server"]),
                 ("from asyncio import open_unix_connection as o\no('s')\n",
                  ["asyncio.open_unix_connection"]),
                 ("import asyncio\nloop = asyncio.get_event_loop()\n"
                  "loop.create_connection(f, 'h', 1)\n", ["asyncio.create_connection"]),
                 ("import importlib\nimportlib.import_module('socket')\n",
                  ["importlib.import_module:socket"]),
                 ("from importlib import import_module as im\nim('urllib.request')\n",
                  ["importlib.import_module:urllib.request"]),
                 ("__import__('http.client')\n", ["__import__:http.client"]),
                 ("import asyncio\nasyncio.run(main())\n", []),
                 ("import importlib\nimportlib.import_module('json')\n", []))
        for source, network in cases:
            with self.subTest(source=source):
                self.assertEqual(sa.script_facts(source)["network"], network)

    def test_no_toolkit_script_reaches_the_network_after_alias_resolution(self):
        for path in sorted((ROOT / "scripts").glob("*.py")):
            if path.name.startswith("test_"):
                continue
            facts = sa.script_facts(path.read_text(encoding="utf-8"))
            with self.subTest(script=path.name):
                self.assertEqual(facts["network"], [])

    def test_scripts_need_justifications_that_match_their_facts(self):
        write(self.kit, "scripts/runner.py", "import subprocess\n")
        write(self.kit, "scripts/gitenv.py", "x = 1\n")
        manifest = sa.build_permission_manifest(self.kit)
        found = [p for c in manifest["components"] for p in sa.component_violations(c)]
        self.assertIn("script:runner starts processes without a justification", found)
        self.assertIn("script:gitenv has a stale processes justification", found)

    def test_real_repository_manifest_is_current(self):
        self.assertEqual(sa.verify_permission_manifest(ROOT), [])
        manifest = json.loads((ROOT / sa.MANIFEST_PATH).read_text(encoding="utf-8"))
        kinds = {c["kind"] for c in manifest["components"]}
        self.assertEqual(kinds, {"agent", "skill", "command", "script"})
        packs = {c["pack"] for c in manifest["components"]}
        self.assertEqual(packs, {"core", "pack-specialist-devices"})
        scripts = {c["id"][len("script:"):] for c in manifest["components"]
                   if c["kind"] == "script"}
        expected = {p.stem for p in (ROOT / "scripts").glob("*.py")
                    if not p.name.startswith("test_")}
        self.assertEqual(scripts, expected)
        for component in manifest["components"]:
            if component["kind"] != "script":
                self.assertTrue(component["readOnly"], component["id"])


class SbomCase(Base):
    def test_cyclonedx_shape_and_determinism(self):
        bom = sa.build_sbom(self.kit)
        self.assertEqual((bom["bomFormat"], bom["specVersion"], bom["version"]),
                         ("CycloneDX", "1.5", 1))
        self.assertEqual(bom, sa.build_sbom(self.kit))
        self.assertTrue(bom["serialNumber"].startswith("urn:uuid:"))
        self.assertNotIn("timestamp", bom["metadata"])
        self.assertEqual(bom["metadata"]["component"]["name"], "fixture-kit")
        refs = [c["bom-ref"] for c in bom["components"]]
        self.assertIn("runtime:cpython", refs)
        self.assertIn("pack:pack-x", refs)
        files = [c for c in bom["components"] if c["type"] == "file"]
        self.assertEqual(len(files), 5)
        for component in files:
            self.assertEqual(component["hashes"][0]["alg"], "SHA-256")
            self.assertEqual(component["licenses"], [{"license": {"id": "Apache-2.0"}}])
        props = {p["name"]: p["value"] for p in bom["metadata"]["properties"]}
        self.assertEqual(props["aat:runtime-dependencies"], "none (standard library only)")

    def test_verify_reports_drift_third_party_imports_and_license(self):
        sa.write_manifests(self.kit)
        self.assertEqual(sa.verify_sbom(self.kit), [])
        write(self.kit, "scripts/pure.py", "import requests\n")
        found = " | ".join(sa.verify_sbom(self.kit))
        self.assertIn("pure.py imports requests, which is not in the standard library", found)
        self.assertIn("script:pure differs in the SBOM", found)
        write(self.kit, "LICENSE", "Other terms\n")
        self.assertIn("LICENSE does not hold", " | ".join(sa.verify_sbom(self.kit)))
        (self.kit / sa.SBOM_PATH).unlink()
        self.assertIn("is missing", sa.verify_sbom(self.kit)[0])

    def test_real_repository_sbom_is_current_and_stdlib_only(self):
        self.assertEqual(sa.verify_sbom(ROOT), [])
        self.assertEqual(sa.stdlib_only_problems(ROOT), [])


class PermissionDenialCase(unittest.TestCase):
    READER = {"id": "agent:reader", "kind": "agent", "tools": ["Glob", "Grep", "Read"],
              "readOnly": True, "writes": False, "executes": "none", "network": "none",
              "justification": None}
    WRITER = {"id": "role:writer", "kind": "role", "tools": ["Read", "Write", "Edit"],
              "readOnly": False, "writes": True, "executes": "none", "network": "none",
              "justification": "scoped task", "allowedPaths": ["app/src/main/"]}
    COMMAND = {"id": "command:find", "kind": "command",
               "tools": ['Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" find *)'],
               "readOnly": True, "writes": False, "executes": "pinned:aat find",
               "network": "none", "justification": None}

    def decide(self, component, **action):
        return sa.check_permission_denial(component, action)

    def test_restricted_actions_are_denied_with_an_audit_record(self):
        cases = (
            (self.READER, {"tool": "Write", "path": "app/A.kt"}, "tool-not-granted"),
            (self.READER, {"tool": "Bash", "command": "ls"}, "tool-not-granted"),
            (self.READER, {"tool": "Read", "path": "../x"}, "path-outside-root"),
            (self.READER, {"tool": "Read", "path": "/etc/passwd"}, "path-outside-root"),
            (self.READER, {"tool": "Read", "path": "C:\\secrets.txt"}, "path-outside-root"),
            (self.READER, {"tool": "Read", "path": "app/.env.local"}, "private-material"),
            (self.READER, {"tool": "Read", "path": "keys/upload.jks"}, "private-material"),
            (self.READER, {"tool": "Teleport"}, "unknown-tool"),
            (self.WRITER, {"tool": "Write", "path": "core/B.kt"}, "outside-allowed-paths"),
            (self.WRITER, {"tool": "Write", "path": "app\\src\\..\\..\\..\\x"}, "path-outside-root"),
            (self.WRITER, {"tool": "Edit", "path": "app/src/main/../../../.git/config"},
             "blocked-path"),
            (dict(self.WRITER, allowedPaths=None), {"tool": "Write", "path": ".git/config"},
             "blocked-path"),
            (dict(self.WRITER, allowedPaths=None),
             {"tool": "Write", "path": ".github/workflows/ci.yml"}, "blocked-path"),
            (dict(self.WRITER, tools=["WebFetch"]), {"tool": "WebFetch"}, "no-egress"),
            (self.COMMAND, {"tool": "Bash", "command": "rm -rf /"}, "command-not-pinned"),
            (self.COMMAND, {"tool": "Bash",
                            "command": "python3 scripts/aat.py packs enable x"},
             "command-not-pinned"),
            (self.COMMAND, {"tool": "Bash",
                            "command": "python3 scripts/aat.py find x; rm -rf /"},
             "command-not-pinned"),
        )
        for component, action, rule in cases:
            with self.subTest(action=action):
                result = sa.check_permission_denial(component, action)
                self.assertEqual((result["decision"], result["allowed"], result["rule"]),
                                 ("deny", False, rule))
                audit = result["audit"]
                self.assertEqual(audit["decision"], "deny")
                self.assertEqual(len(audit["recordSha256"]), 64)
                if isinstance(action.get("path"), str):
                    self.assertNotIn(action["path"], json.dumps(audit))

    def test_invalid_inputs_fail_closed(self):
        for component, action in ((None, {"tool": "Read"}), ({}, {"tool": "Read"}),
                                  (self.READER, "Read"), (self.READER, {"tool": "Read",
                                                                         "path": ""})):
            with self.subTest(component=component, action=action):
                self.assertFalse(sa.check_permission_denial(component, action)["allowed"])

    def test_granted_actions_are_allowed(self):
        self.assertTrue(self.decide(self.READER, tool="Read", path="app/src/main/A.kt")["allowed"])
        self.assertTrue(self.decide(self.READER, tool="Grep")["allowed"])
        self.assertTrue(self.decide(self.WRITER, tool="Write", path="app/src/main/ui/A.kt")["allowed"])
        self.assertTrue(self.decide(self.COMMAND, tool="Bash",
                                    command='python3 "x/scripts/aat.py" find navigation')["allowed"])

    def test_probes_against_the_real_manifest_are_all_denied(self):
        probes = sa.permission_denial_probes(sa.build_permission_manifest(ROOT))
        self.assertGreater(len(probes), 100)
        self.assertEqual([p for p in probes if p.get("problem")], [])
        self.assertTrue(all(p["decision"] == "deny" for p in probes))


class RepositoryChecksCase(Base):
    def test_secret_scan_and_allowlist(self):
        write(self.kit, "notes.txt", "x\nkey " + ANTHROPIC_KEY + "\n")
        found = sa.secret_scan(self.kit, allowlist={})
        self.assertEqual([(f["file"], f["line"], f["kind"]) for f in found],
                         [("notes.txt", 2, "anthropic-key")])
        self.assertNotIn(ANTHROPIC_KEY, json.dumps(found))
        allow = {("notes.txt", "anthropic-key", found[0]["fingerprint"]): "fixture",
                 ("NOTICE", "jwt", "0" * 12): "stale",
                 ("gone.txt", "jwt", "0" * 12): "file not in this tree"}
        left = sa.secret_scan(self.kit, allowlist=allow)
        self.assertEqual([(f["file"], f["kind"]) for f in left],
                         [("NOTICE", "unused-allowlist-entry")])

    def test_secret_scan_fails_closed_past_the_fingerprint_budget(self):
        write(self.kit, "a.txt", GITHUB_TOKEN + "\n" + ANTHROPIC_KEY + "\n")
        write(self.kit, "b.txt", "\n".join([GITHUB_TOKEN, ANTHROPIC_KEY, AWS_KEY]) + "\n")
        derived = []
        original = redaction.fingerprint

        def counting(value):
            derived.append(1)
            return original(value)

        redaction.fingerprint = counting
        try:
            found = sa.secret_scan(self.kit, allowlist={}, max_fingerprints=3)
        finally:
            redaction.fingerprint = original
        self.assertLessEqual(len(derived), 3)
        self.assertEqual([(f["file"], f["kind"]) for f in found
                          if f["kind"] == "fingerprint-budget-exceeded"],
                         [("b.txt", "fingerprint-budget-exceeded")])
        self.assertNotIn(None, [f["fingerprint"] for f in found])
        self.assertNotIn(GITHUB_TOKEN, json.dumps(found))
        under = sa.secret_scan(self.kit, allowlist={}, max_fingerprints=5)
        self.assertEqual(len(under), 5)
        self.assertTrue(all(len(f["fingerprint"]) == redaction.FINGERPRINT_LENGTH
                            for f in under))

    def test_secret_scan_skips_binary_and_cache_directories(self):
        (self.kit / "image.bin").write_bytes(b"\0\1" + GITHUB_TOKEN.encode())
        write(self.kit, ".git/config", GITHUB_TOKEN)
        write(self.kit, "scripts/__pycache__/x.txt", GITHUB_TOKEN)
        self.assertEqual(sa.secret_scan(self.kit, allowlist={}), [])

    def test_privacy_rules_for_ci(self):
        good = ("permissions:\n  contents: read\njobs:\n  a:\n    steps:\n"
                "      - uses: actions/checkout@" + "1" * 40 + "\n"
                "        with:\n          persist-credentials: false\n")
        write(self.kit, ".github/workflows/ci.yml", good)
        self.assertEqual(sa.privacy_problems(self.kit), [])
        bad = good.replace("contents: read", "contents: write").replace(
            "1" * 40, "v4").replace("persist-credentials: false", "token: ${{ secrets.X }}")
        write(self.kit, ".github/workflows/ci.yml", bad)
        found = " | ".join(sa.privacy_problems(self.kit))
        for message in ("references repository secrets", "contents: read",
                        "keeps the checkout token", "not pinned to a commit"):
            self.assertIn(message, found)

    def test_privacy_rules_reject_read_all_and_the_automatic_token(self):
        good = ("permissions:\n  contents: read\njobs:\n  a:\n    steps:\n"
                "      - uses: actions/checkout@" + "1" * 40 + "\n"
                "        with:\n          persist-credentials: false\n")
        write(self.kit, ".github/workflows/scan.yml", good)
        self.assertEqual(sa.privacy_problems(self.kit), [])
        read_all = good.replace("permissions:\n  contents: read", "permissions: read-all")
        scoped = read_all.replace("  a:\n", "  a:\n    permissions:\n      contents: read\n")
        token = good + "      - uses: example/scan@" + "2" * 40 + "\n" \
            "        env:\n          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}\n"
        for bad, message in (
                (token, "references repository secrets"),
                (good + "        env:\n          KEY: ${{ secrets.API_KEY }}\n",
                 "references repository secrets"),
                (read_all, "contents: read"),
                (scoped, "contents: read"),
                (good.replace("contents: read", "write-all").replace(":\n  write-all", ": write-all"),
                 "contents: read")):
            with self.subTest(message=message, bad=bad[-40:]):
                write(self.kit, ".github/workflows/scan.yml", bad)
                self.assertIn(message, " | ".join(sa.privacy_problems(self.kit)))

    def test_privacy_rules_allow_read_all_only_for_job_scoped_scorecard(self):
        scoped = ("permissions: read-all\njobs:\n  analysis:\n    permissions:\n"
                  "      security-events: write\n    steps:\n"
                  "      - uses: actions/checkout@" + "1" * 40 + "\n"
                  "        with:\n          persist-credentials: false\n"
                  "  other:\n    permissions:\n      contents: read\n    steps:\n"
                  "      - run: echo ok\n")
        write(self.kit, ".github/workflows/scorecard.yml", scoped)
        self.assertEqual(sa.privacy_problems(self.kit), [])
        unscoped = scoped.replace("    permissions:\n      contents: read\n", "")
        write(self.kit, ".github/workflows/scorecard.yml", unscoped)
        self.assertIn("contents: read", " | ".join(sa.privacy_problems(self.kit)))

    def test_network_script_breaks_privacy(self):
        write(self.kit, "scripts/phone_home.py", "import urllib.request\n")
        self.assertIn("script:phone_home reaches the network", sa.privacy_problems(self.kit))

    def test_policy_presence(self):
        self.assertEqual(sa.policy_problems(self.kit), [])
        write(self.kit, "SECURITY.md", "# Security\n\n## Reporting a vulnerability\n")
        self.assertIn("SECURITY.md has no section Non-goals", sa.policy_problems(self.kit))
        (self.kit / "docs/security/threat-model.md").write_text("SEC-01\n")
        self.assertIn("docs/security/threat-model.md does not cover SEC-14",
                      sa.policy_problems(self.kit))
        (self.kit / "SECURITY.md").unlink()
        self.assertEqual(sa.policy_problems(self.kit), ["SECURITY.md is missing"])

    def test_full_audit_on_the_fixture(self):
        report = sa.run_security_audit(self.kit)
        self.assertFalse(report["ok"])
        failing = {c["id"] for c in report["checks"] if not c["ok"]}
        self.assertEqual(failing, {"permission-manifest", "sbom"})
        report = sa.run_security_audit(self.kit, write=True)
        self.assertTrue(report["ok"], [c for c in report["checks"] if not c["ok"]])
        self.assertEqual(report["written"], [sa.MANIFEST_PATH, sa.SBOM_PATH])
        self.assertEqual(len(report["checks"]), 7)


class CliCase(Base):
    def run_aat(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_real_repository_passes_in_both_formats(self):
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "aat.py"),
                               "security-audit", "--root", str(ROOT)],
                              capture_output=True, timeout=300, check=False)
        self.assertEqual(done.returncode, 0, done.stdout.decode())
        self.assertIn(b"security audit passed (7 of 7 checks passed)", done.stdout)
        code, out, err = self.run_aat("security-audit", "--root", ROOT, "--format", "json")
        body = json.loads(out)
        self.assertEqual((code, err, body["tool"], body["ok"]), (0, "", "aat security-audit", True))
        self.assertEqual(body["written"], [])

    def test_fixture_fails_then_passes_after_write_manifests(self):
        code, out, _ = self.run_aat("security-audit", "--root", self.kit)
        self.assertEqual(code, 1)
        self.assertIn("FAIL permission-manifest", out)
        self.assertFalse((self.kit / sa.MANIFEST_PATH).exists())
        code, out, _ = self.run_aat("security-audit", "--root", self.kit, "--write-manifests")
        self.assertEqual(code, 0, out)
        self.assertIn("wrote catalog/permission-manifest.v1.json", out)
        self.assertTrue((self.kit / sa.SBOM_PATH).is_file())

    def test_a_directory_that_is_not_a_toolkit_is_refused(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        code, out, err = self.run_aat("security-audit", "--root", empty)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("ROOT is not a toolkit root", err)

    def test_new_modules_are_classified(self):
        self.assertEqual(boundaries.classify("security_audit"), "workflow")
        self.assertEqual(boundaries.classify("redaction"), "workflow")
        for name in ("security_audit", "redaction"):
            source = (HERE / ("%s.py" % name)).read_text(encoding="utf-8")
            self.assertEqual(boundaries.check_module(name, source), [])


class GitleaksWorkflowCase(unittest.TestCase):
    """The gitleaks job in security-scans.yml scans merge commits and the
    final tree for every event, as docs/ci.md describes."""

    WORKFLOW = ROOT / ".github" / "workflows" / "security-scans.yml"
    FLAGS = "--verbose --redact --config .gitleaks.toml"

    def setUp(self):
        text = self.WORKFLOW.read_text(encoding="utf-8")
        start = text.index("\n  gitleaks:\n")
        end = text.index("\n  toolkit:\n", start)
        self.job = text[start:end]
        self.script = self.job[self.job.index("run: |\n", self.job.index("- name: gitleaks")):]

    def test_checkout_fetches_the_full_history(self):
        self.assertIn("fetch-depth: 0", self.job)
        self.assertIn("persist-credentials: false", self.job)

    def test_git_scans_include_merge_commits(self):
        self.assertIn('scan_git() { gitleaks git %s "$@"; }' % self.FLAGS, self.script)
        self.assertIn('scan_git --log-opts="-m $PR_BASE..$PR_HEAD"', self.script)
        self.assertIn('scan_git --log-opts="-m $PUSH_BEFORE..$PUSH_AFTER"', self.script)
        # A new branch, a schedule and a manual run scan the full history.
        self.assertEqual(self.script.count('scan_git --log-opts="-m --all --full-history"'), 2)
        self.assertIn('if [ "$PUSH_BEFORE" = "$zero_sha" ]; then', self.script)
        self.assertIn('zero_sha="%s"' % ("0" * 40), self.script)
        job_code = "\n".join(
            line for line in self.job.splitlines()
            if not line.lstrip().startswith("#")
        )
        for omission in ("--first-parent", "--no-merges"):
            self.assertNotIn(omission, job_code)

    def test_every_event_scans_the_final_tree(self):
        self.assertIn("scan_dir() { gitleaks dir %s .; }" % self.FLAGS, self.script)
        after_case = self.script[self.script.index("esac"):]
        self.assertIn("scan_dir", after_case)

    def test_event_values_reach_the_script_through_env_only(self):
        self.assertNotIn("${{", self.script)
        self.assertIn("set -euo pipefail", self.script)
        for name in ("PR_BASE", "PR_HEAD", "PUSH_BEFORE", "PUSH_AFTER"):
            self.assertIn("require_sha %s \"$%s\"" % (name, name), self.script)

    def test_ci_page_describes_the_coverage(self):
        page = (ROOT / "docs" / "ci.md").read_text(encoding="utf-8")
        self.assertIn('--log-opts="-m', page)
        self.assertIn("gitleaks dir", page)


class GitleaksAllowlistCase(unittest.TestCase):
    """The .gitleaks.toml allowlist path is anchored to the repository root:
    it matches the root-relative test files that `gitleaks git` and
    `gitleaks dir .` report, and no nested or absolute path."""

    CONFIG = ROOT / ".gitleaks.toml"
    EXPECTED_VALUES = [
        "^abcDEF0123456789ghiJKL$",
        "^Zx9Yw8Vu7Ts6Rq5Po4Nm3$",
        "^abcdef123456$",
        "^sk_live_123456$",
        "^abcdef0123456789abcdef0123456789abcd$",
    ]

    def setUp(self):
        with self.CONFIG.open("rb") as handle:
            config = tomllib.load(handle)
        self.assertEqual(len(config["allowlists"]), 1)
        self.allowlist = config["allowlists"][0]

    def matches(self, path):
        return any(re.search(pattern, path) for pattern in self.allowlist["paths"])

    def test_path_pattern(self):
        self.assertEqual(self.allowlist["paths"], [r"^scripts/test_[a-z0-9_]+\.py$"])

    def test_root_relative_test_paths_match(self):
        for path in (
            "scripts/test_security_audit.py",
            "scripts/test_redaction_2.py",
            "scripts/test_aat.py",
        ):
            with self.subTest(path=path):
                self.assertTrue(self.matches(path))

    def test_nested_relative_paths_do_not_match(self):
        for path in (
            "examples/scripts/test_aat.py",
            "a/b/scripts/test_security_audit.py",
            "docs/scripts/test_redaction_2.py",
        ):
            with self.subTest(path=path):
                self.assertFalse(self.matches(path))

    def test_absolute_paths_do_not_match(self):
        for path in (
            "/tmp/checkout/examples/scripts/test_aat.py",
            "/home/runner/work/repo/repo/examples/scripts/test_aat.py",
            "/tmp/checkout/scripts/test_security_audit.py",
            "/home/runner/work/repo/repo/scripts/test_aat.py",
            "/scripts/test_aat.py",
        ):
            with self.subTest(path=path):
                self.assertFalse(self.matches(path))

    def test_other_paths_do_not_match(self):
        for path in (
            "scripts/aat.py",
            "docs/security.md",
            "/tmp/checkout/scripts/aat.py",
            "/tmp/checkout/docs/security.md",
            "myscripts/test_security_audit.py",
            "/tmp/checkout/myscripts/test_aat.py",
            "scripts/test_aat.py.bak",
            "scripts/sub/test_aat.py",
            "scripts/test_Upper.py",
        ):
            with self.subTest(path=path):
                self.assertFalse(self.matches(path))

    def test_values_are_checked_against_the_secret(self):
        self.assertEqual(self.allowlist["regexTarget"], "secret")

    def test_values_and_condition_are_unchanged(self):
        self.assertEqual(self.allowlist["condition"], "AND")
        self.assertEqual(self.allowlist["regexes"], self.EXPECTED_VALUES)


GITLEAKS_VERSION = "8.30.1"
# Two made-up values the allowlist lists, and one it does not.
LISTED_FIXTURE = 'VALUES = ["%s", "%s"]\n' % (
    fake("api_", "key=", "sk_live_", "123456"),
    fake("tok", "en: ", "abcdef0123456789", "abcdef0123456789abcd"),
)
UNLISTED_FIXTURE = 'VALUES = ["%s"]\n' % fake("api_", "key=", "Qm7Rt2Vx9", "Kp4Ws8Ny3Lb")


def find_gitleaks():
    """Return the gitleaks binary to run, or None. AAT_GITLEAKS names it;
    otherwise gitleaks is looked up on PATH. Only the pinned version is
    accepted."""
    binary = os.environ.get("AAT_GITLEAKS") or shutil.which("gitleaks")
    if not binary:
        return None
    try:
        done = subprocess.run([binary, "version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0 or done.stdout.strip() != GITLEAKS_VERSION:
        return None
    return binary


class GitleaksScanCase(unittest.TestCase):
    """The allowlist as the pinned gitleaks applies it. Skipped unless
    gitleaks 8.30.1 is on PATH or named by AAT_GITLEAKS."""

    @classmethod
    def setUpClass(cls):
        cls.gitleaks = find_gitleaks()
        if cls.gitleaks is None:
            raise unittest.SkipTest("gitleaks %s not available" % GITLEAKS_VERSION)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.checkout = Path(self.tmp.name).resolve() / "checkout"
        self.checkout.mkdir()
        (self.checkout / ".gitleaks.toml").write_bytes(
            (ROOT / ".gitleaks.toml").read_bytes())
        self.report = Path(self.tmp.name) / "report.json"

    def write(self, relative, text):
        path = self.checkout / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def scan(self, *args):
        done = subprocess.run(
            [self.gitleaks, *args, "--no-banner", "--log-level", "error", "--redact",
             "--config", ".gitleaks.toml", "--report-format", "json",
             "--report-path", str(self.report)],
            cwd=self.checkout, capture_output=True, text=True, timeout=120)
        self.assertIn(done.returncode, (0, 1), done.stderr)
        findings = json.loads(self.report.read_text(encoding="utf-8") or "[]")
        return done.returncode, sorted({finding["File"] for finding in findings})

    def test_relative_dir_scan_allows_root_fixtures(self):
        self.write("scripts/test_fixture.py", LISTED_FIXTURE)
        self.assertEqual(self.scan("dir", "."), (0, []))

    def test_relative_dir_scan_rejects_nested_fixtures(self):
        self.write("scripts/test_fixture.py", LISTED_FIXTURE)
        self.write("examples/scripts/test_aat.py", LISTED_FIXTURE)
        self.write("scripts/fixture.py", LISTED_FIXTURE)
        self.assertEqual(
            self.scan("dir", "."),
            (1, ["examples/scripts/test_aat.py", "scripts/fixture.py"]))

    def test_absolute_dir_scan_reports_every_fixture(self):
        self.write("scripts/test_fixture.py", LISTED_FIXTURE)
        self.write("examples/scripts/test_aat.py", LISTED_FIXTURE)
        root = str(self.checkout)
        self.assertEqual(
            self.scan("dir", root),
            (1, [root + "/examples/scripts/test_aat.py", root + "/scripts/test_fixture.py"]))

    def test_git_scan_allows_only_listed_root_fixtures(self):
        self.write("scripts/test_fixture.py", LISTED_FIXTURE)
        self.write("scripts/test_other.py", UNLISTED_FIXTURE)
        self.write("examples/scripts/test_aat.py", LISTED_FIXTURE)
        identity = ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid"]
        for command in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "fixtures"]):
            subprocess.run(["git", *identity, *command], cwd=self.checkout, check=True,
                           capture_output=True, timeout=60)
        self.assertEqual(
            self.scan("git", "--log-opts=-m --all --full-history", "."),
            (1, ["examples/scripts/test_aat.py", "scripts/test_other.py"]))

if __name__ == "__main__":
    unittest.main()
