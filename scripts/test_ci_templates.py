#!/usr/bin/env python3
"""Tests of the CI drop-in templates in templates/ci/ (docs/ci-templates.md).

Usage:
    python -m unittest scripts.test_ci_templates -v

The templates are read as text: no YAML or Groovy parser, no CI system and no
network. Every `aat` invocation is parsed with the real command-line parser,
and the inspect, verify and gate commands of the GitHub template are run on a
temporary git project whose `gradlew` is a stub. Standard library only.
"""

import argparse
import contextlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import aat  # noqa: E402

CI = ROOT / "templates" / "ci"
GITHUB = CI / "github-actions-aat-checks.yml"
GITLAB = CI / "gitlab-ci-aat-checks.yml"
JENKINS = CI / "Jenkinsfile.aat-checks"
TEMPLATES = (GITHUB, GITLAB, JENKINS)
DOC = ROOT / "docs" / "ci-templates.md"
REQUIRED_COMMANDS = ("inspect", "verify", "gate", "security-audit")
STAGES = ["inspect", "verify", "gate", "security-audit"]
PLACEHOLDER_SHA = "<toolkit-commit-sha>"
FAKE_SHA = "0123456789abcdef0123456789abcdef01234567"
# Text that would make a template depend on a stored secret or credential.
SECRET_REFERENCES = (
    re.compile(r"secrets\."),
    re.compile(r"\bcredentials\s*\("),
    re.compile(r"\bwithCredentials\b"),
    re.compile(r"\$CI_JOB_TOKEN\b"),
    re.compile(r"\bGITHUB_TOKEN\b"),
    re.compile(r"(?i)\b(password|passwd|api[_-]?key|access[_-]?token|private[_-]?key)\s*[:=]"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)
# Moving references: a latest tag, or a branch or tag in place of a commit.
MOVING_REFERENCES = (
    re.compile(r"[:@]latest\b"),
    re.compile(r"(?i)\bref:\s*(main|master|develop|beta|HEAD)\s*$", re.M),
    re.compile(r"--branch\b"),
)
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost.invalid",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost.invalid")
TASK = ":app:testDebugUnitTest"
RESULTS = "app/build/test-results/testDebugUnitTest"
GRADLEW = """#!/bin/sh
mkdir -p %(dir)s
printf '<testsuite name="s" tests="2"><testcase name="a"/><testcase name="b"/></testsuite>' > %(dir)s/TEST-s.xml
""" % {"dir": RESULTS}


def text(path):
    return path.read_text(encoding="utf-8")


def code_lines(path):
    """The lines of a template without its comments."""
    marker = "//" if path == JENKINS else "#"
    found = []
    for line in text(path).splitlines():
        if line.lstrip().startswith(marker):
            continue
        found.append(line)
    return found


def invocations(path):
    """The argv after `aat.py` of every invocation in a template, with shell
    redirections removed. Each invocation sits on one line."""
    found = []
    for line in code_lines(path):
        if "scripts/aat.py" not in line:
            continue
        tail = line.split("scripts/aat.py", 1)[1]
        tail = tail.lstrip('"').split(">", 1)[0]
        found.append(shlex.split(tail))
    return found


def substitute(argv, values):
    """argv with each shell variable replaced by the value in `values`."""
    def one(arg):
        return re.sub(r"\$\{?([A-Z_][A-Z0-9_]*)\}?",
                      lambda m: values.get(m.group(1), m.group(0)), arg)
    return [one(arg) for arg in argv]


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd)] + list(args), env=ENV,
                          capture_output=True, text=True, check=True).stdout


def has_git():
    try:
        subprocess.run(["git", "--version"], capture_output=True, check=True)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


