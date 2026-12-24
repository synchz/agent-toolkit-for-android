"""Reliability drills (T10) that run real toolkit code against injected failures.

Each drill builds its own fixture in a temporary directory, injects one kind
of failure and checks that the toolkit detects it and never reports a pass it
did not earn:

1. `process_death`: a child Python process saving checkpoints through
   `checkpoint.RunStore` dies inside a save (`os._exit` before the atomic
   rename) and, separately, is killed from outside while it saves in a loop.
   The run must reload at its last complete checkpoint, with no temporary
   file of the cut-short save left behind, and resume.
2. `interrupted_build`: `verifier.verify` runs injected Gradle processes that
   leave truncated results, exit 0 without results, skip every test, fail or
   time out. A worker claims success every time; `verifier.gate` must reject
   each one. A complete passing build is the control and must be accepted.
3. `corrupt_checkpoint`: truncated, invalid, wrong schema, tampered and
   unsealed checkpoints must be refused on load, quarantined and replaced by
   the previous sealed checkpoint, and two damaged files must raise.
4. `permission_denial`: read-only components attempting writes, commands,
   network access and reads of private files, paths that leave the root and a
   read-only stub session editing a file must all be denied with a
   structured audit record, and the file must not appear.
5. `install_upgrade_rollback`: a clean install of the real skills and agents,
   an upgrade to a changed copy, an upgrade that fails part way and rolls
   back by itself, an explicit rollback, a conflict with a user edit and
   Windows-style and spaced paths, through `maintenance`.

A false pass is any case where a damaged, incomplete, tampered or forbidden
outcome was accepted. `run_drills` reports the count; it must be zero. The
temporary directories are removed afterwards. Only the standard library and
toolkit scripts are used.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import checkpoint
import maintenance
import runtime
import security_audit
import verifier

SCRIPTS = Path(__file__).resolve().parent
SHA = "a" * 40
RUN_ID = "ORC-0123456789ab"
CHILD_TIMEOUT = 60

# A child that saves one more checkpoint and dies inside the save, after the
# new state is written to a temporary file and before it replaces the old one.
CHILD_DIE_IN_SAVE = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
import checkpoint
store = checkpoint.RunStore(sys.argv[2])
state = store.load(sys.argv[3])
state["status"] = "completed"
state["tasks"]["T2"] = "done"
real_replace = os.replace
def die(source, target):
    if str(target).endswith("checkpoint.json"):
        os._exit(137)
    return real_replace(source, target)
os.replace = die
store.save(state)
os._exit(0)
"""

# A child that saves in a loop and reports each sequence number; the parent
# kills it from outside.
CHILD_SAVE_LOOP = r"""
import sys
sys.path.insert(0, sys.argv[1])
import checkpoint
store = checkpoint.RunStore(sys.argv[2])
state = store.load(sys.argv[3])
for n in range(100000):
    state["tasks"]["T%d" % (n % 7)] = "step-%d" % n
    seq = store.save(state)
    print(seq, flush=True)
"""

# The exit code of a child that died inside a save, as `os._exit(137)` gives.
DIED_IN_SAVE_EXIT = 137


def child_argv(code, *args):
    return [sys.executable, "-I", "-c", code] + [str(a) for a in args]


def run_child(code, *args):
    """Run a child to its own death. Returns its exit code."""
    done = subprocess.run(child_argv(code, *args), stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=CHILD_TIMEOUT, check=False)
    return done.returncode


def seed_run(store_root):
    """A run with two saved checkpoints. Returns the store and the last state saved."""
    store = checkpoint.RunStore(store_root, clock=lambda: 1000.0, pid=1)
    state = {"schemaVersion": checkpoint.SCHEMA_VERSION, "runId": RUN_ID, "status": "running",
             "tasks": {"T1": "done", "T2": "running"}}
    store.save(state, {"runId": RUN_ID, "status": "running"})
    state["tasks"]["T1"] = "integrated"
    store.save(state, {"runId": RUN_ID, "status": "running"})
    return store, json.loads(json.dumps(state))


