"""Clean onboarding benchmark (DX-08): install and first useful result, timed.

`run_benchmark` measures what a new user goes through, in a temporary
directory that is removed afterwards:

1. `install`: a clean copy of the toolkit tree (no `.git`, caches or run
   state) and `maintenance.install` of its skills and agents into a minimal
   sample Android project skeleton written by `write_sample_project`.
2. `doctor`, `validate`, `inspect` and `start`: the onboarding commands of
   the copied `scripts/aat.py`, each run as a child Python process in
   isolated mode against the copy and the sample project.

Two wall-clock timings are recorded with `time.perf_counter`:

- `install_seconds`: from the start of the copy to the end of the install.
- `first_result_seconds`: from the start of the copy to the end of `start`,
  the first useful result, so it includes the install.

The verdict is `pass` when every step succeeded and both timings are within
their budgets (120 and 300 seconds). `doctor` succeeds when it prints its
report; prerequisites it reports as missing (for example the `claude` command,
a JDK or the Android SDK) are recorded, not counted as a failure, because a new user
gets the same report. Nothing is fetched: the steps read local files only and
never run Gradle. Only the standard library and toolkit scripts are used.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import maintenance

SCRIPTS = Path(__file__).resolve().parent
INSTALL_BUDGET_SECONDS = 120.0
FIRST_RESULT_BUDGET_SECONDS = 300.0
STEP_TIMEOUT = 300
COPY_IGNORE = (".git", "__pycache__", "*.pyc", ".aat", ".ruff_cache", ".pytest_cache",
               ".mypy_cache", ".venv", "venv", "build", ".DS_Store")
STEPS = ("install", "doctor", "validate", "inspect", "start")

SAMPLE_PROJECT = {
    "settings.gradle.kts": (
        "pluginManagement {\n"
        "    repositories {\n"
        "        google()\n"
        "        mavenCentral()\n"
        "        gradlePluginPortal()\n"
        "    }\n"
        "}\n"
        "dependencyResolutionManagement {\n"
        "    repositories {\n"
        "        google()\n"
        "        mavenCentral()\n"
        "    }\n"
        "}\n"
        "rootProject.name = \"sample\"\n"
        "include(\":app\")\n"),
    "build.gradle.kts": (
        "plugins {\n"
        "    alias(libs.plugins.android.application) apply false\n"
        "    alias(libs.plugins.kotlin.android) apply false\n"
        "}\n"),
    "gradle/libs.versions.toml": (
        "[versions]\n"
        "agp = \"8.7.3\"\n"
        "kotlin = \"2.1.0\"\n"
        "\n"
        "[plugins]\n"
        "android-application = { id = \"com.android.application\", version.ref = \"agp\" }\n"
        "kotlin-android = { id = \"org.jetbrains.kotlin.android\", version.ref = \"kotlin\" }\n"),
    "gradle/wrapper/gradle-wrapper.properties": (
        "distributionUrl=https\\://services.gradle.org/distributions/gradle-8.11.1-bin.zip\n"),
    "app/build.gradle.kts": (
        "plugins {\n"
        "    alias(libs.plugins.android.application)\n"
        "    alias(libs.plugins.kotlin.android)\n"
        "}\n"
        "\n"
        "android {\n"
        "    namespace = \"com.example.sample\"\n"
        "    compileSdk = 35\n"
        "    defaultConfig {\n"
        "        applicationId = \"com.example.sample\"\n"
        "        minSdk = 24\n"
        "        targetSdk = 35\n"
        "        versionCode = 1\n"
        "        versionName = \"1.0\"\n"
        "    }\n"
        "}\n"),
    "app/src/main/AndroidManifest.xml": (
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n"
        "<manifest xmlns:android=\"http://schemas.android.com/apk/res/android\">\n"
        "    <application android:label=\"Sample\">\n"
        "        <activity android:name=\".MainActivity\" android:exported=\"true\">\n"
        "            <intent-filter>\n"
        "                <action android:name=\"android.intent.action.MAIN\" />\n"
        "                <category android:name=\"android.intent.category.LAUNCHER\" />\n"
        "            </intent-filter>\n"
        "        </activity>\n"
        "    </application>\n"
        "</manifest>\n"),
    "app/src/main/java/com/example/sample/MainActivity.kt": (
        "package com.example.sample\n"
        "\n"
        "import android.app.Activity\n"
        "\n"
        "class MainActivity : Activity()\n"),
}


def write_sample_project(project):
    """Write the minimal sample Android project skeleton. Returns the file count."""
    project = Path(project)
    for rel, text in sorted(SAMPLE_PROJECT.items()):
        path = project.joinpath(*rel.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return len(SAMPLE_PROJECT)


def _count_files(directory):
    return sum(1 for path in Path(directory).rglob("*") if path.is_file())


def _manifest_version(toolkit):
    try:
        data = json.loads((Path(toolkit) / ".claude-plugin" / "plugin.json")
                          .read_text(encoding="utf-8"))
        version = data.get("version") if isinstance(data, dict) else None
    except (OSError, ValueError):
        version = None
    return version if isinstance(version, str) and version else "unknown"


def install_toolkit(source_root, toolkit, project):
    """Copy the toolkit tree cleanly and install its skills and agents into project."""
    shutil.copytree(str(source_root), str(toolkit), symlinks=False,
                    ignore=shutil.ignore_patterns(*COPY_IGNORE))
    version = _manifest_version(toolkit)
    result = maintenance.install(toolkit, project, version)
    problems = maintenance.verify_installation(project)
    return {"copiedFiles": _count_files(toolkit), "installedFiles": result["files"],
            "version": version, "problems": problems,
            "ok": result["status"] == "installed" and not problems}


def _run_aat(toolkit, args, timeout):
    """Run the copied aat.py in isolated mode. Returns (exit code, parsed JSON or None)."""
    argv = [sys.executable, "-I", "-B", str(Path(toolkit) / "scripts" / "aat.py")] + list(args)
    try:
        done = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              stdin=subprocess.DEVNULL, timeout=timeout, check=False,
                              cwd=str(toolkit))
    except subprocess.TimeoutExpired:
        return None, None
    try:
        body = json.loads(done.stdout.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        body = None
    return done.returncode, body if isinstance(body, dict) else None


def _judge(name, code, body):
    """(ok, detail) of one onboarding command's result."""
    if code is None:
        return False, "timed out"
    if body is None:
        return False, "exit %d without a JSON report" % code
    if name == "doctor":
        checks = body.get("checks") or []
        unmet = sorted(c.get("id") for c in checks
                       if c.get("required") and c.get("status") in ("MISSING", "UNSUPPORTED",
                                                                    "UNKNOWN"))
        ok = code in (0, 3) and bool(checks)
        detail = "exit %d, %d check(s), required prerequisite(s) not met: %s" % (
            code, len(checks), ", ".join(unmet) if unmet else "none")
        return ok, detail
    if name == "validate":
        summary = body.get("summary") or {}
        ok = code == 0 and body.get("ok") is True and summary.get("errors") == 0
        return ok, "exit %d, %s error(s), %s warning(s), file set %s" % (
            code, summary.get("errors"), summary.get("warnings"), body.get("fileSet"))
    if name == "inspect":
        gradle = ((body.get("workspace") or {}).get("gradleRoot") or {}).get("status")
        modules = len(body.get("modules") or [])
        ok = code == 0 and gradle == "detected"
        return ok, "exit %d, gradle root %s, %d module(s)" % (code, gradle, modules)
    project = body.get("project") or {}
    steps = body.get("nextSteps") or []
    ok = code == 0 and body.get("ok") is True and project.get("gradleProject") is True \
        and bool(steps)
    return ok, "exit %d, gradle project %s, %d next step(s)%s" % (
        code, "found" if project.get("gradleProject") else "not found", len(steps),
        ": " + steps[0].get("canonical_name", "?") if steps else "")