class TemplatesExist(unittest.TestCase):
    def test_each_template_exists_and_is_not_empty(self):
        for path in TEMPLATES:
            with self.subTest(path=path.name):
                self.assertTrue(path.is_file(), path)
                self.assertTrue(text(path).strip())

    def test_text_is_plain(self):
        for path in TEMPLATES:
            with self.subTest(path=path.name):
                body = path.read_bytes()
                body.decode("ascii")
                self.assertNotIn(b"\r", body)
                self.assertNotIn(b"\t", body)
                self.assertTrue(body.endswith(b"\n"))
                for number, line in enumerate(body.splitlines(), 1):
                    self.assertEqual(line, line.rstrip(), "%s:%d" % (path.name, number))

    def test_nothing_else_in_the_directory(self):
        self.assertEqual(sorted(p.name for p in CI.iterdir()),
                         sorted(p.name for p in TEMPLATES))

    def test_documentation_names_each_template_and_placeholder(self):
        doc = text(DOC)
        for path in TEMPLATES:
            with self.subTest(path=path.name):
                self.assertIn("(../templates/ci/%s)" % path.name, doc)
        for placeholder in (PLACEHOLDER_SHA, "<android-ci-image>@sha256:<image-digest>"):
            self.assertIn(placeholder, doc)
        for command in REQUIRED_COMMANDS:
            self.assertIn("aat %s" % command, doc)

    def test_portable_text(self):
        for path in TEMPLATES + (DOC,):
            with self.subTest(path=path.name):
                body = text(path)
                self.assertNotRegex(body, r"(/home/|/Users/|[A-Za-z]:\\\\)")


class NoSecrets(unittest.TestCase):
    def test_no_secret_or_credential_is_referenced(self):
        for path in TEMPLATES:
            body = text(path)
            for pattern in SECRET_REFERENCES:
                with self.subTest(path=path.name, pattern=pattern.pattern):
                    self.assertIsNone(pattern.search(body))

    def test_the_security_audit_secret_scan_finds_nothing(self):
        import security_audit
        with tempfile.TemporaryDirectory() as tmp:
            for path in TEMPLATES:
                (Path(tmp) / path.name).write_text(text(path), encoding="utf-8")
            self.assertEqual(security_audit.secret_scan(tmp, env={}, allowlist={}), [])


