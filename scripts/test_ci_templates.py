#!/usr/bin/env python3
"""Tests of the CI drop-in templates in templates/ci/ (docs/ci-templates.md).

Usage:
    python -m unittest scripts.test_ci_templates -v

The templates are read as text with a small reader for the subset of YAML
they use; no YAML or Groovy library, no CI system and no network. Every `aat`
invocation is parsed with the real command-line parser. The shell commands of
each template are extracted and run in order, as its CI system would run them,
on a temporary git project whose `gradlew` is a stub and against a local git
copy of the toolkit in place of the network fetch. Standard library only.
Each provider's own linter is used only when it is already installed, and the
two that send the template to a server only when AAT_CI_PROVIDER_LINT=1 is
set; nothing is downloaded.
"""

import argparse
import contextlib
import io
import json
import os
import re
import shlex
import shutil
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
        tail = re.split(r"\s(?:>|\|\||&&|;)", tail.lstrip('"'), maxsplit=1)[0]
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


class MiniYaml:
    """A reader for the YAML subset the templates use: block mappings and
    sequences, `|` block scalars, `[a, b]` flow sequences, quoted and plain
    scalars and comments. Every scalar is returned as a string."""

    KEY = re.compile(r"""^([^\s:"'#-][^:]*|"[^"]*"):(?:\s+(.*))?$""")

    def __init__(self, body):
        self.lines = body.splitlines()
        self.i = 0

    @classmethod
    def load(cls, body):
        reader = cls(body)
        reader.skip()
        if reader.i >= len(reader.lines):
            return {}
        node = reader.node(reader.indent())
        reader.skip()
        if reader.i < len(reader.lines):
            raise ValueError("unparsed line %d: %r" % (reader.i + 1, reader.lines[reader.i]))
        return node

    def skip(self):
        while self.i < len(self.lines):
            stripped = self.lines[self.i].strip()
            if stripped and not stripped.startswith("#"):
                return
            self.i += 1

    def indent(self):
        line = self.lines[self.i]
        return len(line) - len(line.lstrip(" "))

    def content(self):
        return self.lines[self.i].strip()

    def at(self, indent):
        self.skip()
        return self.i < len(self.lines) and self.indent() == indent

    def node(self, indent):
        if self.content() == "-" or self.content().startswith("- "):
            return self.sequence(indent)
        return self.mapping(indent)

    def mapping(self, indent):
        found = {}
        while self.at(indent) and not self.content().startswith("- "):
            match = self.KEY.match(self.content())
            if not match:
                raise ValueError("line %d: %r" % (self.i + 1, self.lines[self.i]))
            key = match.group(1).strip('"')
            self.i += 1
            found[key] = self.value(match.group(2) or "", indent)
        return found

    def sequence(self, indent):
        found = []
        while self.at(indent) and self.content().startswith("- "):
            rest = self.content()[2:].strip()
            if self.KEY.match(rest) and not rest.startswith(("'", '"')):
                # The item is a mapping that starts on the dash line.
                self.lines[self.i] = " " * (indent + 2) + rest
                found.append(self.mapping(indent + 2))
            else:
                self.i += 1
                found.append(self.value(rest, indent))
        return found

    def value(self, rest, indent):
        if rest == "|":
            return self.block(indent)
        if rest == "":
            self.skip()
            if self.i < len(self.lines):
                deeper = self.indent()
                if deeper > indent or (deeper == indent and self.content().startswith("- ")):
                    return self.node(deeper)
            return None
        return self.scalar(rest)

    def block(self, indent):
        found = []
        while self.i < len(self.lines):
            line = self.lines[self.i]
            if line.strip() and len(line) - len(line.lstrip(" ")) <= indent:
                break
            found.append(line)
            self.i += 1
        while found and not found[-1].strip():
            found.pop()
        margin = min(len(x) - len(x.lstrip(" ")) for x in found if x.strip())
        return "\n".join(x[margin:] for x in found) + "\n"

    @staticmethod
    def scalar(rest):
        if rest.startswith('"'):
            end = rest.index('"', 1)
            return rest[1:end]
        if rest.startswith("'"):
            end = rest.index("'", 1)
            return rest[1:end]
        rest = re.sub(r"\s+#.*$", "", rest).strip()
        if rest.startswith("[") and rest.endswith("]"):
            return [MiniYaml.scalar(x.strip()) for x in rest[1:-1].split(",") if x.strip()]
        return rest


def deep_merge(base, override):
    """GitLab's merge of configuration: mappings merge key by key, the
    override wins, and any other value, a sequence included, is replaced."""
    if not (isinstance(base, dict) and isinstance(override, dict)):
        return override
    merged = dict(base)
    for key, value in override.items():
        merged[key] = deep_merge(base[key], value) if key in base else value
    return merged


GITLAB_DEFAULT_STAGES = [".pre", "build", "test", "deploy", ".post"]
GITLAB_GLOBAL_KEYWORDS = ("default", "include", "stages", "variables", "workflow",
                          "image", "services", "cache", "before_script",
                          "after_script")


def gitlab_pipeline(consumer, template_body=None):
    """The configuration GitLab builds when `consumer` includes the template:
    (merged top level, resolved jobs by name)."""
    template = MiniYaml.load(template_body if template_body is not None else text(GITLAB))
    merged = deep_merge(template, {k: v for k, v in consumer.items() if k != "include"})
    jobs = {}
    for name, job in merged.items():
        if name in GITLAB_GLOBAL_KEYWORDS or name.startswith(".") or name == "include":
            continue
        resolved = job
        if "extends" in job:
            resolved = deep_merge(merged[job["extends"]], job)
        jobs[name] = resolved
    return merged, jobs


def doc_yaml_blocks():
    return [MiniYaml.load(block) for block in
            re.findall(r"```yaml\n(.*?)```", text(DOC), re.S)]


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
        self.assertRegex(text(GITLAB), r'(?m)^  image:\s*"[^"\s]+@sha256:[^"\s]+"\s*$')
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


# Files a consumer project already keeps in aat-out/, a directory name the
# templates used before. They are committed, and one is ignored, as test
# reports often are; the templates must never change, delete or publish them.
CONSUMER_AAT_OUT = {
    ".gitignore": "build/\naat-out/local/\n",
    "aat-out/sentinel.txt": "consumer report\n",
    "aat-out/inspect.json": '{"consumer": "inspect"}\n',
    "aat-out/evidence.json": '{"consumer": "evidence"}\n',
    "aat-out/build-7/inspect.json": '{"consumer": "build-7"}\n',
}
CONSUMER_IGNORED = ("aat-out/local/report.xml", "<testsuite/>\n")
EVIDENCE_DIR = "aat-toolkit-evidence"
# The GitLab jobs publish only the folder named after the pipeline id, which
# the simulated pipeline sets to GITLAB_PIPELINE_ID.
GITLAB_PIPELINE_ID = "4242"
GITLAB_RECORDS = EVIDENCE_DIR + "/pipeline-" + GITLAB_PIPELINE_ID
# What each job uploads: its records and the marker written after them.
GITLAB_DONE = GITLAB_RECORDS + "/.aat-toolkit-complete"
GITLAB_INSPECT_UPLOAD = [GITLAB_DONE, GITLAB_RECORDS + "/inspect.json"]
GITLAB_VERIFY_UPLOAD = [GITLAB_DONE, GITLAB_RECORDS + "/evidence.json"]


def add_ignored_consumer_file(project):
    name, value = CONSUMER_IGNORED
    (project / name).parent.mkdir(parents=True, exist_ok=True)
    (project / name).write_text(value, encoding="utf-8")


def consumer_files_unchanged(case, project):
    for name, value in CONSUMER_AAT_OUT.items():
        with case.subTest(kept=name):
            case.assertEqual((project / name).read_text(encoding="utf-8"), value)
    name, value = CONSUMER_IGNORED
    case.assertEqual((project / name).read_text(encoding="utf-8"), value)


class EvidenceDirectory(unittest.TestCase):
    """All three templates publish to the same toolkit-owned directory,
    aat-toolkit-evidence, and never to a general-purpose consumer path."""

    def test_each_template_publishes_only_the_toolkit_directory(self):
        steps = MiniYaml.load(text(GITHUB))["jobs"]["aat-checks"]["steps"]
        upload = steps[-1]
        self.assertTrue(upload["uses"].startswith("actions/upload-artifact@"))
        self.assertEqual(upload["with"]["path"], "${{ runner.temp }}/%s/" % EVIDENCE_DIR)
        self.assertEqual(upload["with"]["name"], EVIDENCE_DIR)
        jobs = gitlab_pipeline({})[1]
        for name in ("aat-inspect", "aat-verify"):
            with self.subTest(job=name):
                self.assertEqual(jobs[name]["artifacts"]["paths"],
                                 [EVIDENCE_DIR + "/pipeline-$CI_PIPELINE_ID/"])
        archives = re.findall(r'archiveArtifacts artifacts: "([^"]+)"', text(JENKINS))
        self.assertEqual(len(archives), 2)
        for pattern in archives:
            self.assertTrue(pattern.startswith(EVIDENCE_DIR + "/build-"), pattern)

    def test_no_template_writes_or_removes_aat_out(self):
        for path in TEMPLATES:
            with self.subTest(path=path.name):
                code = "\n".join(code_lines(path))
                self.assertIsNone(re.search(r"(?<![\w-])aat-out(?![\w-])", code))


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
        self.config = MiniYaml.load(self.body)
        self.jobs = gitlab_pipeline({})[1]

    def test_no_global_keyword(self):
        # A global array such as stages is replaced, not appended, when the
        # file is included, so the template sets none.
        self.assertEqual(sorted(self.config),
                         sorted([".aat-toolkit", "aat-inspect", "aat-verify", "aat-gate",
                                 "aat-security-audit"]))
        self.assertNotRegex(self.body, r"(?m)^(image|stages|variables|default):")

    def test_image_is_scoped_to_the_hidden_job(self):
        hidden = self.config[".aat-toolkit"]
        self.assertRegex(hidden["image"], r"^[^\s]+@sha256:[^\s]+$")
        for name, job in self.jobs.items():
            with self.subTest(job=name):
                self.assertEqual(job["image"], hidden["image"])
                self.assertEqual(job["extends"], ".aat-toolkit")
                self.assertIn("script", job)

    def test_jobs_run_in_order_through_needs(self):
        order, done = [], set()
        while len(order) < len(self.jobs):
            ready = [name for name, job in self.jobs.items() if name not in done
                     and all(n["job"] in done for n in job.get("needs") or [])]
            self.assertEqual(len(ready), 1, ready)
            order.append(ready[0])
            done.add(ready[0])
        self.assertEqual(order, ["aat-" + stage for stage in STAGES])
        self.assertEqual({job["stage"] for job in self.jobs.values()}, {"test"})

    def test_verify_job_unpacks_no_artifact(self):
        self.assertEqual(self.jobs["aat-verify"]["needs"],
                         [{"job": "aat-inspect", "artifacts": "false"}])
        self.assertNotIn("dependencies", self.jobs["aat-verify"])

    def test_gate_job_reads_the_verify_artifact(self):
        self.assertEqual(self.jobs["aat-gate"]["needs"],
                         [{"job": "aat-verify", "artifacts": "true"}])

    def test_audit_job_unpacks_no_artifact(self):
        self.assertEqual(self.jobs["aat-security-audit"]["needs"],
                         [{"job": "aat-gate", "artifacts": "false"}])

    def test_toolkit_lives_in_a_new_directory_per_job(self):
        before = "\n".join(self.config[".aat-toolkit"]["before_script"])
        self.assertIn('AAT_JOB_TMP="$(mktemp -d "${TMPDIR:-/tmp}/aat-$CI_JOB_ID.XXXXXXXXXX")"',
                      before)
        self.assertIn('AAT_TOOLKIT_DIR="$AAT_JOB_TMP/toolkit"', before)
        # No fixed directory: /tmp appears only as the TMPDIR fallback.
        self.assertNotIn("/tmp", self.body.replace("${TMPDIR:-/tmp}", ""))
        self.assertNotIn("AAT_TOOLKIT_DIR", self.config[".aat-toolkit"]["variables"])

    def test_after_script_removes_only_this_jobs_directory(self):
        hidden = self.config[".aat-toolkit"]
        before = "\n".join(hidden["before_script"])
        self.assertIn('echo "created by gitlab-ci-aat-checks.yml for job $CI_JOB_ID" > '
                      '"$AAT_JOB_TMP/.aat-toolkit-owned"', before)
        self.assertEqual(len(hidden["after_script"]), 1)
        after = [line.strip() for line in hidden["after_script"][0].splitlines()]
        # One removal, of one directory that passed the ownership check, and
        # never a glob handed to rm.
        removals = [line for line in after if line.startswith(("rm ", "rmdir "))]
        self.assertEqual(removals, ['rm -rf -- "$aat_dir"'])
        self.assertEqual(after[after.index(removals[0]) - 1], 'if [ "$aat_owned" = yes ]; then')
        self.assertIn('[ "$aat_line" = "created by gitlab-ci-aat-checks.yml for job $CI_JOB_ID" ]',
                      hidden["after_script"][0])
        self.assertIn('[ ! -L "$aat_dir" ]', hidden["after_script"][0])
        for name, job in self.jobs.items():
            with self.subTest(job=name):
                self.assertEqual(job["after_script"], hidden["after_script"])

    def test_template_has_a_time_limit(self):
        self.assertRegex(self.config[".aat-toolkit"]["timeout"], r"^\d+ minutes$")

    def test_indentation_is_even(self):
        for number, line in enumerate(self.body.splitlines(), 1):
            if line.strip():
                indent = len(line) - len(line.lstrip(" "))
                self.assertEqual(indent % 2, 0, "line %d" % number)