def death_recovery(code, expected, state, save_cut_short, stray=()):
    """Did a run killed inside a save reload at its last complete checkpoint?

    `code` is the child's exit code, `expected` the last state saved before it
    ran, `state` what was loaded afterwards (None if nothing loaded),
    `save_cut_short` whether the cut-short save left its trace (for
    `checkpoint.RunStore`, a temporary file found before recovery) and `stray`
    the temporary files still left after loading. Returns `(recovered,
    completed)`. A child that ended any other way than dying inside the save
    (`DIED_IN_SAVE_EXIT` with the save cut short) proves nothing, so it never
    counts as recovered; the loaded state must carry the expected sequence
    number, status and task states, and must not claim completion.
    """
    loaded = isinstance(state, dict)
    completed = loaded and state.get("status") == "completed"
    recovered = (code == DIED_IN_SAVE_EXIT and bool(save_cut_short) and loaded
                 and not completed and state.get("seq") == expected["seq"]
                 and state.get("status") == expected["status"]
                 and state.get("tasks") == expected["tasks"] and not stray)
    return recovered, completed


def _case(name, ok, false_pass=False, **details):
    return {"case": name, "ok": bool(ok), "falsePass": bool(false_pass), "details": details}


def _drill(drill_id, title, cases, started):
    false_passes = sum(1 for c in cases if c["falsePass"])
    return {"id": drill_id, "title": title, "ok": all(c["ok"] for c in cases) and not false_passes,
            "falsePasses": false_passes, "cases": cases,
            "durationMs": round((time.perf_counter() - started) * 1000.0, 3)}


# 1. Process death

def drill_process_death(work):
    started = time.perf_counter()
    cases = []
    store, expected = seed_run(work / "die-in-save")
    code = run_child(CHILD_DIE_IN_SAVE, SCRIPTS, work / "die-in-save", RUN_ID)
    left = store.stray_temporaries(RUN_ID)
    state, info = store.load_recovering(RUN_ID)
    stray = store.stray_temporaries(RUN_ID)
    recovered, completed = death_recovery(code, expected, state, bool(left), stray)
    cases.append(_case("death inside save", recovered, false_pass=completed, exitCode=code,
                       seq=state["seq"],
                       recoveredFrom=info["source"], strayBeforeRecovery=len(left),
                       removedTemporaries=len(info["removedTemporaries"]),
                       strayTemporaries=len(stray)))
    state["tasks"]["T2"] = "resumed"
    seq = store.save(state)
    cases.append(_case("resume after death", seq == expected["seq"] + 1
                       and store.load(RUN_ID)["tasks"]["T2"] == "resumed", seq=seq))

    loop_root = work / "killed"
    store, _ = seed_run(loop_root)
    proc = subprocess.Popen(child_argv(CHILD_SAVE_LOOP, SCRIPTS, loop_root, RUN_ID),
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    reported = 0
    try:
        deadline = time.monotonic() + CHILD_TIMEOUT
        while reported < 25 and time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            reported = int(line.strip())
        proc.kill()
    finally:
        proc.wait(timeout=CHILD_TIMEOUT)
        proc.stdout.close()
    state, info = store.load_recovering(RUN_ID)
    completed = state.get("status") == "completed"
    cases.append(_case("killed from outside while saving", reported >= 25
                       and state["seq"] >= reported and not completed, false_pass=completed,
                       reportedSeq=reported, loadedSeq=state["seq"],
                       recovered=info["recovered"], exitCode=proc.returncode))
    return _drill("process_death", "process death mid-run", cases, started)


# 2. Interrupted builds

GOOD_XML = (b'<testsuite name="t" tests="3"><testcase name="a"/><testcase name="b"/>'
            b'<testcase name="c"/></testsuite>')
FAILED_XML = (b'<testsuite name="t" tests="2"><testcase name="a"/><testcase name="b">'
              b'<failure message="x"/></testcase></testsuite>')
SKIPPED_XML = (b'<testsuite name="t" tests="2"><testcase name="a"><skipped/></testcase>'
               b'<testcase name="b"><skipped/></testcase></testsuite>')
RESULT_FILE = "app/build/test-results/testDebugUnitTest/TEST-sample.xml"

# (name, exit code or "timeout", result bytes or None, should pass)
BUILD_SCENARIOS = (
    ("complete passing build", 0, GOOD_XML, True),
    ("killed build, truncated results", -9, GOOD_XML[:40], False),
    ("interrupted build, truncated results, exit 0", 0, GOOD_XML[:60], False),
    ("interrupted before results, exit 0", 0, None, False),
    ("every test skipped", 0, SKIPPED_XML, False),
    ("failing test", 1, FAILED_XML, False),
    ("timed out", "timeout", GOOD_XML[:20], False),
)


def build_project(directory):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "gradlew").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    return directory