class Pinned(unittest.TestCase):
    def test_no_latest_tag_or_moving_reference(self):
        for path in TEMPLATES:
            body = "\n".join(code_lines(path))
            for pattern in MOVING_REFERENCES:
                with self.subTest(path=path.name, pattern=pattern.pattern):
                    self.assertIsNone(pattern.search(body))

    def test_actions_are_pinned_to_a_commit(self):
        uses = re.findall(r"uses:\s*([^\s#]+)", text(GITHUB))
        self.assertTrue(uses)
        for use in uses:
            with self.subTest(use=use):
                self.assertRegex(use, r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")

    def test_action_pins_match_the_toolkit_workflows(self):
        known = set()
        for workflow in (ROOT / ".github" / "workflows").glob("*.yml"):
            known.update(re.findall(r"uses:\s*([^\s#]+)", text(workflow)))
        for use in re.findall(r"uses:\s*([^\s#]+)", text(GITHUB)):
            with self.subTest(use=use):
                self.assertIn(use, known)

    def test_images_are_pinned_by_digest(self):
        self.assertRegex(text(GITLAB), r'(?m)^image:\s*"[^"\s]+@sha256:[^"\s]+"\s*$')
        self.assertRegex(text(JENKINS), r"(?m)^\s+image\s+'[^'\s]+@sha256:[^'\s]+'\s*$")
        for path in (GITLAB, JENKINS):
            for line in code_lines(path):
                if re.match(r"\s*image\b", line):
                    with self.subTest(path=path.name, line=line):
                        self.assertIn("@sha256:", line)

    def test_toolkit_is_fetched_at_a_checked_full_commit(self):
        for path in TEMPLATES:
            with self.subTest(path=path.name):
                body = text(path)
                self.assertIn(PLACEHOLDER_SHA, body)
                self.assertIn("grep -Eqx '[0-9a-f]{40}'", body)
                self.assertRegex(body, r'rev-parse HEAD\)" = "\$AAT_TOOLKIT_SHA"')
        for path in (GITLAB, JENKINS):
            with self.subTest(path=path.name):
                self.assertIn('fetch --quiet --depth 1 "$AAT_TOOLKIT_URL" "$AAT_TOOLKIT_SHA"',
                              text(path))
        self.assertIn("ref: ${{ env.AAT_TOOLKIT_SHA }}", text(GITHUB))

    def test_sha_guard_accepts_only_a_full_commit(self):
        guard = r"""printf '%s\n' "$AAT_TOOLKIT_SHA" | grep -Eqx '[0-9a-f]{40}'"""
        for value, expected in ((FAKE_SHA, 0), (PLACEHOLDER_SHA, 1), ("main", 1),
                                (FAKE_SHA[:12], 1), (FAKE_SHA.upper(), 1), ("", 1)):
            with self.subTest(value=value):
                done = subprocess.run(["sh", "-c", guard], capture_output=True,
                                      env=dict(os.environ, AAT_TOOLKIT_SHA=value))
                self.assertEqual(done.returncode != 0, bool(expected))


class GitHubStructure(unittest.TestCase):
    def setUp(self):
        self.body = text(GITHUB)

    def test_top_level_keys(self):
        keys = re.findall(r"(?m)^([A-Za-z_][\w-]*):", self.body)
        self.assertEqual(keys, ["name", "on", "permissions", "env", "jobs"])

    def test_permissions_are_contents_read(self):
        self.assertRegex(self.body, r"(?m)^permissions:\s*\n\s+contents:\s*read\s*$")
        self.assertEqual(self.body.count("permissions:"), 1)
        self.assertNotRegex(self.body, r"\bwrite\b")

    def test_checkouts_keep_no_token(self):
        checkouts = self.body.count("uses: actions/checkout@")
        self.assertEqual(checkouts, 2)
        self.assertEqual(self.body.count("persist-credentials: false"), checkouts)

    def test_job_has_a_time_limit(self):
        self.assertRegex(self.body, r"(?m)^\s+timeout-minutes:\s*\d+\s*$")

    def test_passes_the_toolkit_workflow_rules(self):
        # The rules security_audit applies to .github/workflows/*.yml.
        import security_audit
        with tempfile.TemporaryDirectory() as tmp:
            workflows = Path(tmp) / ".github" / "workflows"
            workflows.mkdir(parents=True)
            (workflows / "aat-checks.yml").write_text(self.body, encoding="utf-8")
            problems = security_audit.privacy_problems(tmp, manifest={"components": []})
        self.assertEqual(problems, [])

    def test_step_lines_are_consistently_indented(self):
        for number, line in enumerate(self.body.splitlines(), 1):
            if line.strip():
                indent = len(line) - len(line.lstrip(" "))
                self.assertEqual(indent % 2, 0, "line %d" % number)


class GitLabStructure(unittest.TestCase):
    def setUp(self):
        self.body = text(GITLAB)

    def jobs(self):
        """Top-level job name -> its block of text."""
        blocks = re.split(r"(?m)^(?=[A-Za-z.][\w.-]*:)", self.body)
        found = {}
        for block in blocks:
            match = re.match(r"([A-Za-z.][\w.-]*):", block)
            if match:
                found[match.group(1)] = block
        return found

    def test_stages_in_order(self):
        block = self.jobs()["stages"]
        self.assertEqual(re.findall(r"(?m)^\s+-\s+(\S+)\s*$", block), STAGES)

    def test_one_job_per_stage(self):
        jobs = {name: block for name, block in self.jobs().items()
                if name.startswith("aat-")}
        stages = [re.search(r"(?m)^\s+stage:\s*(\S+)", block).group(1)
                  for block in jobs.values()]
        self.assertEqual(sorted(stages), sorted(STAGES))
        for name, block in jobs.items():
            with self.subTest(job=name):
                self.assertIn("extends: .aat-toolkit", block)
                self.assertIn("script:", block)

    def test_verify_job_unpacks_no_artifact(self):
        self.assertRegex(self.jobs()["aat-verify"], r"(?m)^\s+dependencies:\s*\[\]\s*$")

    def test_gate_job_reads_the_verify_artifact(self):
        self.assertRegex(self.jobs()["aat-gate"],
                         r"(?m)^\s+dependencies:\s*\n\s+-\s+aat-verify\s*$")

    def test_toolkit_lives_outside_the_project(self):
        self.assertRegex(self.body, r'(?m)^\s+AAT_TOOLKIT_DIR:\s*"/tmp/[\w-]+"\s*$')

    def test_template_has_a_time_limit(self):
        self.assertRegex(self.jobs()[".aat-toolkit"], r"(?m)^\s+timeout:\s*\d+ minutes\s*$")

    def test_indentation_is_even(self):
        for number, line in enumerate(self.body.splitlines(), 1):
            if line.strip():
                indent = len(line) - len(line.lstrip(" "))
                self.assertEqual(indent % 2, 0, "line %d" % number)


class JenkinsStructure(unittest.TestCase):
    def setUp(self):
        self.body = text(JENKINS)

    def test_braces_and_parentheses_balance(self):
        code = "\n".join(code_lines(JENKINS))
        for opening, closing in ("{}", "()", "[]"):
            with self.subTest(pair=opening + closing):
                depth = 0
                for char in code:
                    depth += (char == opening) - (char == closing)
                    self.assertGreaterEqual(depth, 0)
                self.assertEqual(depth, 0)

    def test_triple_quoted_strings_close(self):
        self.assertEqual(self.body.count("'''") % 2, 0)
        self.assertNotIn('"""', self.body)

    def test_declarative_sections(self):
        code = "\n".join(code_lines(JENKINS))
        self.assertTrue(code.lstrip().startswith("pipeline {"))
        for section in ("agent {", "options {", "environment {", "stages {", "post {"):
            with self.subTest(section=section):
                self.assertIn(section, code)
        self.assertRegex(code, r"timeout\(time: \d+, unit: 'MINUTES'\)")

    def test_stages_in_order(self):
        names = re.findall(r"stage\('([\w-]+)'\)", self.body)
        self.assertEqual(names, ["toolkit"] + STAGES)

    def test_shell_steps_are_not_interpolated_by_groovy(self):
        self.assertNotRegex(self.body, r'\bsh\s+"')
        self.assertEqual(len(re.findall(r"\bsh\s+'''", self.body)),
                         len(re.findall(r"\bsh\b", self.body)))

    def test_toolkit_lives_outside_the_workspace(self):
        self.assertIn('AAT_TOOLKIT_DIR="$WORKSPACE_TMP/aat-toolkit"', self.body)


class Commands(unittest.TestCase):
    def parse(self, argv):
        parser = aat.build_parser()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                return parser.parse_args(argv)
            except SystemExit:
                self.fail("aat %s: %s" % (" ".join(argv), err.getvalue().strip()))

    def test_every_template_runs_the_four_checks(self):
        for path in TEMPLATES:
            with self.subTest(path=path.name):
                commands = [argv[0] for argv in invocations(path)]
                self.assertEqual(sorted(set(commands)), sorted(REQUIRED_COMMANDS))
                order = [c for i, c in enumerate(commands) if c not in commands[:i]]
                self.assertEqual(order, STAGES)

    def test_every_invocation_parses(self):
        values = {name: "x" for name in ("RUNNER_TEMP", "WORKSPACE", "WORKSPACE_TMP",
                                         "CI_PROJECT_DIR", "AAT_TOOLKIT_DIR")}
        values.update(REVISION=FAKE_SHA, AAT_GRADLE_TASK=TASK, AAT_CRITERION="unit-tests")
        for path in TEMPLATES:
            for argv in invocations(path):
                with self.subTest(path=path.name, command=argv[0]):
                    args = self.parse(substitute(argv, values))
                    self.assertEqual(args.command, argv[0])
                    self.assertIn("--root", argv)
                    if argv[0] in ("verify", "gate"):
                        self.assertEqual(args.revision, FAKE_SHA)

    def test_task_and_criterion_defaults_are_accepted(self):
        import verifier
        for path in TEMPLATES:
            body = text(path)
            with self.subTest(path=path.name):
                task = re.search(r"AAT_GRADLE_TASK\s*[:=]\s*[\"']([^\"']+)[\"']", body).group(1)
                criterion = re.search(r"AAT_CRITERION\s*[:=]\s*[\"']?([\w.-]+)", body).group(1)
                self.assertTrue(verifier.task_allowed(task), task)
                self.assertRegex(criterion, aat.IDENT)

    def test_verify_writes_evidence_and_gate_reads_it(self):
        for path in TEMPLATES:
            argvs = {argv[0]: argv for argv in invocations(path)}
            with self.subTest(path=path.name):
                verify = argvs["verify"]
                gate = argvs["gate"]
                out = verify[verify.index("--out") + 1]
                self.assertEqual(gate[gate.index("--evidence") + 1], out)
                self.assertEqual(verify[verify.index("--root") + 1],
                                 gate[gate.index("--root") + 1])
                self.assertNotIn("--allow-dirty", verify)

    def test_security_audit_targets_the_toolkit_copy(self):
        expected = {GITHUB: "aat-toolkit", GITLAB: "$AAT_TOOLKIT_DIR",
                    JENKINS: "$WORKSPACE_TMP/aat-toolkit"}
        for path in TEMPLATES:
            argv = [a for a in invocations(path) if a[0] == "security-audit"][0]
            with self.subTest(path=path.name):
                self.assertEqual(argv[argv.index("--root") + 1], expected[path])
                self.assertNotIn("--write-manifests", argv)


@unittest.skipUnless(os.name == "posix" and has_git(),
                     "needs git and a POSIX shell for the stub gradlew")
class GitHubCommandsRun(unittest.TestCase):
    """The inspect, verify and gate lines of the GitHub template, run on a
    temporary project laid out as the workflow lays out its checkout."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.app = self.tmp / "app"
        files = {"settings.gradle.kts": "include(\":app\")\n",
                 "app/src/main/Feature.kt": "val x = 1\n", ".gitignore": "build/\n",
                 "gradlew": GRADLEW}
        for name, value in files.items():
            path = self.app / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value, encoding="utf-8")
        (self.app / "gradlew").chmod(0o755)
        git(self.app, "init", "-q")
        git(self.app, "add", "-A")
        git(self.app, "commit", "-q", "-m", "base")
        self.revision = git(self.app, "rev-parse", "HEAD").strip()
        self.runner_temp = self.tmp / "runner-temp"
        (self.runner_temp / "aat-out").mkdir(parents=True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)

    def run_aat(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = aat.main(argv)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_inspect_verify_and_gate_pass(self):
        values = {"RUNNER_TEMP": str(self.runner_temp), "REVISION": self.revision,
                  "AAT_GRADLE_TASK": TASK, "AAT_CRITERION": "unit-tests"}
        ran = []
        for argv in invocations(GITHUB):
            if argv[0] == "security-audit":
                continue
            argv = substitute(argv, values)
            code, out, err = self.run_aat(argv)
            ran.append(argv[0])
            self.assertEqual(code, 0, (argv, out, err))
        self.assertEqual(ran, ["inspect", "inspect", "verify", "gate"])
        evidence = json.loads((self.runner_temp / "aat-out" / "evidence.json")
                              .read_text(encoding="utf-8"))
        self.assertEqual(evidence["revision"], self.revision)
        self.assertEqual(evidence["executedTests"], 2)
        self.assertEqual(git(self.app, "status", "--porcelain", "--untracked-files=no"), "")

    def test_gate_rejects_another_revision(self):
        values = {"RUNNER_TEMP": str(self.runner_temp), "REVISION": self.revision,
                  "AAT_GRADLE_TASK": TASK, "AAT_CRITERION": "unit-tests"}
        argvs = {argv[0]: substitute(argv, values) for argv in invocations(GITHUB)}
        self.assertEqual(self.run_aat(argvs["verify"])[0], 0)
        gate = substitute([a for a in invocations(GITHUB) if a[0] == "gate"][0],
                          dict(values, REVISION=FAKE_SHA))
        self.assertEqual(self.run_aat(gate)[0], 1)


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_known_args()
    unittest.main()