class GitLabInclude(unittest.TestCase):
    """The template included in a pipeline, merged as GitLab merges an
    included file: mappings key by key, arrays replaced."""

    CONSUMER = {
        "stages": ["build", "test", "deploy"],
        "image": "<project-image>@sha256:<digest>",
        "variables": {"PROJECT_FLAG": "1"},
        "include": [{"local": "ci/aat-checks.yml"}],
        "build-app": {"stage": "build", "script": ["./gradlew assembleDebug"]},
        "deploy-app": {"stage": "deploy", "script": ["./deploy.sh"]},
    }

    def check(self, consumer):
        merged, jobs = gitlab_pipeline(consumer)
        stages = merged.get("stages", GITLAB_DEFAULT_STAGES)
        for name, job in jobs.items():
            with self.subTest(job=name):
                self.assertIn(job.get("stage", "test"), stages)
        return merged, jobs

    def test_existing_build_and_deploy_stages_are_kept(self):
        merged, jobs = self.check(self.CONSUMER)
        self.assertEqual(merged["stages"], ["build", "test", "deploy"])
        self.assertEqual(merged["image"], self.CONSUMER["image"])
        self.assertEqual(merged["variables"], {"PROJECT_FLAG": "1"})
        self.assertEqual(sorted(jobs), sorted(["build-app", "deploy-app", "aat-inspect",
                                               "aat-verify", "aat-gate",
                                               "aat-security-audit"]))
        self.assertNotIn("image", jobs["build-app"])
        self.assertRegex(jobs["aat-verify"]["image"], r"@sha256:")
        self.assertEqual(jobs["aat-verify"]["variables"]["AAT_GRADLE_TASK"], TASK)

    def test_a_global_stages_array_would_drop_the_project_stages(self):
        # The failure the template avoids: GitLab replaces the array.
        template = text(GITLAB) + "\nstages:\n  - inspect\n  - verify\n"
        merged, _ = gitlab_pipeline({"build-app": {"stage": "build", "script": ["x"]}},
                                    template_body=template)
        self.assertNotIn("build", merged["stages"])

    def test_documented_examples_merge(self):
        blocks = doc_yaml_blocks()
        self.assertEqual(len(blocks), 2)
        standalone, existing = blocks
        self.assertEqual(standalone, {"include": [{"local": "ci/aat-checks.yml"}]})
        self.check(standalone)
        merged, jobs = self.check(existing)
        self.assertEqual(merged["stages"], ["build", "checks", "deploy"])
        for name in ("aat-" + stage for stage in STAGES):
            with self.subTest(job=name):
                self.assertEqual(jobs[name]["stage"], "checks")
                self.assertEqual(jobs[name]["variables"]["AAT_TOOLKIT_SHA"], PLACEHOLDER_SHA)
                self.assertEqual(jobs[name]["variables"]["AAT_CRITERION"], "unit-tests")
        self.assertEqual(jobs["build-app"]["stage"], "build")
        self.assertEqual(jobs["deploy-app"]["stage"], "deploy")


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
        # Only the pipeline variable that gates archiving comes before it.
        self.assertTrue(code.lstrip().startswith("def aatEvidenceCopied = false\n\npipeline {"))
        for section in ("agent {", "options {", "environment {", "stages {", "post {"):
            with self.subTest(section=section):
                self.assertIn(section, code)
        self.assertRegex(code, r"timeout\(time: \d+, unit: 'MINUTES'\)")
        options = re.search(r"options \{(.*?)\n    \}", code, re.S).group(1)
        for option in ("disableConcurrentBuilds()", "disableRestartFromStage()"):
            with self.subTest(option=option):
                self.assertIn(option, options)

    def test_evidence_is_per_build_and_removed_only_when_owned(self):
        toolkit = re.search(r"stage\('toolkit'\).*?'''(.*?)'''", self.body, re.S).group(1)
        lines = [line.strip() for line in toolkit.splitlines() if line.strip()]
        # In the workspace only the template's own records are removed, file
        # by file, after the ownership check; never a whole folder by glob and
        # never a consumer path such as aat-out. In WORKSPACE_TMP only a run
        # directory that aat_run_owned accepted is removed.
        self.assertNotIn('"$WORKSPACE/aat-out"', self.body)
        removals = [line for line in lines if line.startswith(("rm ", "rmdir "))]
        self.assertEqual(len(removals), 5, removals)
        self.assertLess(next(i for i, line in enumerate(lines) if "aat_foreign \"$entry\"" in line),
                        lines.index(removals[0]))
        stale = lines.index('rm -rf -- "$aat_stale"')
        self.assertEqual(lines[stale - 1],
                         'if aat_run_inside "$aat_stale" && aat_run_owned "$aat_stale"; then')
        for line in removals:
            with self.subTest(line=line):
                targets = [t for t in shlex.split(line)[1:] if not t.startswith("-")]
                for target in targets:
                    self.assertNotIn("*", target)
                    self.assertRegex(target, r"^\$aat_stale$|"
                                             r"^\$entry(/(inspect|evidence)\.json|/\$AAT_MARK|"
                                             r"/\$AAT_DONE)?$|"
                                             r"^\$AAT_EVIDENCE(/\$AAT_MARK)?$")
        cleanup = re.search(r"\n        cleanup \{.*?'''(.*?)'''", self.body, re.S).group(1)
        cleanup_lines = [line.strip() for line in cleanup.splitlines() if line.strip()]
        self.assertEqual([line for line in cleanup_lines if line.startswith(("rm ", "rmdir "))],
                         ['rm -rf -- "$AAT_RUN_DIR"'])
        self.assertEqual(cleanup_lines[cleanup_lines.index('rm -rf -- "$AAT_RUN_DIR"') - 1],
                         'if aat_run_inside "$AAT_RUN_DIR" && aat_run_owned "$AAT_RUN_DIR"; then')
        # Both steps use the same ownership check and the same check that the
        # directory's real parent is WORKSPACE_TMP.
        for name in ("aat_run_owned", "aat_run_inside"):
            with self.subTest(function=name):
                function = re.compile(name + r"\(\) \{.*?\n\s*\}\n", re.S)
                checks = [" ".join(m.group(0).split()) for m in function.finditer(self.body)]
                self.assertEqual(len(checks), 2)
                self.assertEqual(checks[0], checks[1])
        inside = re.search(r"aat_run_inside\(\) \{.*?\n\s*\}\n", self.body, re.S).group(0)
        self.assertIn('cd -P -- "${1%/*}"', inside)
        self.assertIn('cd -P -- "${WORKSPACE_TMP:-}"', inside)
        self.assertNotIn('cd -P -- "$1"', inside)
        # No other removal anywhere in the template.
        every = [line.strip() for line in code_lines(JENKINS)
                 if re.match(r"\s*(rm|rmdir)\s", line)]
        self.assertEqual(len(every), 6, every)
        # Only the two records of this build are archived, and only after
        # post always set aatEvidenceCopied, which nothing else sets.
        records = ("aat-toolkit-evidence/build-${env.BUILD_NUMBER}/inspect.json, "
                   "aat-toolkit-evidence/build-${env.BUILD_NUMBER}/evidence.json")
        archives = re.findall(r'archiveArtifacts artifacts: "([^"]+)", allowEmptyArchive: (\w+)'
                              r', followSymlinks: false', self.body)
        self.assertEqual(archives, [(records, "false"), (records, "true")])
        post = self.body[self.body.index("\n    post {"):]
        always = post[:post.index("\n        success {")]
        self.assertEqual(re.findall(r"aatEvidenceCopied = .*", self.body),
                         ["aatEvidenceCopied = false", "aatEvidenceCopied = aatCopy == 0"])
        self.assertIn("aatEvidenceCopied = aatCopy == 0", always)
        self.assertNotIn("AAT_EVIDENCE_COPIED", self.body)
        success = post[post.index("\n        success {"):post.index("\n        unsuccessful {")]
        unsuccessful = post[post.index("\n        unsuccessful {"):post.index("\n        cleanup {")]
        # Both archives also need the .aat-toolkit-complete marker that only
        # always writes, after the folder was created and filled; the two
        # checks are the same and need aatEvidenceCopied first.
        marker = re.compile(r"def aatComplete = aatEvidenceCopied && "
                            r"sh\(returnStatus: true, script: '''(.*?)'''\) == 0", re.S)
        checks = [marker.search(success), marker.search(unsuccessful)]
        self.assertTrue(all(checks))
        self.assertEqual(checks[0].group(1), checks[1].group(1))
        self.assertIn('[ "$aat_line" = "complete: build $BUILD_NUMBER of job $JOB_NAME" ]',
                      checks[0].group(1))
        self.assertIn('[ ! -L "$AAT_BUILD/.aat-toolkit-complete" ]', checks[0].group(1))
        self.assertEqual(always.count(".aat-toolkit-complete"), 2)
        self.assertLess(always.index('aat_copied=yes; fi'),
                        always.index('> "$AAT_BUILD/.aat-toolkit-complete"'))
        self.assertLess(success.index("def aatComplete"), success.index("if (!aatComplete) {"))
        self.assertLess(success.index("if (!aatComplete) {"), success.index("archiveArtifacts"))
        self.assertRegex(unsuccessful, r"if \(aatComplete\) \{\s*archiveArtifacts ")
        self.assertIn("set -eu", always)
        for line in code_lines(JENKINS):
            if "scripts/aat.py" in line and ("--out" in line or "> " in line):
                with self.subTest(line=line.strip()):
                    self.assertIn('"$AAT_RUN_DIR/out/', line)

    def test_stages_in_order(self):
        names = re.findall(r"stage\('([\w-]+)'\)", self.body)
        self.assertEqual(names, ["toolkit"] + STAGES)

    def test_shell_steps_are_not_interpolated_by_groovy(self):
        self.assertNotRegex(self.body, r'\bsh\s+"')
        self.assertEqual(len(re.findall(r"\bsh\s+'''", self.body))
                         + len(re.findall(r"\bsh\(returnStatus: true, script: '''", self.body))
                         + len(re.findall(r"\bsh\(returnStdout: true, script: '''", self.body)),
                         len(re.findall(r"\bsh\b", self.body)))

    def test_toolkit_lives_in_a_new_run_directory_outside_the_workspace(self):
        self.assertIn('AAT_RUN_DIR="$(mktemp -d "$WORKSPACE_TMP/aat-toolkit-run.$aat_tag.XXXXXXXXXX")"',
                      self.body)
        self.assertIn("printf '%s' \"$BUILD_TAG\" | tr -c 'A-Za-z0-9._-' '_'", self.body)
        self.assertIn('AAT_TOOLKIT_DIR="$AAT_RUN_DIR/toolkit"', self.body)
        self.assertNotIn('"$WORKSPACE_TMP/aat-toolkit"', self.body)
        self.assertNotIn("aat-toolkit-out", self.body)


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
                                         "CI_PROJECT_DIR", "AAT_TOOLKIT_DIR", "AAT_OUT",
                                         "AAT_RUN_DIR",
                                         "BUILD_NUMBER")}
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
                if path == GITLAB:
                    # Written outside the checkout, then copied into the
                    # aat-toolkit-evidence artifact that the gate job unpacks.
                    self.assertEqual(out, "$AAT_OUT/evidence.json")
                    out = "aat-toolkit-evidence/pipeline-$CI_PIPELINE_ID/evidence.json"
                self.assertEqual(gate[gate.index("--evidence") + 1], out)
                self.assertEqual(verify[verify.index("--root") + 1],
                                 gate[gate.index("--root") + 1])
                self.assertNotIn("--allow-dirty", verify)

    def test_security_audit_targets_the_toolkit_copy(self):
        expected = {GITHUB: "aat-toolkit", GITLAB: "$AAT_TOOLKIT_DIR",
                    JENKINS: "$AAT_RUN_DIR/toolkit"}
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
        (self.runner_temp / "aat-toolkit-evidence").mkdir(parents=True)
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
        evidence = json.loads((self.runner_temp / "aat-toolkit-evidence" / "evidence.json")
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


STUB_GRADLEW = GRADLEW + """%(extra)s
"""
_TOOLKIT = {}


def toolkit_repository():
    """A local git repository with the toolkit's tracked files as they are in
    the working tree, committed once: (file URL, commit). It stands in for
    the network fetch of the pinned toolkit commit."""
    if not _TOOLKIT:
        tmp = tempfile.TemporaryDirectory()
        _TOOLKIT["tmp"] = tmp
        repo = Path(tmp.name) / "toolkit.git"
        repo.mkdir()
        listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], env=ENV,
                                capture_output=True, check=True).stdout
        for name in filter(None, listed.decode("utf-8").split("\0")):
            source = ROOT / name
            if source.is_file() and not source.is_symlink():
                target = repo / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
        git(repo, "init", "-q")
        git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "toolkit")
        _TOOLKIT["url"] = repo.as_uri()
        _TOOLKIT["sha"] = git(repo, "rev-parse", "HEAD").strip()
        _TOOLKIT["path"] = repo
    return _TOOLKIT["url"], _TOOLKIT["sha"]


def tearDownModule():
    if "tmp" in _TOOLKIT:
        _TOOLKIT.pop("tmp").cleanup()
        _TOOLKIT.clear()


def jenkins_shell(block):
    """The shell text of a Groovy ''' string: Groovy turns \\\\ into \\."""
    return block.replace("\\\\", "\\")


@unittest.skipUnless(os.name == "posix" and has_git() and shutil.which("sh")
                     and shutil.which("bash") and (ROOT / ".git").exists(),
                     "needs git, sh, bash and a git checkout of the toolkit")
class Link:
    """A committed symbolic link to `target`, for PipelineRun.make_project."""

    def __init__(self, target):
        self.target = target