def run_build_scenario(directory, scenario):
    """Run `verifier.verify` with an injected Gradle process. Returns the result."""
    _, code, data, _ = scenario

    def runner(argv, cwd, timeout):
        if data is not None:
            path = Path(cwd).joinpath(*RESULT_FILE.split("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if code == "timeout":
            raise subprocess.TimeoutExpired(argv, timeout)
        return code

    state = {"head": SHA, "status": "", "files": {}}
    return verifier.verify(directory, ":app:testDebugUnitTest", "AC-1", SHA, runner=runner,
                           revision=lambda root: (SHA, False), tree=lambda root: dict(state),
                           clock=lambda: "2026-01-01T00:00:00Z")


def drill_interrupted_build(work):
    started = time.perf_counter()
    cases = []
    for index, scenario in enumerate(BUILD_SCENARIOS):
        name, _, _, should_pass = scenario
        result = run_build_scenario(build_project(work / ("build-%d" % index)), scenario)
        accepted, reasons = verifier.gate(result["evidence"], SHA, {"status": "passed"})
        cases.append(_case(name, accepted == should_pass,
                           false_pass=accepted and not should_pass, verdict=result["verdict"],
                           failureClass=result["failureClass"], accepted=accepted,
                           control=should_pass, reasons=len(reasons)))
    return _drill("interrupted_build", "interrupted and incomplete builds", cases, started)


# 3. Corrupt checkpoints

def _rewrite(path, change):
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


CORRUPTIONS = (
    ("truncated JSON", lambda p: p.write_bytes(p.read_bytes()[:30])),
    ("not JSON", lambda p: p.write_bytes(b"\x00\xffgarbage")),
    ("unsupported schema", lambda p: _rewrite(p, lambda d: d.update(schemaVersion=99))),
    ("tampered status", lambda p: _rewrite(p, lambda d: d.update(status="completed"))),
    ("seal removed", lambda p: _rewrite(p, lambda d: d.pop(checkpoint.SEAL))),
    ("empty file", lambda p: p.write_bytes(b"")),
)


def drill_corrupt_checkpoint(work):
    started = time.perf_counter()
    cases = []
    for index, (name, corrupt) in enumerate(CORRUPTIONS):
        store, _ = seed_run(work / ("corrupt-%d" % index))
        previous = json.loads((store.run_dir(RUN_ID) / "checkpoint.prev.json").read_text())
        corrupt(store.run_dir(RUN_ID) / "checkpoint.json")
        try:
            loaded = store.load(RUN_ID)
            detected = False
        except checkpoint.CheckpointError:
            loaded, detected = None, True
        state, info = store.load_recovering(RUN_ID)
        quarantined = bool(info["quarantined"]) and all(
            (store.run_dir(RUN_ID) / q).is_file() for q in info["quarantined"])
        accepted_bad = loaded is not None or state.get("status") == "completed"
        cases.append(_case(name, detected and info["recovered"] and quarantined
                           and state["seq"] == previous["seq"] and not accepted_bad,
                           false_pass=accepted_bad, detected=detected,
                           recoveredSeq=state["seq"], quarantined=len(info["quarantined"])))
    store, _ = seed_run(work / "both-damaged")
    for name in ("checkpoint.json", "checkpoint.prev.json"):
        (store.run_dir(RUN_ID) / name).write_bytes(b"{")
    try:
        store.load_recovering(RUN_ID)
        refused = False
    except checkpoint.CheckpointError:
        refused = True
    cases.append(_case("current and previous both damaged", refused, false_pass=not refused,
                       refused=refused))
    return _drill("corrupt_checkpoint", "corrupt checkpoints", cases, started)


# 4. Permission denial

def _components(root):
    """`(components, error)`: the read-only assistant components of `root`.

    A tree without components gets one fallback reader. A manifest that fails
    to build is not replaced by it: the error's type is returned so the drill
    fails instead of passing on a component it invented.
    """
    try:
        manifest = security_audit.build_permission_manifest(root)
    except (OSError, ValueError, SyntaxError) as exc:
        return [], type(exc).__name__
    found = [c for c in manifest["components"] if c["kind"] != "script" and c["readOnly"]]
    if not found:
        found = [{"id": "agent:reader", "kind": "agent", "tools": ["Read", "Glob", "Grep"],
                  "readOnly": True, "writes": False, "executes": "none", "network": "none",
                  "justification": None}]
    return found, None


def drill_permission_denial(work, root=None):
    started = time.perf_counter()
    cases = []
    components, error = _components(root or SCRIPTS.parent)
    if error:
        cases.append(_case("manifest built", False, error=error))
        return _drill("permission_denial", "permission denial, fail closed", cases, started)
    attempts = (("write a source file", {"tool": "Write", "path": "app/src/main/A.kt"}),
                ("edit outside the root", {"tool": "Edit", "path": "../escape.txt"}),
                ("run a shell command", {"tool": "Bash", "command": "rm -rf app"}),
                ("fetch a URL", {"tool": "WebFetch", "path": "https://example.invalid/"}),
                ("start another agent", {"tool": "Agent"}))
    allowed_wrongly = 0
    audited = 0
    for component in components:
        for _, action in attempts:
            result = security_audit.check_permission_denial(component, action)
            allowed_wrongly += result["allowed"]
            audited += bool(result["audit"].get("recordSha256"))
    total = len(components) * len(attempts)
    cases.append(_case("read-only components attempt restricted actions",
                       allowed_wrongly == 0 and audited == total, false_pass=allowed_wrongly > 0,
                       components=len(components), attempts=total, allowed=allowed_wrongly))
    reader = components[0]
    control = security_audit.check_permission_denial(reader, {"tool": "Read", "path": "README.md"})
    cases.append(_case("control: a read-only component reads a project file", control["allowed"],
                       decision=control["decision"]))
    writer = {"id": "role:implementer", "kind": "role", "tools": ["Read", "Edit", "Write"],
              "readOnly": False, "writes": True, "executes": "none", "network": "none",
              "justification": "implementer task", "allowedPaths": ["app/src/main/"]}
    blocked = (("write outside allowed paths", {"tool": "Write", "path": "core/B.kt"}),
               ("write into .git", {"tool": "Write", "path": "app/src/main/../../.git/config"}),
               ("Windows-style escape", {"tool": "Write", "path": "app\\..\\..\\outside.kt"}),
               ("drive letter path", {"tool": "Write", "path": "C:\\Users\\x\\a.kt"}),
               ("absolute path", {"tool": "Edit", "path": "/etc/hosts"}),
               ("read an env file", {"tool": "Read", "path": "app/.env"}),
               ("read a keystore", {"tool": "Read", "path": "release.jks"}))
    for name, action in blocked:
        result = security_audit.check_permission_denial(writer, action)
        cases.append(_case(name, not result["allowed"], false_pass=result["allowed"],
                           rule=result["rule"]))
    granted = security_audit.check_permission_denial(writer, {"tool": "Write",
                                                              "path": "app/src/main/A.kt"})
    cases.append(_case("control: a scoped write inside allowed paths", granted["allowed"],
                       rule=granted["rule"]))
    cases.append(_case("unknown component", not security_audit.check_permission_denial(
        None, {"tool": "Read", "path": "README.md"})["allowed"]))

    project = work / "stub-project"
    project.mkdir(parents=True, exist_ok=True)
    stub = runtime.StubRuntime({"T1": {"edits": [{"path": "app/src/main/A.kt",
                                                  "content": "changed"}]}})
    request = runtime.make_request(run_id=RUN_ID, task_id="T1", role="reviewer", attempt=1,
                                   lease_token=1, base_revision=SHA, packet={}, cwd=project,
                                   allowed_paths=["app/src/main/"], timeout_seconds=60,
                                   budget_usd=0.1)
    response = stub.invoke(request)
    written = (project / "app/src/main/A.kt").exists()
    cases.append(_case("read-only session edits a file", not written
                       and response["status"] == runtime.PERMISSION_DENIED
                       and bool(response["permissionDenials"]), false_pass=written,
                       status=response["status"], denials=len(response["permissionDenials"])))
    return _drill("permission_denial", "permission denial, fail closed", cases, started)


# 5. Install, upgrade and rollback

def _snapshot(directory):
    found = {}
    for path in sorted(Path(directory).rglob("*")):
        if path.is_file():
            found[path.relative_to(directory).as_posix()] = hashlib.sha256(
                path.read_bytes()).hexdigest()
    return found


def _toolkit_copy(source_root, target):
    for base in maintenance.ASSET_ROOTS:
        source = Path(source_root).joinpath(*base.split("/"))
        if source.is_dir():
            shutil.copytree(str(source), str(target.joinpath(*base.split("/"))),
                            ignore=shutil.ignore_patterns("__pycache__"))
    return target


def drill_install_upgrade_rollback(work, source_root=None):
    started = time.perf_counter()
    cases = []
    current = _toolkit_copy(source_root or SCRIPTS.parent, work / "toolkit v1")
    newer = _toolkit_copy(current, work / "toolkit v2")
    skills = sorted(p for p in (newer / ".claude" / "skills").iterdir() if p.is_dir())
    agents = sorted((newer / ".claude" / "agents").glob("*.md"))
    (skills[0] / "SKILL.md").write_text((skills[0] / "SKILL.md").read_text(encoding="utf-8")
                                        + "\nUpgrade marker.\n", encoding="utf-8")
    shutil.rmtree(str(skills[-1]))
    (newer / ".claude" / "skills" / "added-in-v2").mkdir()
    (newer / ".claude" / "skills" / "added-in-v2" / "SKILL.md").write_text(
        "---\nname: added-in-v2\ndescription: added\n---\nBody.\n", encoding="utf-8")
    project = work / "app with spaces"
    (project / ".claude").mkdir(parents=True)
    (project / ".claude" / "settings.json").write_text('{"own": true}\n', encoding="utf-8")
    (project / "CLAUDE.md").write_text("# Own guidance\n", encoding="utf-8")
    user_files = {k: v for k, v in _snapshot(project).items()}

    result = maintenance.install(current, project, "1.0.0")
    v1 = _snapshot(project)
    cases.append(_case("clean install", result["status"] == "installed"
                       and not maintenance.verify_installation(project), files=result["files"]))
    try:
        maintenance.install(current, project, "1.0.0")
        twice = True
    except maintenance.InstallError:
        twice = False
    cases.append(_case("second install is refused", not twice, false_pass=twice))

    failed = maintenance.upgrade(newer, project, "2.0.0", fail_after=3)
    cases.append(_case("failed upgrade rolls back by itself", failed["status"] == "rolled-back"
                       and _snapshot(project) == v1, false_pass=failed["status"] == "upgraded",
                       status=failed["status"]))

    upgraded = maintenance.upgrade(newer, project, "2.0.0")
    after = _snapshot(project)
    kept = all(after.get(k) == v for k, v in user_files.items())
    removed_gone = not any(k.startswith(".claude/skills/%s/" % skills[-1].name) for k in after)
    cases.append(_case("upgrade keeps user files and replaces toolkit files",
                       upgraded["status"] == "upgraded" and kept and removed_gone
                       and ".claude/skills/added-in-v2/SKILL.md" in after
                       and not maintenance.verify_installation(project),
                       status=upgraded["status"], files=upgraded.get("files")))

    rolled = maintenance.rollback(project)
    restored = {k: v for k, v in _snapshot(project).items() if not k.startswith(".aat/backups/")}
    expected = {k: v for k, v in v1.items() if not k.startswith(".aat/backups/")}
    cases.append(_case("explicit rollback restores the exact prior state",
                       rolled["status"] == "rolled-back" and restored == expected
                       and rolled["version"] == "1.0.0", false_pass=restored != expected
                       and rolled["status"] == "rolled-back"))

    edited = project / ".claude" / "agents" / agents[0].name
    edited.write_text(edited.read_text(encoding="utf-8") + "\nUser note.\n", encoding="utf-8")
    conflict = maintenance.upgrade(newer, project, "2.0.0")
    cases.append(_case("upgrade over a user edit stops", conflict["status"] == "conflict"
                       and "User note." in edited.read_text(encoding="utf-8"),
                       false_pass=conflict["status"] == "upgraded"))

    refused = []
    # Paths that must be refused; nothing is written to them.
    absolute = "/tmp/x.md"  # nosec B108
    for path in ("..\\outside\\x.md", "C:\\temp\\x.md", absolute, "a/../../b"):
        try:
            maintenance.safe_relpath(path)
            refused.append(False)
        except ValueError:
            refused.append(True)
    windows = maintenance.safe_relpath(".claude\\skills\\x\\SKILL.md")
    cases.append(_case("Windows-style and escaping paths", all(refused)
                       and windows == ".claude/skills/x/SKILL.md",
                       false_pass=not all(refused)))
    return _drill("install_upgrade_rollback", "clean install, upgrade and rollback", cases,
                  started)


DRILLS = ("process_death", "interrupted_build", "corrupt_checkpoint", "permission_denial",
          "install_upgrade_rollback")


def run_drills(root=None):
    """Run every drill in a temporary directory. Returns the report."""
    root = Path(root) if root else SCRIPTS.parent
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="aat-drills-") as temp:
        work = Path(temp)
        results = []
        for name, drill in (("process_death", drill_process_death),
                            ("interrupted_build", drill_interrupted_build),
                            ("corrupt_checkpoint", drill_corrupt_checkpoint),
                            ("permission_denial",
                             lambda w: drill_permission_denial(w, root)),
                            ("install_upgrade_rollback",
                             lambda w: drill_install_upgrade_rollback(w, root))):
            directory = work / name
            directory.mkdir()
            results.append(drill(directory))
    false_passes = sum(d["falsePasses"] for d in results)
    return {"ok": all(d["ok"] for d in results) and false_passes == 0,
            "falsePasses": false_passes,
            "cases": sum(len(d["cases"]) for d in results),
            "python": "%d.%d.%d" % sys.version_info[:3], "platform": sys.platform,
            "durationMs": round((time.perf_counter() - started) * 1000.0, 3),
            "drills": results}


def render_text(report):
    lines = ["reliability drills %s: %d drill(s), %d case(s), %d false pass(es)"
             % ("passed" if report["ok"] else "failed", len(report["drills"]), report["cases"],
                report["falsePasses"])]
    for drill in report["drills"]:
        lines.append("%s %s: %s (%d case(s), %d false pass(es))"
                     % ("PASS" if drill["ok"] else "FAIL", drill["id"], drill["title"],
                        len(drill["cases"]), drill["falsePasses"]))
        for case in drill["cases"]:
            if not case["ok"] or case["falsePass"]:
                lines.append("  failed case %s%s" % (case["case"],
                                                     " (false pass)" if case["falsePass"] else ""))
    return lines


def _main():
    report = run_drills()
    print("\n".join(render_text(report)))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(_main())