def evaluate_thresholds(install_seconds, first_result_seconds,
                        install_budget=INSTALL_BUDGET_SECONDS,
                        first_result_budget=FIRST_RESULT_BUDGET_SECONDS):
    """Whether each timing is within its budget. A missing timing is not."""
    install_ok = install_seconds is not None and install_seconds < install_budget
    first_ok = first_result_seconds is not None and first_result_seconds < first_result_budget
    return {"install": {"seconds": install_seconds, "budgetSeconds": install_budget,
                        "withinBudget": install_ok},
            "firstResult": {"seconds": first_result_seconds,
                            "budgetSeconds": first_result_budget,
                            "withinBudget": first_ok},
            "ok": install_ok and first_ok}


def _seconds(value):
    return round(value, 3)


def run_benchmark(root=None, install_budget=INSTALL_BUDGET_SECONDS,
                  first_result_budget=FIRST_RESULT_BUDGET_SECONDS, temp_parent=None,
                  clock=time.perf_counter, timeout=STEP_TIMEOUT):
    """Run the benchmark in a new temporary directory and remove it. Returns the report."""
    root = Path(root) if root else SCRIPTS.parent
    steps = []
    install_seconds = first_result_seconds = None
    temp = tempfile.mkdtemp(prefix="aat-onboarding-", dir=temp_parent)
    work = Path(temp)
    try:
        toolkit, project = work / "toolkit", work / "sample project"
        write_sample_project(project)
        started = clock()
        try:
            installed = install_toolkit(root, toolkit, project)
        except (OSError, shutil.Error, maintenance.InstallError) as exc:
            installed = {"ok": False, "problems": [type(exc).__name__]}
        install_seconds = _seconds(clock() - started)
        if installed["ok"]:
            detail = "%d file(s) copied, %d skill and agent file(s) installed, version %s" % (
                installed["copiedFiles"], installed["installedFiles"], installed["version"])
        else:
            detail = "install failed: %s" % "; ".join(installed["problems"])
        steps.append({"id": "install", "ok": installed["ok"], "seconds": install_seconds,
                      "detail": detail})
        if installed["ok"]:
            for name, args in (
                    ("doctor", ("doctor", "--root", str(project), "--format", "json")),
                    ("validate", ("validate", "--root", str(toolkit), "--format", "json")),
                    ("inspect", ("inspect", "--root", str(project), "--format", "json")),
                    ("start", ("start", "--root", str(project), "--format", "json"))):
                before = clock()
                code, body = _run_aat(toolkit, args, timeout)
                after = clock()
                ok, detail = _judge(name, code, body)
                steps.append({"id": name, "ok": ok, "seconds": _seconds(after - before),
                              "exitCode": code, "detail": detail})
                if not ok:
                    break
            else:
                first_result_seconds = _seconds(after - started)
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    cleaned = not work.exists()
    thresholds = evaluate_thresholds(install_seconds, first_result_seconds,
                                     install_budget, first_result_budget)
    steps_ok = len(steps) == len(STEPS) and all(s["ok"] for s in steps)
    ok = steps_ok and thresholds["ok"] and cleaned
    return {"ok": ok, "verdict": "pass" if ok else "fail",
            "install_seconds": install_seconds,
            "first_result_seconds": first_result_seconds,
            "thresholds": thresholds, "steps": steps, "stepsOk": steps_ok,
            "cleanedUp": cleaned, "offline": True,
            "python": "%d.%d.%d" % sys.version_info[:3], "platform": sys.platform}


def _fmt(value):
    return "not measured" if value is None else "%.3f s" % value


def render_text(report):
    limits = report["thresholds"]
    lines = ["onboarding benchmark %s: install %s (budget %g s), first result %s (budget %g s)"
             % ("passed" if report["ok"] else "failed", _fmt(report["install_seconds"]),
                limits["install"]["budgetSeconds"], _fmt(report["first_result_seconds"]),
                limits["firstResult"]["budgetSeconds"])]
    for step in report["steps"]:
        lines.append("%s %s %s: %s" % ("PASS" if step["ok"] else "FAIL", step["id"],
                                       _fmt(step["seconds"]), step["detail"]))
    for name in STEPS[len(report["steps"]):]:
        lines.append("NOT RUN %s" % name)
    for key, label in (("install", "install"), ("firstResult", "first result")):
        if not limits[key]["withinBudget"]:
            lines.append("budget exceeded or not measured: %s" % label)
    lines.append("python %s on %s; temporary directory %s; nothing was fetched and no "
                 "build was run" % (report["python"], report["platform"],
                                    "removed" if report["cleanedUp"] else "NOT removed"))
    return lines


def _main():
    report = run_benchmark()
    print("\n".join(render_text(report)))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(_main())