class PipelineRun(unittest.TestCase):
    """Base of the end-to-end runs: a temporary Android-like project whose
    `gradlew` is a stub, `python` and `python3` on PATH and a local toolkit
    repository in place of the network."""

    maxDiff = None

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.url, self.sha = toolkit_repository()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name in ("python", "python3"):
            shim = self.bin / name
            shim.write_text('#!/bin/sh\nexec "%s" "$@"\n' % sys.executable, encoding="utf-8")
            shim.chmod(0o755)
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("AAT_", "GITHUB_", "CI_", "RUNNER_", "WORKSPACE",
                                           "BUILD_", "PYTHON"))}
        self.env.update(ENV)
        self.env["PATH"] = str(self.bin) + os.pathsep + os.environ.get("PATH", "")
        self.env["HOME"] = str(self.tmp / "home")
        (self.tmp / "home").mkdir()

    def make_project(self, path, gradlew_extra="", committed=None):
        files = {"settings.gradle.kts": "include(\":app\")\n",
                 "app/src/main/Feature.kt": "val x = 1\n", ".gitignore": "build/\n",
                 "gradlew": STUB_GRADLEW % {"extra": gradlew_extra}}
        files.update(committed or {})
        for name, value in files.items():
            target = path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(value, Link):
                target.symlink_to(value.target)
            else:
                target.write_text(value, encoding="utf-8")
        (path / "gradlew").chmod(0o755)
        git(path, "init", "-q")
        git(path, "add", "-A")
        git(path, "commit", "-q", "-m", "base")
        return git(path, "rev-parse", "HEAD").strip()

    def shell(self, script, cwd, env, shell=("sh", "-e")):
        done = subprocess.run(list(shell) + ["-c", script], cwd=str(cwd), env=env,
                              capture_output=True, text=True, timeout=600)
        return done.returncode, done.stdout + done.stderr


class GitHubPipelineRun(PipelineRun):
    """Every step of the GitHub template in order, as the runner runs them:
    `run` steps with `bash -e -o pipefail`, the checkout steps as local
    clones, the setup steps as no-ops and the upload step as a check of
    `if-no-files-found`."""

    def run_pipeline(self, sha=None, gradlew_extra="", body=None, committed=None):
        workflow = MiniYaml.load(body if body is not None else text(GITHUB))
        steps = workflow["jobs"]["aat-checks"]["steps"]
        workspace = self.tmp / "workspace"
        workspace.mkdir()
        runner_temp = self.tmp / "runner-temp"
        runner_temp.mkdir()
        env = dict(self.env, **workflow["env"])
        env.update(AAT_TOOLKIT_SHA=sha or self.sha, RUNNER_TEMP=str(runner_temp),
                   GITHUB_WORKSPACE=str(workspace))
        failed, log, uploaded = False, [], None
        for step in steps:
            if failed and step.get("if") != "always()":
                continue
            label = step.get("name") or step.get("uses")
            code, out = 0, ""
            uses = step.get("uses", "")
            if "run" in step:
                code, out = self.shell(step["run"], workspace, env,
                                       shell=("bash", "--noprofile", "--norc", "-e", "-o",
                                              "pipefail"))
            elif uses.startswith("actions/checkout@"):
                target = workspace / step["with"]["path"]
                if "repository" in step["with"]:
                    self.assertEqual(step["with"]["ref"], "${{ env.AAT_TOOLKIT_SHA }}")
                    subprocess.run(["git", "clone", "-q", str(_TOOLKIT["path"]), str(target)],
                                   env=ENV, check=True, capture_output=True)
                    git(target, "checkout", "-q", "--detach", env["AAT_TOOLKIT_SHA"])
                else:
                    self.revision = self.make_project(target, gradlew_extra, committed)
                    if committed:
                        add_ignored_consumer_file(target)
            elif uses.startswith("actions/upload-artifact@"):
                path = Path(step["with"]["path"].replace("${{ runner.temp }}", str(runner_temp)))
                uploaded = sorted(p.name for p in path.glob("*")) if path.is_dir() else []
                if not uploaded and step["with"]["if-no-files-found"] == "error":
                    code, out = 1, "no files found"
            log.append((label, code, out))
            failed = failed or code != 0
        self.workspace, self.runner_temp = workspace, runner_temp
        return failed, log, uploaded

    def failed_step(self, log):
        return next(((label, code) for label, code, _ in log if code), None)

    def test_whole_pipeline_passes(self):
        failed, log, uploaded = self.run_pipeline()
        self.assertFalse(failed, log)
        self.assertEqual([label for label, _, _ in log],
                         [step.get("name") or step.get("uses") for step in
                          MiniYaml.load(text(GITHUB))["jobs"]["aat-checks"]["steps"]])
        self.assertEqual(uploaded, ["evidence.json", "inspect.json"])
        evidence = json.loads((self.runner_temp / "aat-toolkit-evidence" / "evidence.json")
                              .read_text(encoding="utf-8"))
        self.assertEqual(evidence["revision"], self.revision)
        self.assertEqual(evidence["executedTests"], 2)
        self.assertIn("security audit passed", dict((l, o) for l, _, o in log)["Security audit"])
        app = self.workspace / "app"
        self.assertEqual(git(app, "status", "--porcelain", "--untracked-files=no"), "")

    def test_consumer_aat_out_is_kept_and_not_uploaded(self):
        failed, log, uploaded = self.run_pipeline(committed=CONSUMER_AAT_OUT)
        self.assertFalse(failed, log)
        self.assertEqual(uploaded, ["evidence.json", "inspect.json"])
        consumer_files_unchanged(self, self.workspace / "app")
        self.assertEqual(git(self.workspace / "app", "status", "--porcelain"), "")

    def test_placeholder_sha_fails_first_and_uploads_nothing(self):
        failed, log, uploaded = self.run_pipeline(sha=PLACEHOLDER_SHA)
        self.assertTrue(failed)
        self.assertEqual(self.failed_step(log), ("Require a pinned toolkit commit", 2))
        self.assertEqual(uploaded, [])
        self.assertEqual(log[-1][:2], ("Upload aat evidence", 1))

    def test_failing_gradle_task_fails_verify_and_keeps_the_evidence(self):
        failed, log, uploaded = self.run_pipeline(gradlew_extra="exit 1")
        self.assertTrue(failed)
        self.assertEqual(self.failed_step(log)[0], "Verify")
        self.assertEqual(uploaded, ["evidence.json", "inspect.json"])

    def test_toolkit_changed_by_the_build_fails_before_gate(self):
        changes = {
            "modified": 'printf "\\n# changed\\n" >> ../aat-toolkit/scripts/verifier.py',
            "deleted": "rm ../aat-toolkit/SECURITY.md",
            "added": "touch ../aat-toolkit/scripts/sitecustomize.py",
            "ignored": "mkdir -p ../aat-toolkit/scripts/__pycache__ && "
                       "touch ../aat-toolkit/scripts/__pycache__/aat.cpython-311.pyc",
        }
        for kind, change in changes.items():
            with self.subTest(kind=kind):
                self.setUp()
                failed, log, _ = self.run_pipeline(gradlew_extra=change)
                self.assertTrue(failed)
                self.assertEqual(self.failed_step(log)[0], "Gate", log)
                ran = [label for label, _, _ in log]
                self.assertNotIn("Security audit", ran)
                gate_output = dict((l, o) for l, _, o in log)["Gate"]
                self.assertNotIn("gate accepted", gate_output)

    def test_toolkit_change_hidden_by_an_index_flag_fails_before_gate(self):
        change = ('printf "\\n# changed\\n" >> ../aat-toolkit/scripts/verifier.py && '
                  'git -C ../aat-toolkit update-index --%s scripts/verifier.py')
        for flag in ("assume-unchanged", "skip-worktree"):
            with self.subTest(flag=flag):
                self.setUp()
                failed, log, _ = self.run_pipeline(gradlew_extra=change % flag)
                self.assertTrue(failed)
                self.assertEqual(self.failed_step(log), ("Gate", 3), log)
                gate_output = dict((l, o) for l, _, o in log)["Gate"]
                self.assertIn("files git does not compare", gate_output)
                self.assertIn("scripts/verifier.py", gate_output)
                self.assertNotIn("gate accepted", gate_output)

    def test_index_flag_check_is_what_catches_the_hidden_change(self):
        # Without the ls-files check, diff and status miss the change and
        # the gate accepts the evidence.
        body = "\n".join(line for line in text(GITHUB).splitlines()
                         if "AAT_INDEX" not in line and "AAT_FLAGGED" not in line)
        self.assertNotEqual(body, text(GITHUB))
        failed, log, _ = self.run_pipeline(
            body=body, gradlew_extra='printf "\\n# changed\\n" >> '
            "../aat-toolkit/scripts/verifier.py && git -C ../aat-toolkit update-index "
            "--assume-unchanged scripts/verifier.py")
        codes = {label: code for label, code, _ in log}
        self.assertEqual(codes["Gate"], 0, log)
        self.assertIn("gate accepted", dict((l, o) for l, _, o in log)["Gate"])

    def test_missing_or_empty_inspect_record_fails_before_the_upload(self):
        changes = {"missing": 'rm "$RUNNER_TEMP/aat-toolkit-evidence/inspect.json"',
                   "empty": ': > "$RUNNER_TEMP/aat-toolkit-evidence/inspect.json"'}
        for kind, change in changes.items():
            with self.subTest(kind=kind):
                self.setUp()
                failed, log, uploaded = self.run_pipeline(gradlew_extra=change)
                self.assertTrue(failed)
                # The gate and the audit pass: only the evidence check fails.
                codes = {label: code for label, code, _ in log}
                self.assertEqual((codes["Gate"], codes["Security audit"]), (0, 0), log)
                self.assertEqual(self.failed_step(log), ("Require complete evidence", 4))
                self.assertIn("inspect.json is missing or empty",
                              dict((l, o) for l, _, o in log)["Require complete evidence"])
                # The upload still runs, so what there is stays available.
                self.assertEqual(log[-1][:2], ("Upload aat evidence", 0))
                self.assertEqual(uploaded, ["evidence.json", "inspect.json"]
                                 if kind == "empty" else ["evidence.json"])

    def test_evidence_check_runs_only_on_success_before_the_upload(self):
        steps = MiniYaml.load(text(GITHUB))["jobs"]["aat-checks"]["steps"]
        names = [step.get("name") or step.get("uses") for step in steps]
        check = steps[names.index("Require complete evidence")]
        self.assertNotIn("if", check)
        self.assertEqual(names.index("Require complete evidence") + 1,
                         names.index("Upload aat evidence"))
        self.assertIn('test -s "$RUNNER_TEMP/aat-toolkit-evidence/inspect.json"', check["run"])
        self.assertIn('test -s "$RUNNER_TEMP/aat-toolkit-evidence/evidence.json"', check["run"])
        self.assertEqual(steps[-1]["if"], "always()")


class GitLabPipelineRun(PipelineRun):
    """The jobs of the GitLab template in the order their needs give, as a
    shell executor runs them: each in a fresh shell with its before_script
    and script, then its after_script in another shell whose exit status
    does not change the job's, with its own CI_JOB_ID, a cleaned project
    directory, one TMPDIR shared by every job of the runner and the artifacts
    its needs unpack. `self.toolkits[job]` maps each toolkit copy in TMPDIR,
    just before the job's after_script ran, to the text of its aat.py."""

    def run_pipeline(self, sha=None, gradlew_extra="", consumer=None, committed=None,
                     prepare=None):
        _, jobs = gitlab_pipeline(consumer or {})
        project = self.tmp / "builds" / "project"
        self.revision = self.make_project(project, gradlew_extra, committed)
        runner_tmp = self.tmp / "runner-tmp"
        runner_tmp.mkdir()
        if prepare:
            prepare(runner_tmp)
        artifacts, results, order = {}, {}, []
        self.output, self.after, self.toolkits = {}, {}, {}
        pending = dict(jobs)
        while pending:
            name = next(n for n, job in pending.items()
                        if all(need["job"] in results for need in job.get("needs") or []))
            job = pending.pop(name)
            order.append(name)
            needs = job.get("needs") or []
            if any(results[need["job"]] != 0 for need in needs):
                results[name] = None
                continue
            subprocess.run(["git", "-C", str(project), "checkout", "-q", "-f", self.revision],
                           env=ENV, check=True, capture_output=True)
            subprocess.run(["git", "-C", str(project), "clean", "-q", "-ffdx"], env=ENV,
                           check=True)
            for need in needs:
                if need.get("artifacts", "true") == "true":
                    for relative, source in artifacts.get(need["job"], []):
                        (project / relative).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(source, project / relative)
            env = dict(self.env, **job.get("variables", {}))
            env.update(AAT_TOOLKIT_URL=self.url, AAT_TOOLKIT_SHA=sha or self.sha,
                       CI_PROJECT_DIR=str(project), TMPDIR=str(runner_tmp),
                       CI_JOB_ID=str(1000 + len(order)), CI_PIPELINE_ID=GITLAB_PIPELINE_ID)
            script = "\n".join(job.get("before_script", []) + job["script"])
            code, out = self.shell(script, project, env)
            results[name] = code
            self.output[name] = out
            self.toolkits[name] = {
                copy: (copy / "scripts" / "aat.py").read_text(encoding="utf-8")
                for copy in sorted(runner_tmp.glob("*/toolkit"))
                if not copy.parent.is_symlink() and (copy / "scripts" / "aat.py").is_file()}
            if job.get("after_script"):
                self.after[name] = self.shell("\n".join(job["after_script"]), project, env)
            kept = self.tmp / "artifacts" / name
            kept.mkdir(parents=True)
            artifacts[name] = []
            if "artifacts" in job and (code == 0 or job["artifacts"].get("when") == "always"):
                # Only what the job's artifacts:paths name, as GitLab uploads,
                # with the runner's expansion of the job's variables.
                for declared in job["artifacts"]["paths"]:
                    declared = re.sub(r"\$(\w+)", lambda v: env.get(v.group(1), ""), declared)
                    matched = [project / declared.rstrip("/")]
                    if matched[0].is_dir():
                        matched = sorted(p for p in matched[0].rglob("*") if p.is_file())
                    for source in (p for p in matched if p.is_file()):
                        relative = source.relative_to(project).as_posix()
                        target = kept / relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(source, target)
                        artifacts[name].append((relative, target))
        self.project, self.runner_tmp = project, runner_tmp
        return order, results, {n: sorted(r for r, _ in a) for n, a in artifacts.items()}

    def test_whole_pipeline_passes(self):
        order, results, artifacts = self.run_pipeline()
        self.assertEqual(order, ["aat-" + stage for stage in STAGES])
        self.assertEqual(results, dict.fromkeys(order, 0), self.output)
        self.assertEqual(artifacts["aat-inspect"], GITLAB_INSPECT_UPLOAD)
        self.assertEqual(artifacts["aat-verify"], GITLAB_VERIFY_UPLOAD)
        self.assertIn("gate accepted", self.output["aat-gate"])
        self.assertIn("security audit passed", self.output["aat-security-audit"])
        # One new toolkit copy per job, named after the job, never a shared
        # fixed directory, and each one is removed after its job.
        for number, name in enumerate(order):
            with self.subTest(job=name):
                copies = list(self.toolkits[name])
                self.assertEqual(len(copies), 1)
                self.assertTrue(copies[0].parent.name.startswith("aat-%d." % (1001 + number)))
                self.assertEqual(self.after[name][0], 0, self.after[name][1])
        self.assertEqual(list(self.runner_tmp.iterdir()), [])

    def test_after_script_keeps_matching_entries_it_did_not_create(self):
        # Entries in TMPDIR named like a job's directory, for the jobs this
        # pipeline runs: a consumer directory, one with another job's mark,
        # one with an extra file, a link to a directory laid out as the
        # template's, and a link to a file. Every one survives, and so does
        # what the links point to; the jobs' own directories are removed.
        outside = self.tmp / "consumer-run"
        (outside / "out").mkdir(parents=True)
        (outside / ".aat-toolkit-owned").write_text(
            "created by gitlab-ci-aat-checks.yml for job 1001\n", encoding="utf-8")
        (self.tmp / "consumer-file").write_text("consumer\n", encoding="utf-8")

        def prepare(runner_tmp):
            (runner_tmp / "aat-1001.consumer").mkdir()
            (runner_tmp / "aat-1001.consumer" / "data.txt").write_text("consumer\n",
                                                                       encoding="utf-8")
            for name, mark in (("aat-1002.other-job", "for job 9"),
                               ("aat-1003.extra-file", "for job 1003")):
                (runner_tmp / name / "out").mkdir(parents=True)
                (runner_tmp / name / ".aat-toolkit-owned").write_text(
                    "created by gitlab-ci-aat-checks.yml %s\n" % mark, encoding="utf-8")
            (runner_tmp / "aat-1003.extra-file" / "notes.txt").write_text("consumer\n",
                                                                          encoding="utf-8")
            (runner_tmp / "aat-1001.link").symlink_to(outside, target_is_directory=True)
            (runner_tmp / "aat-1004.file-link").symlink_to(self.tmp / "consumer-file")
            self.planted = JenkinsPipelineRun.snapshot(self, runner_tmp)

        target = JenkinsPipelineRun.snapshot(self, outside)
        order, results, _ = self.run_pipeline(prepare=prepare)
        self.assertEqual(results, dict.fromkeys(order, 0), self.output)
        self.assertEqual(JenkinsPipelineRun.snapshot(self, self.runner_tmp), self.planted)
        self.assertEqual(JenkinsPipelineRun.snapshot(self, outside), target)
        self.assertEqual((self.tmp / "consumer-file").read_text(encoding="utf-8"), "consumer\n")
        for name, job in (("aat-1001.consumer", "aat-inspect"), ("aat-1001.link", "aat-inspect"),
                          ("aat-1002.other-job", "aat-verify"),
                          ("aat-1003.extra-file", "aat-gate"),
                          ("aat-1004.file-link", "aat-security-audit")):
            with self.subTest(name=name):
                self.assertIn("%s was not created by this template" % name, self.after[job][1])

    def test_consumer_aat_out_is_kept_and_not_published(self):
        order, results, artifacts = self.run_pipeline(committed=CONSUMER_AAT_OUT)
        self.assertEqual(results, dict.fromkeys(order, 0), self.output)
        self.assertEqual(artifacts["aat-inspect"], GITLAB_INSPECT_UPLOAD)
        self.assertEqual(artifacts["aat-verify"], GITLAB_VERIFY_UPLOAD)
        self.assertEqual(artifacts["aat-gate"], [])
        for name, value in CONSUMER_AAT_OUT.items():
            with self.subTest(kept=name):
                self.assertEqual((self.project / name).read_text(encoding="utf-8"), value)
        # The published records are the template's, not the consumer's.
        kept = self.tmp / "artifacts" / "aat-verify" / GITLAB_RECORDS / "evidence.json"
        self.assertEqual(json.loads(kept.read_text(encoding="utf-8"))["revision"],
                         self.revision)

    def test_existing_toolkit_evidence_directory_is_not_overwritten(self):
        # aat-toolkit-evidence is reserved for the template. A checkout that
        # already has it fails the job instead of mixing records into it.
        committed = {EVIDENCE_DIR + "/notes.txt": "consumer\n"}
        order, results, artifacts = self.run_pipeline(committed=committed)
        self.assertNotEqual(results["aat-inspect"], 0)
        self.assertIn("File exists", self.output["aat-inspect"])
        self.assertEqual(artifacts["aat-inspect"], [])
        self.assertEqual((self.project / EVIDENCE_DIR / "notes.txt").read_text(
            encoding="utf-8"), "consumer\n")

    CONSUMER_EVIDENCE = {EVIDENCE_DIR + "/notes.txt": "consumer notes\n",
                         EVIDENCE_DIR + "/inspect.json": '{"consumer": "inspect"}\n',
                         EVIDENCE_DIR + "/evidence.json": '{"consumer": "evidence"}\n'}

    def assert_nothing_of_the_consumer_uploaded(self, artifacts):
        for job, paths in artifacts.items():
            for relative in paths:
                with self.subTest(job=job, path=relative):
                    self.assertNotIn(relative, self.CONSUMER_EVIDENCE)
                    body = (self.tmp / "artifacts" / job / relative).read_text(encoding="utf-8")
                    self.assertNotIn("consumer", body)
        for name, value in self.CONSUMER_EVIDENCE.items():
            with self.subTest(kept=name):
                self.assertEqual((self.project / name).read_text(encoding="utf-8"), value)

    def test_refused_evidence_directory_is_not_uploaded_by_inspect(self):
        # The checkout already has aat-toolkit-evidence with the consumer's
        # notes.txt, inspect.json and evidence.json. The inspect job fails and
        # uploads none of them: its artifacts are uploaded only on success.
        order, results, artifacts = self.run_pipeline(committed=self.CONSUMER_EVIDENCE)
        self.assertNotEqual(results["aat-inspect"], 0)
        self.assertEqual(artifacts["aat-inspect"], [])
        self.assert_nothing_of_the_consumer_uploaded(artifacts)

    def test_refused_evidence_directory_is_not_uploaded_by_verify(self):
        # The same checkout reaching the verify job, here because a project
        # replaced the inspect job's script: verify fails and uploads nothing.
        consumer = {"aat-inspect": {"script": ["true"]}}
        order, results, artifacts = self.run_pipeline(committed=self.CONSUMER_EVIDENCE,
                                                      consumer=consumer)
        self.assertEqual(results["aat-inspect"], 0)
        self.assertNotEqual(results["aat-verify"], 0)
        self.assertIn("File exists", self.output["aat-verify"])
        self.assertEqual(artifacts["aat-verify"], [])
        self.assertIsNone(results["aat-gate"])
        self.assert_nothing_of_the_consumer_uploaded(artifacts)

    # A consumer folder at the exact path the jobs publish, the real
    # aat-toolkit-evidence/pipeline-$CI_PIPELINE_ID, with a private file.
    CONSUMER_PRIVATE = '{"consumer": "private"}\n'
    FORGED_MARKER = "complete: pipeline %s\n" % GITLAB_PIPELINE_ID
    # The file a forged marker that is a symbolic link points at, in the
    # consumer folder, holding the exact marker text.
    MARKER_SOURCE = GITLAB_RECORDS + "/marker-source.txt"
    # The inspect job replaced by a no-op, so the checkout reaches verify.
    # Its artifacts name another path, so only the template's verify job can
    # upload anything from the published path.
    SKIP_INSPECT = {"aat-inspect": {"script": ["true"],
                                    "artifacts": {"paths": ["aat-skipped-inspect/"]}}}

    def consumer_folder(self, root, forged):
        """Shell that makes the consumer folder at the published path under
        root, with a private file and, when forged is "file", the exact
        marker text as a regular .aat-toolkit-complete or, when it is
        "symlink", that name as a link to a file holding the marker text."""
        folder = '"%s/pipeline-$CI_PIPELINE_ID"' % root
        lines = ["mkdir -p %s" % folder,
                 "printf '%%s\\n' '%s' > %s/private.json"
                 % (self.CONSUMER_PRIVATE.strip(), folder)]
        if forged == "file":
            lines.append("printf '%%s\\n' 'complete: pipeline %s' > %s/.aat-toolkit-complete"
                         % (GITLAB_PIPELINE_ID, folder))
        elif forged == "symlink":
            lines.append("printf '%%s\\n' 'complete: pipeline %s' > %s/marker-source.txt"
                         % (GITLAB_PIPELINE_ID, folder))
            lines.append("ln -s marker-source.txt %s/.aat-toolkit-complete" % folder)
        return " && ".join(lines)

    def consumer_files(self, forged):
        """The consumer files consumer_folder(forged) makes, relative path
        to text; a Link stands for the forged symbolic link."""
        private = {GITLAB_RECORDS + "/private.json": self.CONSUMER_PRIVATE}
        if forged == "file":
            private[GITLAB_DONE] = self.FORGED_MARKER
        elif forged == "symlink":
            private[self.MARKER_SOURCE] = self.FORGED_MARKER
            private[GITLAB_DONE] = Link("marker-source.txt")
        return private

    def assert_no_consumer_upload(self, artifacts, private):
        """No uploaded file is a consumer file, and each consumer file in
        `private` (relative path to text) is still in the checkout unchanged.
        A job that ran before the consumer folder existed may upload its own
        marker, whose path a forged marker shares; the callers assert that
        the jobs which met the folder uploaded nothing at all."""
        for job, paths in artifacts.items():
            for relative in paths:
                with self.subTest(job=job, path=relative):
                    if relative != GITLAB_DONE:
                        self.assertNotIn(relative, private)
                    self.assertNotEqual(relative, GITLAB_RECORDS + "/private.json")
                    body = (self.tmp / "artifacts" / job / relative).read_text(encoding="utf-8")
                    self.assertNotIn("consumer", body)
        for relative, value in private.items():
            with self.subTest(kept=relative):
                path = self.project / relative
                if isinstance(value, Link):
                    self.assertTrue(path.is_symlink())
                    self.assertEqual(os.readlink(path), value.target)
                else:
                    self.assertFalse(path.is_symlink())
                    self.assertEqual(path.read_text(encoding="utf-8"), value)
        # The consumer folder at the published path holds only its own
        # files: the template moved, copied or wrote nothing into it.
        if any(relative.startswith(GITLAB_RECORDS + "/") for relative in private):
            folder = self.project / GITLAB_RECORDS
            self.assertFalse(folder.is_symlink())
            self.assertEqual(sorted(p.name for p in folder.iterdir()),
                             sorted(relative[len(GITLAB_RECORDS) + 1:] for relative in private))
        for relative, value in CONSUMER_AAT_OUT.items():
            with self.subTest(kept=relative):
                self.assertEqual((self.project / relative).read_text(encoding="utf-8"), value)

    def injected(self, job, forged):
        """The job's script with the consumer folder made right after the
        template's own mkdir of aat-toolkit-evidence, as a process left
        running by the build could do before the rename."""
        jobs = gitlab_pipeline({})[1]
        make = self.consumer_folder(EVIDENCE_DIR, forged)
        own = re.compile(r"mkdir aat-toolkit-evidence(?![/\w-])")
        script = [own.sub(lambda m: m.group(0) + " && " + make, line, count=1)
                  for line in jobs[job]["script"]]
        self.assertNotEqual(script, jobs[job]["script"])
        return {job: {"script": script}}

    def test_consumer_folder_at_the_published_path_before_the_job_uploads_nothing(self):
        # Test 1: the checkout already has aat-toolkit-evidence/pipeline-<id>/
        # with a private file. Inspect, and verify when it is reached, fails
        # at its mkdir and uploads nothing, the private file included.
        private = self.consumer_files(False)
        for name, consumer in (("inspect", None), ("verify", self.SKIP_INSPECT)):
            with self.subTest(job=name):
                self.setUp()
                order, results, artifacts = self.run_pipeline(
                    committed=dict(CONSUMER_AAT_OUT, **private), consumer=consumer)
                self.assertNotEqual(results["aat-" + name], 0)
                self.assertIn("File exists", self.output["aat-" + name])
                self.assertEqual(artifacts, dict.fromkeys(artifacts, []))
                self.assertIsNone(results["aat-gate"])
                self.assert_no_consumer_upload(artifacts, private)

    def test_consumer_folder_made_during_the_gradle_run_uploads_nothing(self):
        # Test 2: the Gradle task, which runs with CI_PIPELINE_ID set, makes
        # aat-toolkit-evidence/pipeline-<id>/private.json. The verify job's
        # mkdir fails, the job fails and uploads nothing; the gate is not run.
        for forged in (False, "file", "symlink"):
            with self.subTest(forged=forged):
                self.setUp()
                order, results, artifacts = self.run_pipeline(
                    committed=CONSUMER_AAT_OUT,
                    gradlew_extra=self.consumer_folder(EVIDENCE_DIR, forged))
                self.assertEqual(results["aat-inspect"], 0, self.output)
                self.assertEqual(artifacts["aat-inspect"], GITLAB_INSPECT_UPLOAD)
                self.assertEqual(results["aat-verify"], 1)
                self.assertIn("File exists", self.output["aat-verify"])
                self.assertEqual(artifacts["aat-verify"], [])
                self.assertIsNone(results["aat-gate"])
                self.assert_no_consumer_upload(artifacts, self.consumer_files(forged))

    def test_missing_completion_marker_uploads_nothing(self):
        # Test 3: no marker at the published path. (a) The template's marker
        # is not written, and the check after the rename fails the job;
        # (b) a consumer folder without a marker appears at the published
        # path after the template's mkdir, and the job fails before the
        # rename, so nothing is moved into it. Nothing is uploaded and the
        # consumer folder is left as it is.
        jobs = gitlab_pipeline({})[1]
        for name in ("inspect", "verify"):
            job = "aat-" + name
            unmarked = [line.replace('echo "complete: pipeline $CI_PIPELINE_ID" >', ": >")
                        for line in jobs[job]["script"]]
            self.assertNotEqual(unmarked, jobs[job]["script"])
            for case, consumer in (("not written", {job: {"script": unmarked}}),
                                   ("consumer folder", self.injected(job, False))):
                with self.subTest(job=name, case=case):
                    self.setUp()
                    order, results, artifacts = self.run_pipeline(committed=CONSUMER_AAT_OUT,
                                                                  consumer=consumer)
                    self.assertEqual(results[job], 1, self.output)
                    self.assertIn("nothing is uploaded", self.output[job])
                    self.assertEqual(artifacts[job], [])
                    self.assertIsNone(results["aat-gate"])
                    private = {}
                    if case == "consumer folder":
                        self.assertIn("already exists", self.output[job])
                        private = self.consumer_files(False)
                        self.assertFalse((self.project / GITLAB_DONE).exists())
                    self.assert_no_consumer_upload(artifacts, private)

    def test_forged_completion_marker_uploads_nothing(self):
        # Test 4: a consumer folder at the published path
        # aat-toolkit-evidence/pipeline-<id>/ with a private file and a
        # forged .aat-toolkit-complete, either a regular file with the exact
        # marker text or a symbolic link to a file holding it, (a) committed,
        # (b) made by the Gradle task, which test 2 covers, and (c) made
        # after the template's mkdir. No job uploads anything of it and
        # nothing of it changes.
        for forged in ("file", "symlink"):
            private = self.consumer_files(forged)
            committed = dict(CONSUMER_AAT_OUT, **private)
            for name in ("inspect", "verify"):
                job = "aat-" + name
                for case, kwargs in (
                        ("committed", {"committed": committed,
                                       "consumer": self.SKIP_INSPECT if name == "verify"
                                       else None}),
                        ("after mkdir", {"committed": CONSUMER_AAT_OUT,
                                         "consumer": self.injected(job, forged)})):
                    self.check_forged(forged, job, case, kwargs, private)

    def check_forged(self, forged, job, case, kwargs, private):
        with self.subTest(forged=forged, job=job, case=case):
            self.setUp()
            order, results, artifacts = self.run_pipeline(**kwargs)
            self.assertNotEqual(results[job], 0)
            self.assertIn("nothing is uploaded" if case == "after mkdir" else "File exists",
                          self.output[job])
            self.assertEqual(artifacts[job], [])
            self.assertIsNone(results["aat-gate"])
            self.assert_no_consumer_upload(artifacts, private)

    def test_job_that_stops_before_the_marker_uploads_nothing(self):
        # A copy that fails leaves only the staging folder, without the
        # marker; the published folder is never made, the job fails and
        # nothing is uploaded.
        jobs = gitlab_pipeline({})[1]
        inspect = [line.replace('> "$AAT_OUT/inspect.json"', "> /dev/null")
                   for line in jobs["aat-inspect"]["script"]]
        verify = [line.replace('cp "$AAT_OUT"/*.json', 'cp "$AAT_OUT"/missing.json')
                  for line in jobs["aat-verify"]["script"]]
        self.assertNotEqual(inspect, jobs["aat-inspect"]["script"])
        self.assertNotEqual(verify, jobs["aat-verify"]["script"])
        for name, consumer in (("inspect", {"aat-inspect": {"script": inspect}}),
                               ("verify", {"aat-verify": {"script": verify}})):
            with self.subTest(job=name):
                self.setUp()
                order, results, artifacts = self.run_pipeline(consumer=consumer)
                self.assertNotEqual(results["aat-" + name], 0)
                self.assertEqual(artifacts["aat-" + name], [])
                self.assertFalse((self.project / GITLAB_RECORDS).exists())
                self.assertFalse((self.project / EVIDENCE_DIR / ".aat-toolkit-staging" /
                                  ".aat-toolkit-complete").exists())

    def test_gate_refuses_evidence_without_the_marker(self):
        # A verify job replaced by one that passes and publishes its folder
        # without the marker: the gate job fails before it reads the evidence.
        jobs = gitlab_pipeline({})[1]
        verify = [jobs["aat-verify"]["script"][0],
                  jobs["aat-verify"]["script"][1].replace(
                      '    echo "complete: pipeline $CI_PIPELINE_ID" > '
                      'aat-toolkit-evidence/.aat-toolkit-staging/.aat-toolkit-complete &&\n', "")]
        self.assertNotEqual(verify[1], jobs["aat-verify"]["script"][1])
        order, results, artifacts = self.run_pipeline(
            consumer={"aat-verify": {"script": verify}})
        self.assertEqual(results["aat-verify"], 0, self.output)
        self.assertEqual(artifacts["aat-verify"], [GITLAB_RECORDS + "/evidence.json"])
        self.assertEqual(results["aat-gate"], 3)
        self.assertIn("the evidence of pipeline %s is not complete" % GITLAB_PIPELINE_ID,
                      self.output["aat-gate"])
        self.assertNotIn("gate accepted", self.output["aat-gate"])

    def test_publication_check_is_the_same_in_both_jobs(self):
        # The check after the rename, and success-only artifacts, are the
        # same in aat-inspect and aat-verify.
        jobs = gitlab_pipeline({})[1]
        checks = [job["script"][-1] for job in (jobs["aat-inspect"], jobs["aat-verify"])]
        self.assertEqual(checks[0], checks[1])
        self.assertIn("nothing is uploaded", checks[0])
        self.assertIn('cmp -s "$aat_entry" "$AAT_OUT/$aat_name"', checks[0])
        for name in ("aat-inspect", "aat-verify"):
            with self.subTest(job=name):
                self.assertEqual(jobs[name]["artifacts"]["when"], "on_success")

    def test_symlinked_toolkit_evidence_directory_is_refused(self):
        # A committed link named aat-toolkit-evidence: mkdir without -p fails
        # on it, so nothing is written or removed through it.
        workspace = self.tmp / "builds" / "project"
        workspace.mkdir(parents=True)
        (workspace / EVIDENCE_DIR).symlink_to("reports", target_is_directory=True)
        committed = {"reports/build-1/inspect.json": '{"consumer": 1}\n',
                     "reports/notes.txt": "consumer\n"}
        order, results, artifacts = self.run_pipeline(committed=committed)
        self.assertNotEqual(results["aat-inspect"], 0)
        self.assertIn("File exists", self.output["aat-inspect"])
        self.assertEqual([results[n] for n in order[1:]], [None, None, None])
        self.assertTrue((self.project / EVIDENCE_DIR).is_symlink())
        self.assertEqual(sorted(p.relative_to(self.project / "reports").as_posix()
                                for p in (self.project / "reports").rglob("*") if p.is_file()),
                         ["build-1/inspect.json", "notes.txt"])
        self.assertEqual((self.project / "reports" / "build-1" / "inspect.json").read_text(
            encoding="utf-8"), '{"consumer": 1}\n')

    def test_pipeline_included_beside_build_and_deploy_stages_passes(self):
        order, results, _ = self.run_pipeline(consumer=GitLabInclude.CONSUMER)
        self.assertEqual([n for n in order if n.startswith("aat-")],
                         ["aat-" + stage for stage in STAGES])
        self.assertTrue(all(results[n] == 0 for n in order if n.startswith("aat-")),
                        self.output)

    def test_placeholder_sha_fails_every_job_that_runs(self):
        order, results, artifacts = self.run_pipeline(sha=PLACEHOLDER_SHA)
        self.assertEqual(results["aat-inspect"], 2)
        self.assertEqual([results[n] for n in order[1:]], [None, None, None])
        self.assertEqual(artifacts["aat-inspect"], [])

    def test_failing_gradle_task_fails_verify_and_uploads_nothing(self):
        # The job keeps the verify command's status and its log keeps the
        # verdict; with success-only artifacts nothing is uploaded, and the
        # gate, which needs the job, is not run.
        order, results, artifacts = self.run_pipeline(gradlew_extra="exit 1")
        self.assertEqual(results["aat-inspect"], 0)
        self.assertEqual(artifacts["aat-inspect"], GITLAB_INSPECT_UPLOAD)
        self.assertEqual(results["aat-verify"], 1)
        self.assertIn("verdict failed", self.output["aat-verify"])
        self.assertEqual(artifacts["aat-verify"], [])
        self.assertIsNone(results["aat-gate"])
        self.assertIsNone(results["aat-security-audit"])
        # The cleanup ran after the failure and did not hide it.
        self.assertEqual(self.after["aat-verify"][0], 0)
        self.assertEqual(list(self.runner_tmp.iterdir()), [])

    def test_gate_and_audit_fetch_their_copies_after_the_build(self):
        # The stub breaks every toolkit copy it can reach in the shared
        # TMPDIR: on a shell executor that includes other jobs' copies, so
        # this is not isolation (docs/ci-templates.md). The gate and the
        # audit still pass because they fetch their copies after the verify
        # job has ended; a process left running could still reach them.
        change = ('for f in "$TMPDIR"/*/toolkit/scripts/aat.py; do '
                  'printf "\\nraise SystemExit(9)\\n" >> "$f"; done')
        order, results, _ = self.run_pipeline(gradlew_extra=change)
        self.assertEqual(results, dict.fromkeys(order, 0), self.output)
        # The verify job's copy was changed; the inspect job's copy had
        # already been removed, and the gate and the audit got clean ones.
        self.assertEqual([("SystemExit(9)" in body) for body in
                          self.toolkits["aat-verify"].values()], [True])
        for name in ("aat-gate", "aat-security-audit"):
            self.assertEqual([("SystemExit(9)" in body) for body in
                              self.toolkits[name].values()], [False])
        self.assertEqual(list(self.runner_tmp.iterdir()), [])

    def test_inspect_record_is_kept_when_the_build_deletes_copies(self):
        # The Gradle task runs in a later job than the one that wrote
        # inspect.json, whose artifact was kept when that job ended.
        change = ('rm -f "$TMPDIR"/aat-*/out/inspect.json aat-toolkit-evidence/*/inspect.json')
        order, results, artifacts = self.run_pipeline(gradlew_extra=change)
        self.assertEqual(results, dict.fromkeys(order, 0), self.output)
        kept = self.tmp / "artifacts" / "aat-inspect" / GITLAB_RECORDS / "inspect.json"
        self.assertEqual(artifacts["aat-inspect"], GITLAB_INSPECT_UPLOAD)
        self.assertGreater(kept.stat().st_size, 0)

    def test_verify_records_stay_outside_the_checkout_until_copied(self):
        # A second verify command, as docs/ci-templates.md describes, still
        # tests a clean checkout because the first record is not in it yet.
        jobs = gitlab_pipeline({})[1]
        script = jobs["aat-verify"]["script"][1]
        line = next(l for l in script.splitlines() if " verify " in l)
        second = line.replace("evidence.json", "evidence-2.json").replace(
            '"$AAT_CRITERION"', "unit-tests-2")
        consumer = {"aat-verify": {"script": [jobs["aat-verify"]["script"][0],
                                              script.replace(line, line + "\n" + second)]}}
        order, results, artifacts = self.run_pipeline(consumer=consumer)
        self.assertEqual(results, dict.fromkeys(order, 0), self.output)
        self.assertEqual(artifacts["aat-verify"], [GITLAB_DONE,
                                                GITLAB_RECORDS + "/evidence-2.json",
                                                GITLAB_RECORDS + "/evidence.json"])
        # The two records, combined as the documentation shows, pass one gate.
        kept = self.tmp / "artifacts" / "aat-verify" / GITLAB_RECORDS
        command = re.search(r"`(python3 -c 'import json.*?> all\.json)`", text(DOC)).group(1)
        code, out = self.shell(command.replace("a.json b.json", "evidence.json evidence-2.json"),
                               kept, self.env)
        self.assertEqual(code, 0, out)
        code, out = self.shell('python3 "%s" gate --root "%s" --evidence all.json --revision %s'
                               % (_TOOLKIT["path"] / "scripts" / "aat.py", self.project,
                                  self.revision), kept, self.env)
        self.assertEqual(code, 0, out)
        self.assertIn("unit-tests-2 accepted", out)


class JenkinsPipelineRun(PipelineRun):
    """The sh steps of the Jenkins template in stage order, with `sh -e` as
    the sh step uses, followed by the post conditions: always, then success
    or unsuccessful. archiveArtifacts takes comma-separated globs in the
    workspace; with allowEmptyArchive false and no match the build fails, as
    in Jenkins. A pipeline variable set from an sh exit status is kept
    outside every shell's environment, so no shell step can set it; `error`
    fails the build and ends the steps of its post condition. A check
    `def x = required && sh(returnStatus: true, ...) == 0` runs its shell only
    when `required` is true."""

    def steps(self, body):
        """(section, kind, value) in file order: section is a stage name or a
        post condition, kind is `sh` or `archive`."""
        marks = [(m.start(), "stage", m.group(1))
                 for m in re.finditer(r"stage\('([\w-]+)'\)", body)]
        post = body.index("\n    post {")
        marks += [(m.start(), "post", m.group(1))
                  for m in re.finditer(r"(?m)^        (always|success|unsuccessful|cleanup) \{",
                                       body)
                  if m.start() > post]
        found = []
        for m in re.finditer(r"(?<!\()sh '''(.*?)'''|archiveArtifacts artifacts: \"([^\"]+)\", "
                             r"allowEmptyArchive: (true|false)|"
                             r"def (\w+) = sh\(returnStatus: true, script: '''(.*?)'''\)\s*"
                             r"(\w+) = \4 == 0\s*if \(\4 != 0 && \4 != 4\) \{\s*error |"
                             r"if \(!(\w+)\) \{\s*error |"
                             r"if \((\w+)\) \{|"
                             r"env\.(\w+) = sh\(returnStdout: true, script: '''(.*?)'''\)\.trim\(\)|"
                             r"def (\w+) = (\w+) && sh\(returnStatus: true, script: '''(.*?)'''\) == 0",
                             body, re.S):
            section = max((mark for mark in marks if mark[0] < m.start()))
            if m.group(11) is not None:
                # A local variable that is true only when the pipeline
                # variable is true and then the shell exits 0; the shell does
                # not run when the pipeline variable is false.
                found.append((section[1:], "check",
                              (m.group(11), m.group(12), jenkins_shell(m.group(13)))))
            elif m.group(9) is not None:
                # Its trimmed standard output becomes an environment variable
                # of every later step, as env.NAME = sh(...) does in Jenkins.
                found.append((section[1:], "capture", (m.group(9), jenkins_shell(m.group(10)))))
            elif m.group(1) is not None:
                found.append((section[1:], "sh", jenkins_shell(m.group(1))))
            elif m.group(4) is not None:
                # The pipeline variable is true only when the shell exits 0;
                # any status but 0 and 4 fails the build.
                found.append((section[1:], "copy", (m.group(6), jenkins_shell(m.group(5)))))
            elif m.group(7) is not None:
                # The build fails and the condition ends unless it is true.
                found.append((section[1:], "require", m.group(7)))
            elif m.group(8) is not None:
                # A guard: the archive after it in the same section runs
                # only when the pipeline variable is true.
                found.append((section[1:], "guard", m.group(8)))
            else:
                found.append((section[1:], "archive", (m.group(2), m.group(3) == "true")))
        return found

    def environment(self, body):
        block = re.search(r"\n    environment \{(.*?)\n    \}", body, re.S).group(1)
        return dict(re.findall(r"(?m)^\s+(\w+) = '([^']*)'\s*$", block))

    def build(self, number, workspace, sha=None, gradlew_extra="", body=None,
              job="android/aat checks"):
        body = body if body is not None else text(JENKINS)
        if not (workspace / ".git").exists():
            self.revision = self.make_project(workspace, gradlew_extra)
        env = dict(self.env, **self.environment(body))
        env.update(AAT_TOOLKIT_URL=self.url, AAT_TOOLKIT_SHA=sha or self.sha,
                   WORKSPACE=str(workspace), WORKSPACE_TMP=str(workspace) + "@tmp",
                   BUILD_NUMBER=str(number), JOB_NAME=job,
                   BUILD_TAG="jenkins-%s-%d" % (job.replace("/", "-"), number))
        result, ran, archived, log = "SUCCESS", [], [], {}
        steps = self.steps(body)
        for (kind, name), step, value in steps:
            if kind != "stage" or result != "SUCCESS":
                continue
            if step == "capture":
                variable, script = value
                done = subprocess.run(["sh", "-e", "-c", script], cwd=str(workspace), env=env,
                                      capture_output=True, text=True, timeout=600)
                code, out = done.returncode, done.stdout + done.stderr
                if not code:
                    env[variable] = done.stdout.strip()
            else:
                code, out = self.shell(value, workspace, env)
            if not ran or ran[-1] != name:
                ran.append(name)
            log[name] = log.get(name, "") + out
            if code:
                result = "FAILURE"
        self.run_dir = env.get("AAT_RUN_DIR")
        variables = {}
        for condition in ("always", "success", "unsuccessful", "cleanup"):
            if condition == "success" and result != "SUCCESS":
                continue
            if condition == "unsuccessful" and result == "SUCCESS":
                continue
            guarded, ended = True, False
            for (kind, name), step, value in steps:
                if (kind, name) != ("post", condition) or ended:
                    continue
                if step == "guard":
                    guarded = variables.get(value, False)
                elif not guarded:
                    continue
                elif step == "check":
                    variable, required, script = value
                    variables[variable] = False
                    if variables.get(required, False):
                        code, out = self.shell(script, workspace, env)
                        log["post-" + condition + "-check"] = out
                        variables[variable] = code == 0
                elif step == "require":
                    if not variables.get(value, False):
                        result, ended = "FAILURE", True
                elif step in ("sh", "copy"):
                    code, out = self.shell(value if step == "sh" else value[1], workspace, env)
                    log["post-" + condition] = out
                    if step == "copy":
                        variables[value[0]] = code == 0
                        if code not in (0, 4):
                            result, ended = "FAILURE", True
                    elif code:
                        result = "FAILURE"
                else:
                    patterns, allow_empty = value
                    matched = sorted(
                        str(p.relative_to(workspace))
                        for pattern in patterns.replace("${env.BUILD_NUMBER}",
                                                        str(number)).split(", ")
                        for p in workspace.glob(pattern) if not p.is_symlink())
                    if not matched and not allow_empty:
                        result = "FAILURE"
                    archived.extend(matched)
        return result, ran, archived, log

    def test_whole_pipeline_passes(self):
        workspace = self.tmp / "workspace"
        result, ran, archived, log = self.build(7, workspace)
        self.assertEqual(result, "SUCCESS", log)
        self.assertEqual(ran, ["toolkit"] + STAGES)
        self.assertEqual(archived, ["aat-toolkit-evidence/build-7/evidence.json",
                                    "aat-toolkit-evidence/build-7/inspect.json"])
        self.assertIn("gate accepted", log["gate"])
        self.assertIn("security audit passed", log["security-audit"])

    def test_consumer_aat_out_survives_and_only_toolkit_evidence_is_archived(self):
        workspace = self.tmp / "workspace"
        self.revision = self.make_project(workspace, committed=CONSUMER_AAT_OUT)
        add_ignored_consumer_file(workspace)
        for number in (7, 8):
            with self.subTest(build=number):
                result, ran, archived, log = self.build(number, workspace)
                self.assertEqual(result, "SUCCESS", log)
                self.assertEqual(ran, ["toolkit"] + STAGES)
                self.assertEqual(archived, ["%s/build-%d/evidence.json" % (EVIDENCE_DIR, number),
                                            "%s/build-%d/inspect.json" % (EVIDENCE_DIR, number)])
                consumer_files_unchanged(self, workspace)
        # Build 8 removed build 7's folder, inside the toolkit's directory only.
        self.assertEqual(sorted(p.name for p in (workspace / EVIDENCE_DIR).iterdir()),
                         [".aat-toolkit-owned", "build-8"])

    def snapshot(self, root):
        """Every path under root, without following links, with each file's
        text and each link's target."""
        found = {}
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                found[relative] = ("link", os.readlink(path))
            elif path.is_file():
                found[relative] = ("file", path.read_text(encoding="utf-8"))
            else:
                found[relative] = ("dir", None)
        return found

    def assert_refused(self, workspace, number, result, ran, archived, log, kept):
        self.assertEqual((result, ran), ("FAILURE", ["toolkit"]), log)
        self.assertIn("was not created by this template", log["toolkit"])
        self.assertEqual(archived, [])
        self.assertEqual(self.snapshot(workspace / EVIDENCE_DIR), kept)
        self.assertEqual(list(Path(str(workspace) + "@tmp").glob("aat-toolkit-run.*")), [])

    def test_consumer_build_folders_in_the_evidence_directory_are_kept(self):
        # A project that already has aat-toolkit-evidence/build-* of its own,
        # without the template's mark, or with the mark at the top but its own
        # files in a build folder: the build fails and changes nothing there.
        cases = {
            "unmarked": {EVIDENCE_DIR + "/build-3/inspect.json": '{"consumer": 3}\n',
                         EVIDENCE_DIR + "/build-3/notes.txt": "consumer\n",
                         EVIDENCE_DIR + "/build-4/evidence.json": '{"consumer": 4}\n'},
            "marked-top": {EVIDENCE_DIR + "/.aat-toolkit-owned": "consumer\n",
                           EVIDENCE_DIR + "/build-3/inspect.json": '{"consumer": 3}\n'},
            "extra-file": {EVIDENCE_DIR + "/.aat-toolkit-owned": "consumer\n",
                           EVIDENCE_DIR + "/build-3/.aat-toolkit-owned": "consumer\n",
                           EVIDENCE_DIR + "/build-3/inspect.json": '{"consumer": 3}\n',
                           EVIDENCE_DIR + "/build-3/report.xml": "<testsuite/>\n"},
            "other-entry": {EVIDENCE_DIR + "/.aat-toolkit-owned": "consumer\n",
                            EVIDENCE_DIR + "/notes.txt": "consumer\n"},
            "this-build": {EVIDENCE_DIR + "/build-9/inspect.json": '{"consumer": 9}\n'},
        }
        for name, committed in cases.items():
            with self.subTest(case=name):
                self.setUp()
                workspace = self.tmp / "workspace"
                self.revision = self.make_project(workspace, committed=committed)
                kept = self.snapshot(workspace / EVIDENCE_DIR)
                result, ran, archived, log = self.build(9, workspace)
                self.assert_refused(workspace, 9, result, ran, archived, log, kept)

    def test_symlinked_evidence_directory_is_refused(self):
        workspace = self.tmp / "workspace"
        self.revision = self.make_project(workspace, committed={
            "reports/build-5/inspect.json": '{"consumer": 5}\n',
            "reports/build-5/.aat-toolkit-owned": "consumer\n",
            "reports/build-9/inspect.json": '{"consumer": 9}\n',
            "reports/.aat-toolkit-owned": "consumer\n"})
        (workspace / EVIDENCE_DIR).symlink_to("reports", target_is_directory=True)
        target = self.snapshot(workspace / "reports")
        result, ran, archived, log = self.build(9, workspace)
        self.assertEqual((result, ran, archived), ("FAILURE", ["toolkit"], []), log)
        self.assertIn("was not created by this template", log["toolkit"])
        self.assertTrue((workspace / EVIDENCE_DIR).is_symlink())
        self.assertEqual(self.snapshot(workspace / "reports"), target)

    def test_symlinked_build_folder_or_record_is_refused(self):
        for name in ("folder", "record", "mark"):
            with self.subTest(case=name):
                self.setUp()
                workspace = self.tmp / "workspace"
                self.revision = self.make_project(workspace, committed={
                    "reports/inspect.json": '{"consumer": 1}\n',
                    "reports/.aat-toolkit-owned": "consumer\n"})
                first = self.build(1, workspace)
                self.assertEqual(first[0], "SUCCESS", first[3])
                build = workspace / EVIDENCE_DIR / "build-1"
                if name == "folder":
                    shutil.rmtree(build)
                    build.symlink_to("../reports", target_is_directory=True)
                elif name == "record":
                    (build / "inspect.json").unlink()
                    (build / "inspect.json").symlink_to("../../reports/inspect.json")
                else:
                    (build / ".aat-toolkit-owned").unlink()
                    (build / ".aat-toolkit-owned").symlink_to(
                        "../../reports/.aat-toolkit-owned")
                kept = self.snapshot(workspace / EVIDENCE_DIR)
                reports = self.snapshot(workspace / "reports")
                result, ran, archived, log = self.build(2, workspace)
                self.assert_refused(workspace, 2, result, ran, archived, log, kept)
                self.assertEqual(self.snapshot(workspace / "reports"), reports)

    def test_consumer_files_beside_a_consumer_evidence_directory_survive(self):
        # The refusal leaves the rest of the workspace as it was too.
        workspace = self.tmp / "workspace"
        committed = dict(CONSUMER_AAT_OUT)
        committed[EVIDENCE_DIR + "/build-1/inspect.json"] = '{"consumer": 1}\n'
        self.revision = self.make_project(workspace, committed=committed)
        add_ignored_consumer_file(workspace)
        result, ran, archived, log = self.build(2, workspace)
        self.assertEqual((result, ran, archived), ("FAILURE", ["toolkit"], []), log)
        consumer_files_unchanged(self, workspace)
        self.assertEqual((workspace / EVIDENCE_DIR / "build-1" / "inspect.json")
                         .read_text(encoding="utf-8"), '{"consumer": 1}\n')

    def test_evidence_folder_replaced_during_the_build_is_not_written(self):
        # The Gradle task swaps the marked folder for a link to a consumer
        # directory; post copies nothing through it and archives nothing.
        change = ('rm -rf "$WORKSPACE/aat-toolkit-evidence" && mkdir -p "$WORKSPACE/reports" && '
                  'ln -s reports "$WORKSPACE/aat-toolkit-evidence"')
        workspace = self.tmp / "workspace"
        result, ran, archived, log = self.build(4, workspace, gradlew_extra=change)
        self.assertEqual(result, "FAILURE")
        self.assertIn("was made during the build, not by this template", log["post-always"])
        self.assertEqual(archived, [])
        self.assertEqual(list((workspace / "reports").iterdir()), [])

    def test_evidence_directory_made_by_the_build_is_not_archived(self):
        # The Gradle task makes a real, populated aat-toolkit-evidence with
        # this build's folder: the template's record names, its mark and a
        # private file. post refuses it, fails the build and archives none of
        # it, and every file stays as the build left it.
        folder = '"$WORKSPACE/aat-toolkit-evidence/build-$BUILD_NUMBER"'
        change = ('mkdir -p %(f)s && echo consumer > "$WORKSPACE/aat-toolkit-evidence/'
                  '.aat-toolkit-owned" && echo consumer > %(f)s/.aat-toolkit-owned && '
                  'echo \'{"consumer": "private"}\' > %(f)s/private.json && '
                  'echo \'{"consumer": "inspect"}\' > %(f)s/inspect.json && '
                  'echo \'{"consumer": "evidence"}\' > %(f)s/evidence.json') % {"f": folder}
        workspace = self.tmp / "workspace"
        result, ran, archived, log = self.build(42, workspace, gradlew_extra=change)
        self.assertEqual((result, ran), ("FAILURE", ["toolkit"] + STAGES))
        self.assertIn("was made during the build, not by this template", log["post-always"])
        self.assertEqual(archived, [])
        build = workspace / EVIDENCE_DIR / "build-42"
        self.assertEqual(sorted(p.name for p in build.iterdir()),
                         [".aat-toolkit-owned", "evidence.json", "inspect.json", "private.json"])
        for name in ("evidence.json", "inspect.json", "private.json"):
            with self.subTest(kept=name):
                self.assertIn('"consumer"', (build / name).read_text(encoding="utf-8"))

    def test_only_the_two_records_are_archived_after_a_failure(self):
        # A failed build whose own folder holds the two records archives them
        # and nothing else, even a json file a later step adds beside them.
        change = "exit 1"
        workspace = self.tmp / "workspace"
        body = text(JENKINS)
        always = body.index("\n        always {")
        copy = body.index('cp "$f" "$AAT_BUILD/"', always)
        line_end = body.index("\n", copy)
        body = (body[:line_end] + '\n                        '
                'echo \'{"other": 1}\' > "$AAT_BUILD/other.json"' + body[line_end:])
        result, ran, archived, log = self.build(5, workspace, gradlew_extra=change, body=body)
        self.assertEqual((result, ran[-1]), ("FAILURE", "verify"), log)
        self.assertTrue((workspace / EVIDENCE_DIR / "build-5" / "other.json").is_file())
        self.assertEqual(archived, ["aat-toolkit-evidence/build-5/evidence.json",
                                    "aat-toolkit-evidence/build-5/inspect.json"])

    def test_refused_directory_with_a_forged_marker_publishes_nothing(self):
        # The Gradle task makes aat-toolkit-evidence with this build's folder,
        # its mark, the exact completion marker always would write and both
        # record names. post always refuses the directory, so the marker is
        # never checked and nothing is archived, whether the checks passed
        # or the Gradle task failed.
        folder = '"$WORKSPACE/aat-toolkit-evidence/build-$BUILD_NUMBER"'
        change = ('mkdir -p %(f)s && echo consumer > "$WORKSPACE/aat-toolkit-evidence/'
                  '.aat-toolkit-owned" && echo consumer > %(f)s/.aat-toolkit-owned && '
                  'echo "complete: build $BUILD_NUMBER of job $JOB_NAME" > '
                  '%(f)s/.aat-toolkit-complete && '
                  'echo \'{"consumer": "inspect"}\' > %(f)s/inspect.json && '
                  'echo \'{"consumer": "evidence"}\' > %(f)s/evidence.json') % {"f": folder}
        for name, extra in (("checks-passed", ""), ("gradle-failed", "; exit 1")):
            with self.subTest(case=name):
                self.setUp()
                workspace = self.tmp / "workspace"
                result, ran, archived, log = self.build(42, workspace,
                                                        gradlew_extra=change + extra)
                self.assertEqual(result, "FAILURE")
                self.assertIn("was made during the build, not by this template",
                              log["post-always"])
                self.assertEqual(archived, [])
                self.assertNotIn("post-success-check", log)
                self.assertNotIn("post-unsuccessful-check", log)
                build = workspace / EVIDENCE_DIR / "build-42"
                self.assertEqual((build / ".aat-toolkit-complete").read_text(encoding="utf-8"),
                                 "complete: build 42 of job android/aat checks\n")
                for record in ("inspect.json", "evidence.json"):
                    self.assertIn('"consumer"', (build / record).read_text(encoding="utf-8"))

    def test_build_without_the_completion_marker_archives_nothing(self):
        # A copy step that does not write the marker, or writes another text:
        # a passing build fails and a failing one archives nothing, although
        # both records were copied.
        line = ('echo "complete: build $BUILD_NUMBER of job $JOB_NAME" > '
                '"$AAT_BUILD/.aat-toolkit-complete"')
        self.assertEqual(text(JENKINS).count(line), 1)
        bodies = {"missing": text(JENKINS).replace(line, "true"),
                  "other-text": text(JENKINS).replace(line, line.replace("complete:", "done:"))}
        for name, body in bodies.items():
            for extra, ran_last in (("", "security-audit"), ("exit 1", "verify")):
                with self.subTest(case=name, gradle=extra or "passes"):
                    self.setUp()
                    workspace = self.tmp / "workspace"
                    result, ran, archived, log = self.build(3, workspace, body=body,
                                                            gradlew_extra=extra)
                    self.assertEqual((result, ran[-1], archived), ("FAILURE", ran_last, []), log)
                    self.assertTrue((workspace / EVIDENCE_DIR / "build-3" / "inspect.json")
                                    .is_file())

    def test_early_failure_archives_nothing(self):
        result, ran, archived, _ = self.build(1, self.tmp / "workspace", sha=PLACEHOLDER_SHA)
        self.assertEqual((result, ran, archived), ("FAILURE", ["toolkit"], []))

    def test_reused_workspace_never_archives_an_earlier_build(self):
        workspace = self.tmp / "workspace"
        first = self.build(1, workspace)
        self.assertEqual(first[0], "SUCCESS", first[3])
        # The next build on the same workspace fails its first check.
        result, ran, archived, _ = self.build(2, workspace, sha=FAKE_SHA[:12])
        self.assertEqual((result, ran, archived), ("FAILURE", ["toolkit"], []))
        self.assertFalse((workspace / "aat-toolkit-evidence" / "build-1").exists())
        self.assertEqual(sorted(p.name for p in Path(str(workspace) + "@tmp").iterdir()), [])
        # A build that fails at verify archives only its own records.
        (workspace / "gradlew").write_text(STUB_GRADLEW % {"extra": "exit 1"}, encoding="utf-8")
        git(workspace, "commit", "-q", "-am", "failing")
        result, ran, archived, _ = self.build(3, workspace)
        self.assertEqual((result, ran[-1]), ("FAILURE", "verify"))
        self.assertEqual(archived, ["aat-toolkit-evidence/build-3/evidence.json",
                                    "aat-toolkit-evidence/build-3/inspect.json"])

    def test_passing_build_without_evidence_fails(self):
        body = text(JENKINS).replace(
            ' > "$AAT_RUN_DIR/out/inspect.json"', " > /dev/null")
        self.assertNotEqual(body, text(JENKINS))
        result, ran, archived, _ = self.build(4, self.tmp / "workspace", body=body)
        self.assertEqual(ran, ["toolkit"] + STAGES)
        self.assertEqual(result, "FAILURE")

    def test_toolkit_changed_by_the_build_fails_before_gate(self):
        changes = {
            "modified": 'printf "\\n# changed\\n" >> "$AAT_RUN_DIR/toolkit/scripts/aat.py"',
            "deleted": 'rm "$AAT_RUN_DIR/toolkit/SECURITY.md"',
            "added": 'touch "$AAT_RUN_DIR/toolkit/scripts/evidencecheck_override.py"',
            "ignored": 'mkdir -p "$AAT_RUN_DIR/toolkit/scripts/__pycache__" && '
                       'touch "$AAT_RUN_DIR/toolkit/scripts/__pycache__/gitenv.pyc"',
        }
        for kind, change in changes.items():
            with self.subTest(kind=kind):
                self.setUp()
                result, ran, archived, log = self.build(5, self.tmp / "workspace",
                                                        gradlew_extra=change)
                self.assertEqual((result, ran[-1]), ("FAILURE", "gate"))
                self.assertIn("the toolkit copy differs", log["gate"])
                self.assertNotIn("gate accepted", log["gate"])

    def test_toolkit_change_hidden_by_an_index_flag_fails_before_gate(self):
        change = ('printf "\\n# changed\\n" >> "$AAT_RUN_DIR/toolkit/scripts/aat.py" && '
                  'git -C "$AAT_RUN_DIR/toolkit" update-index --%s scripts/aat.py')
        for flag in ("assume-unchanged", "skip-worktree"):
            with self.subTest(flag=flag):
                self.setUp()
                result, ran, _, log = self.build(6, self.tmp / "workspace",
                                                 gradlew_extra=change % flag)
                self.assertEqual((result, ran[-1]), ("FAILURE", "gate"))
                self.assertIn("files git does not compare", log["gate"])
                self.assertNotIn("gate accepted", log["gate"])

    def run_dirs(self, workspace):
        return sorted(p.name for p in Path(str(workspace) + "@tmp").glob("aat-toolkit-run.*"))

    def owned_run_dir(self, path, job="android/aat checks", extra=None):
        """A directory laid out as the template's run directory of `job`."""
        (path / "toolkit").mkdir(parents=True)
        (path / "out").mkdir()
        (path / "out" / "inspect.json").write_text("{}\n", encoding="utf-8")
        (path / ".aat-toolkit-owned").write_text(
            "created by Jenkinsfile.aat-checks for job %s\n" % job, encoding="utf-8")
        for name, value in (extra or {}).items():
            (path / name).write_text(value, encoding="utf-8")

    def test_run_directory_is_new_per_build_and_removed_after_it(self):
        workspace = self.tmp / "workspace"
        for number in (1, 2):
            with self.subTest(build=number):
                result, ran, archived, log = self.build(number, workspace)
                self.assertEqual(result, "SUCCESS", log)
                # mktemp under WORKSPACE_TMP, named after the sanitized BUILD_TAG.
                run = Path(self.run_dir)
                self.assertEqual(run.parent, Path(str(workspace) + "@tmp"))
                self.assertRegex(run.name, r"^aat-toolkit-run\.jenkins-android-aat_checks-%d\."
                                           r"[A-Za-z0-9]{10}$" % number)
                self.assertEqual(self.run_dirs(workspace), [])
                self.assertNotIn("left in place", log.get("post-cleanup", ""))

    def test_stale_run_directory_of_an_earlier_build_is_removed(self):
        # Build 1 stops before post cleanup, as an aborted build would, and
        # leaves its run directory; build 2 removes it before it starts.
        workspace = self.tmp / "workspace"
        body = re.sub(r"\n        cleanup \{.*?\n        \}\n", "\n", text(JENKINS), flags=re.S)
        self.assertNotEqual(body, text(JENKINS))
        first = self.build(1, workspace, body=body)
        self.assertEqual(first[0], "SUCCESS", first[3])
        stale = self.run_dirs(workspace)
        self.assertEqual(len(stale), 1)
        result, ran, archived, log = self.build(2, workspace)
        self.assertEqual(result, "SUCCESS", log)
        self.assertNotIn("left in place", log["toolkit"])
        self.assertEqual(self.run_dirs(workspace), [])
        self.assertEqual(archived, ["aat-toolkit-evidence/build-2/evidence.json",
                                    "aat-toolkit-evidence/build-2/inspect.json"])

    def test_consumer_directories_matching_the_run_name_survive(self):
        # Directories in WORKSPACE_TMP that look like the template's but are
        # not: no mark, another job's mark, an unexpected file, a link inside,
        # and the fixed names earlier versions of the template used.
        workspace = self.tmp / "workspace"
        self.revision = self.make_project(workspace)
        tmp = Path(str(workspace) + "@tmp")
        outside = self.tmp / "consumer-data"
        outside.mkdir()
        (outside / "keep.txt").write_text("consumer\n", encoding="utf-8")
        consumer = tmp / "aat-toolkit-run.consumer"
        consumer.mkdir(parents=True)
        (consumer / "data.txt").write_text("consumer\n", encoding="utf-8")
        self.owned_run_dir(tmp / "aat-toolkit-run.other-job", job="another job")
        self.owned_run_dir(tmp / "aat-toolkit-run.extra-file", extra={"notes.txt": "consumer\n"})
        self.owned_run_dir(tmp / "aat-toolkit-run.extra-record",
                           extra={"out/report.xml": "<testsuite/>\n"})
        linked = tmp / "aat-toolkit-run.linked-out"
        self.owned_run_dir(linked)
        shutil.rmtree(linked / "out")
        (linked / "out").symlink_to(outside, target_is_directory=True)
        for name in ("aat-toolkit-out-3", "aat-toolkit-out-consumer", "aat-toolkit"):
            (tmp / name).mkdir()
            (tmp / name / "data.txt").write_text("consumer\n", encoding="utf-8")
        before, target = self.snapshot(tmp), self.snapshot(outside)
        result, ran, archived, log = self.build(4, workspace)
        self.assertEqual(result, "SUCCESS", log)
        self.assertEqual(self.snapshot(tmp), before)
        self.assertEqual(self.snapshot(outside), target)
        for name in ("consumer", "other-job", "extra-file", "extra-record", "linked-out"):
            with self.subTest(name=name):
                self.assertIn("aat-toolkit-run.%s was not created by this template" % name,
                              log["toolkit"])

    def test_symlink_matching_the_run_name_and_its_target_survive(self):
        # A link named like a run directory, to a directory laid out exactly
        # as the template's for this job, and a link to a file: neither the
        # link nor what it points to is removed.
        workspace = self.tmp / "workspace"
        self.revision = self.make_project(workspace)
        tmp = Path(str(workspace) + "@tmp")
        tmp.mkdir()
        target = self.tmp / "consumer-run"
        self.owned_run_dir(target)
        (self.tmp / "consumer-file").write_text("consumer\n", encoding="utf-8")
        (tmp / "aat-toolkit-run.link").symlink_to(target, target_is_directory=True)
        (tmp / "aat-toolkit-run.file-link").symlink_to(self.tmp / "consumer-file")
        (tmp / "aat-toolkit-run.dangling").symlink_to(self.tmp / "missing")
        before, kept = self.snapshot(tmp), self.snapshot(target)
        result, ran, archived, log = self.build(5, workspace)
        self.assertEqual(result, "SUCCESS", log)
        self.assertEqual(self.snapshot(tmp), before)
        self.assertEqual(self.snapshot(target), kept)
        self.assertEqual((self.tmp / "consumer-file").read_text(encoding="utf-8"), "consumer\n")
        for name in ("link", "file-link", "dangling"):
            with self.subTest(name=name):
                self.assertTrue((tmp / ("aat-toolkit-run." + name)).is_symlink())

    def test_run_directory_changed_by_the_build_is_left_in_place(self):
        # The Gradle task puts its own file in the run directory: post cleanup
        # no longer accepts it as the template's and removes nothing.
        change = 'echo build > "$AAT_RUN_DIR/build-output.txt"'
        workspace = self.tmp / "workspace"
        result, ran, archived, log = self.build(6, workspace, gradlew_extra=change)
        self.assertEqual(result, "SUCCESS", log)
        self.assertIn("is no longer the template's run directory", log["post-cleanup"])
        self.assertEqual(self.run_dirs(workspace), [Path(self.run_dir).name])
        self.assertTrue((Path(self.run_dir) / "build-output.txt").is_file())

    def cleanup_shell(self):
        return next(value for section, step, value in self.steps(text(JENKINS))
                    if section == ("post", "cleanup") and step == "sh")

    def test_cleanup_keeps_an_owned_directory_outside_workspace_tmp(self):
        # AAT_RUN_DIR names a directory laid out exactly as this job's run
        # directory, with its mark, but whose real parent is not
        # WORKSPACE_TMP: post cleanup leaves it, and every link, in place.
        cases = {
            "outside": lambda tmp, other: other / "aat-toolkit-run.owned",
            "dot-dot": lambda tmp, other: Path("%s/../other/aat-toolkit-run.owned" % tmp),
            "shared-prefix": lambda tmp, other: Path(str(tmp) + "-x/aat-toolkit-run.owned"),
            "linked-parent": lambda tmp, other: tmp / "link" / "aat-toolkit-run.owned",
            "linked-run-dir": lambda tmp, other: tmp / "aat-toolkit-run.link",
            "other-name": lambda tmp, other: tmp / "owned",
            "relative": lambda tmp, other: Path("aat-toolkit-run.owned"),
        }
        script = self.cleanup_shell()
        for name, path in cases.items():
            with self.subTest(case=name):
                self.setUp()
                base = self.tmp / "agent"
                tmp, other = base / "ws@tmp", base / "other"
                tmp.mkdir(parents=True)
                for owned in (other / "aat-toolkit-run.owned",
                              Path(str(tmp) + "-x") / "aat-toolkit-run.owned",
                              tmp / "owned", tmp / "aat-toolkit-run.owned"):
                    self.owned_run_dir(owned)
                (tmp / "link").symlink_to(other, target_is_directory=True)
                (tmp / "aat-toolkit-run.link").symlink_to(other / "aat-toolkit-run.owned",
                                                          target_is_directory=True)
                before = self.snapshot(base)
                env = dict(self.env, WORKSPACE_TMP=str(tmp), JOB_NAME="android/aat checks",
                           AAT_RUN_DIR=str(path(tmp, other)))
                code, out = self.shell(script, tmp, env, shell=("sh",))
                self.assertEqual(code, 0, out)
                self.assertIn("is no longer the template's run directory in WORKSPACE_TMP", out)
                self.assertEqual(self.snapshot(base), before)

    def test_cleanup_removes_its_directory_through_a_linked_workspace_tmp(self):
        # Both real paths are compared, so a WORKSPACE_TMP reached through a
        # link, or a run directory named through "..", is still removed.
        script = self.cleanup_shell()
        for name in ("linked-workspace-tmp", "dot-dot-inside"):
            with self.subTest(case=name):
                self.setUp()
                real = self.tmp / "agent" / "real-tmp"
                (real / "sub").mkdir(parents=True)
                tmp = self.tmp / "agent" / "ws@tmp"
                tmp.symlink_to(real, target_is_directory=True)
                self.owned_run_dir(real / "aat-toolkit-run.mine")
                run = (tmp / "aat-toolkit-run.mine" if name == "linked-workspace-tmp"
                       else Path("%s/sub/../aat-toolkit-run.mine" % tmp))
                env = dict(self.env, WORKSPACE_TMP=str(tmp), JOB_NAME="android/aat checks",
                           AAT_RUN_DIR=str(run))
                code, out = self.shell(script, self.tmp, env, shell=("sh",))
                self.assertEqual(code, 0, out)
                self.assertNotIn("left in place", out)
                self.assertEqual(sorted(p.name for p in real.iterdir()), ["sub"])

    def test_stale_run_directory_in_a_linked_workspace_tmp_is_removed(self):
        # The stale cleanup applies the same check; with WORKSPACE_TMP a link,
        # an earlier build's directory is still removed, and this build's too.
        workspace = self.tmp / "workspace"
        self.revision = self.make_project(workspace)
        real = self.tmp / "real-tmp"
        real.mkdir()
        Path(str(workspace) + "@tmp").symlink_to(real, target_is_directory=True)
        self.owned_run_dir(real / "aat-toolkit-run.earlier")
        result, ran, archived, log = self.build(2, workspace)
        self.assertEqual(result, "SUCCESS", log)
        self.assertNotIn("left in place", log["toolkit"] + log.get("post-cleanup", ""))
        self.assertEqual(list(real.iterdir()), [])

    def test_build_that_deletes_the_inspect_record_fails(self):
        # Jenkinsfile.aat-checks checks both records in post success.
        change = 'rm "$AAT_RUN_DIR/out/inspect.json"'
        result, ran, archived, log = self.build(8, self.tmp / "workspace",
                                                gradlew_extra=change)
        self.assertEqual(ran, ["toolkit"] + STAGES)
        self.assertIn("gate accepted", log["gate"])
        self.assertEqual(result, "FAILURE")
        self.assertNotIn("aat-toolkit-evidence/build-8/inspect.json", archived)


class DocumentedCombination(unittest.TestCase):
    def test_combination_command_makes_one_array(self):
        command = re.search(r"`(python3 -c 'import json.*?> all\.json)`", text(DOC)).group(1)
        record = {"criterionId": "a"}
        with tempfile.TemporaryDirectory() as tmp:
            for name, criterion in (("a.json", "a"), ("b.json", "b")):
                (Path(tmp) / name).write_text(json.dumps(dict(record, criterionId=criterion)),
                                              encoding="utf-8")
            subprocess.run(["sh", "-c", command.replace("python3", shlex.quote(sys.executable),
                                                         1)],
                           cwd=tmp, check=True)
            combined = json.loads((Path(tmp) / "all.json").read_text(encoding="utf-8"))
        self.assertEqual([r["criterionId"] for r in combined], ["a", "b"])


class TrustModelWording(unittest.TestCase):
    """The GitLab template and the documentation do not present separate jobs
    or temporary directories as isolation, and require an isolated,
    short-lived executor for untrusted builds."""

    OVERSTATED = (
        "no other job on a shared runner",
        "can reach it",
        "never run a copy",
        "never one the Gradle task could write to",
        "as the GitLab template does",
        "never use the same toolkit copy",
        "left for the runner's temporary-file cleanup",
    )

    def flat(self, path):
        return " ".join(re.sub(r"(?m)^\s*#", " ", text(path)).split())

    def test_no_unconditional_isolation_claim(self):
        for path in (GITLAB, DOC):
            body = self.flat(path)
            for phrase in self.OVERSTATED:
                with self.subTest(path=path.name, phrase=phrase):
                    self.assertNotIn(phrase, body)

    def test_untrusted_builds_need_an_isolated_short_lived_executor(self):
        doc, gitlab = self.flat(DOC), self.flat(GITLAB)
        self.assertIn("Separate jobs and temporary directories are not a security boundary", doc)
        self.assertIn("isolated, short-lived executor", doc)
        self.assertIn("suitable only for trusted builds", doc)
        self.assertIn("Untrusted builds need an isolated, short-lived executor", gitlab)
        self.assertIn("On a shell executor, jobs run as the same user", gitlab)
        # Isolation comes from the executor, never from separate jobs.
        self.assertIn("A separate job is not a security boundary by itself", gitlab)
        self.assertIn("Separate jobs alone do not keep the Gradle task away", doc)
        self.assertNotIn("security boundary only on", gitlab)

    def test_index_flags_and_complete_evidence_are_documented(self):
        doc = self.flat(DOC)
        self.assertIn("assume-unchanged or skip-worktree", doc)
        self.assertIn("exist and are not empty", doc)
        self.assertIn("fails only when no file at all is found", doc)


class ToolkitCiInstallsActionlint(unittest.TestCase):
    """The toolkit's own CI installs a pinned, checksum-verified actionlint and
    requires the actionlint test to run, not skip."""

    def setUp(self):
        self.body = text(ROOT / ".github" / "workflows" / "ci.yml")
        steps = MiniYaml.load(self.body)["jobs"]["checks"]["steps"]
        self.names = [step.get("name") or step.get("uses") for step in steps]
        self.steps = dict(zip(self.names, steps))

    def test_install_step_pins_and_checks_the_release_before_extracting(self):
        step = self.steps["Install actionlint"]
        self.assertEqual(step["env"]["ACTIONLINT_VERSION"], "1.7.7")
        self.assertRegex(step["env"]["ACTIONLINT_SHA256"], r"^[0-9a-f]{64}$")
        run = step["run"]
        self.assertIn("https://github.com/rhysd/actionlint/releases/download/"
                      "v${ACTIONLINT_VERSION}/$tarball", run)
        self.assertIn('tarball="actionlint_${ACTIONLINT_VERSION}_linux_amd64.tar.gz"', run)
        self.assertIn("set -euo pipefail", run)
        self.assertLess(run.index("sha256sum -c"), run.index("tar -xzf"))
        self.assertIn('>> "$GITHUB_PATH"', run)

    def test_suite_runs_after_the_install_and_requires_actionlint(self):
        self.assertLess(self.names.index("Install actionlint"), self.names.index("Test suite"))
        self.assertEqual(self.steps["Test suite"]["env"]["AAT_REQUIRE_ACTIONLINT"], "1")

    def test_no_gitlab_or_jenkins_linter_is_installed(self):
        for tool in ("glab", "jenkins-cli"):
            with self.subTest(tool=tool):
                self.assertNotIn(tool, self.body)


def provider_lint_enabled():
    return os.environ.get("AAT_CI_PROVIDER_LINT") == "1"


class ProviderTools(unittest.TestCase):
    """Each provider's own linter, only when it is already installed. Nothing
    is downloaded. The GitLab and Jenkins linters send the template to a
    server, so they also need AAT_CI_PROVIDER_LINT=1; without it, or without
    the tool, the test is skipped with the reason. The toolkit's CI installs
    actionlint and sets AAT_REQUIRE_ACTIONLINT=1, so there a missing
    actionlint fails the test instead of skipping it."""

    def test_actionlint_accepts_the_github_template(self):
        if not shutil.which("actionlint"):
            if os.environ.get("AAT_REQUIRE_ACTIONLINT") == "1":
                self.fail("AAT_REQUIRE_ACTIONLINT=1 but actionlint is not on PATH")
            self.skipTest("actionlint is not on PATH")
        done = subprocess.run(["actionlint", "-no-color", str(GITHUB)],
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    @unittest.skipUnless(shutil.which("glab"), "glab (GitLab CLI) is not on PATH")
    @unittest.skipUnless(provider_lint_enabled(),
                         "glab ci lint sends the file to a GitLab server; "
                         "set AAT_CI_PROVIDER_LINT=1 to run it")
    def test_gitlab_ci_lint_accepts_the_gitlab_template(self):
        done = subprocess.run(["glab", "ci", "lint", str(GITLAB)], cwd=str(ROOT),
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    @unittest.skipUnless(shutil.which("java"), "java is not on PATH")
    @unittest.skipUnless(os.environ.get("AAT_JENKINS_CLI") and os.environ.get("JENKINS_URL"),
                         "AAT_JENKINS_CLI (path of jenkins-cli.jar) and JENKINS_URL are not set")
    @unittest.skipUnless(provider_lint_enabled(),
                         "declarative-linter sends the file to a Jenkins controller; "
                         "set AAT_CI_PROVIDER_LINT=1 to run it")
    def test_jenkins_declarative_linter_accepts_the_jenkinsfile(self):
        with JENKINS.open("rb") as body:
            done = subprocess.run(["java", "-jar", os.environ["AAT_JENKINS_CLI"], "-s",
                                   os.environ["JENKINS_URL"], "declarative-linter"],
                                  stdin=body, capture_output=True, timeout=120)
        out = (done.stdout + done.stderr).decode("utf-8", "replace")
        self.assertEqual(done.returncode, 0, out)
        self.assertIn("successfully validated", out)


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_known_args()
    unittest.main()
