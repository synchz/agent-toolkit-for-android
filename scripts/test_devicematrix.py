"""Tests of the device matrix gate, the privacy scans and the performance comparison."""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import devicematrix as dm  # noqa: E402

REV = "a" * 40
OLD = "b" * 40
MATRIX = [
    {"id": "camera", "requirement": "mandatory-hardware", "apiLevels": [26, 34]},
    {"id": "history", "requirement": "mandatory", "apiLevels": []},
    {"id": "widget", "requirement": "optional", "apiLevels": []},
]


def ev(row, kind="real-device", verdict="passed", api=None, revision=REV):
    return {"rowId": row, "kind": kind, "verdict": verdict, "api": api, "revision": revision}


def full():
    return [ev("camera", api=26), ev("camera", api=34), ev("history", kind="emulator"), ev("widget", kind="unit")]


class MatrixShapeCase(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(dm.check_matrix(MATRIX), [])

    def test_problems(self):
        bad = [{"id": "a", "requirement": "x"}, {"id": "a", "requirement": "mandatory"},
               {"requirement": "optional"}, {"id": "b", "requirement": "optional", "apiLevels": ["26"]}]
        self.assertEqual(len(dm.check_matrix(bad)), 4)


class EvaluateCase(unittest.TestCase):
    def test_everything_proven(self):
        got = dm.evaluate(MATRIX, full(), REV)
        self.assertEqual(got["overall"], "passed")
        self.assertEqual(got["rows"], {"camera": "passed", "history": "passed", "widget": "passed"})

    def test_missing_hardware_proof_blocks(self):
        evidence = [e for e in full() if e["rowId"] != "camera"]
        got = dm.evaluate(MATRIX, evidence, REV)
        self.assertEqual((got["overall"], got["rows"]["camera"]), ("blocked", "blocked"))
        self.assertIn("real device", got["reasons"]["camera"])

    def test_emulator_cannot_stand_in_for_hardware(self):
        evidence = [ev("camera", kind="emulator", api=26), ev("camera", kind="emulator", api=34),
                    ev("history")]
        got = dm.evaluate(MATRIX, evidence, REV)
        self.assertEqual((got["overall"], got["rows"]["camera"]), ("blocked", "blocked"))

    def test_every_required_api_level_is_needed(self):
        evidence = [e for e in full() if not (e["rowId"] == "camera" and e["api"] == 34)]
        got = dm.evaluate(MATRIX, evidence, REV)
        self.assertEqual(got["overall"], "blocked")
        self.assertIn("API 34", got["reasons"]["camera"])

    def test_failed_evidence_fails_the_row_even_next_to_a_pass(self):
        got = dm.evaluate(MATRIX, full() + [ev("camera", api=26, verdict="failed")], REV)
        self.assertEqual((got["overall"], got["rows"]["camera"]), ("failed", "failed"))

    def test_skipped_blocked_and_unavailable_never_pass(self):
        for verdict in ("skipped", "blocked", "unavailable"):
            with self.subTest(verdict):
                evidence = [e for e in full() if e["rowId"] != "history"] + [ev("history", verdict=verdict)]
                self.assertEqual(dm.evaluate(MATRIX, evidence, REV)["overall"], "blocked")

    def test_evidence_for_another_revision_is_not_counted(self):
        evidence = [dict(e, revision=OLD) for e in full()]
        got = dm.evaluate(MATRIX, evidence, REV)
        self.assertEqual(got["overall"], "blocked")
        self.assertIn("another revision", got["reasons"]["history"])

    def test_optional_row_is_pending_and_does_not_block(self):
        evidence = [e for e in full() if e["rowId"] != "widget"]
        got = dm.evaluate(MATRIX, evidence, REV)
        self.assertEqual((got["overall"], got["rows"]["widget"]), ("passed", "pending"))

    def test_failure_outranks_a_block(self):
        evidence = [ev("history", verdict="failed")]
        self.assertEqual(dm.evaluate(MATRIX, evidence, REV)["overall"], "failed")

    def test_empty_evidence_is_blocked_never_passed(self):
        self.assertEqual(dm.evaluate(MATRIX, [], REV)["overall"], "blocked")

    def test_matrix_without_mandatory_rows_is_blocked(self):
        optional = [{"id": "widget", "requirement": "optional", "apiLevels": []}]
        for name, matrix, evidence in (("empty", [], []), ("optional only", optional, []),
                                       ("optional proven", optional, [ev("widget", kind="unit")])):
            with self.subTest(name):
                got = dm.evaluate(matrix, evidence, REV)
                self.assertEqual(got["overall"], "blocked")
                self.assertIn("no mandatory rows", got["overallReason"])

    def test_passing_mandatory_row_still_passes(self):
        got = dm.evaluate(MATRIX, full(), REV)
        self.assertEqual((got["overall"], got["overallReason"]), ("passed", ""))
        one = [{"id": "history", "requirement": "mandatory", "apiLevels": []}]
        self.assertEqual(dm.evaluate(one, [ev("history", kind="emulator")], REV)["overall"],
                         "passed")


MANIFEST = """<manifest xmlns:android="http://schemas.android.com/apk/res/android">
  <uses-permission android:name="android.permission.CAMERA"/>
  <uses-permission android:name="android.permission.INTERNET"/>
  <application android:allowBackup="true" android:usesCleartextTraffic="true">
    <activity android:name=".Main" android:exported="true">
      <intent-filter><category android:name="android.intent.category.LAUNCHER"/></intent-filter>
    </activity>
    <activity android:name=".Link"><intent-filter><action android:name="x"/></intent-filter></activity>
    <service android:name=".Sync" android:exported="true"/>
    <receiver android:name=".Safe" android:exported="true" android:permission="p.SEND"/>
    <provider android:name=".Files" android:exported="false"/>
  </application>
</manifest>"""


class ManifestCase(unittest.TestCase):
    def kinds(self, text=MANIFEST, **kwargs):
        return {(f["kind"], f["name"]) for f in dm.scan_manifest(text, **kwargs)}

    def test_findings(self):
        found = self.kinds()
        for expected in (("unjustified-permission", "CAMERA"), ("cleartext-traffic", "application"),
                         ("backup-enabled", "application"), ("exported-not-declared", ".Link"),
                         ("exported-without-permission", ".Sync")):
            self.assertIn(expected, found)

    def test_launcher_permissioned_and_private_components_are_fine(self):
        names = {n for _, n in self.kinds()}
        self.assertTrue({".Main", ".Safe", ".Files"}.isdisjoint(names))

    def test_justified_permission(self):
        self.assertNotIn(("unjustified-permission", "CAMERA"), self.kinds(justified_permissions=["CAMERA"]))

    def test_debuggable_is_an_error(self):
        text = MANIFEST.replace('android:allowBackup="true"', 'android:debuggable="true"')
        got = [f for f in dm.scan_manifest(text) if f["kind"] == "debuggable"]
        self.assertEqual([f["severity"] for f in got], ["error"])

    def test_unreadable_manifest(self):
        self.assertEqual(dm.scan_manifest("<manifest")[0]["kind"], "unreadable-manifest")

    def test_manifest_with_a_dtd_is_refused_unparsed(self):
        for prefix in ('<!DOCTYPE manifest [<!ENTITY a "x">]>\n', '<!ENTITY a "x">\n'):
            with self.subTest(prefix=prefix):
                self.assertEqual(dm.scan_manifest(prefix + MANIFEST),
                                 [{"severity": "error", "kind": "unreadable-manifest", "name": ""}])


class LogCase(unittest.TestCase):
    SECRET_LINES = ["user alice@example.com signed in", "Authorization: Bearer abcdefghijklmnop1234",
                    "api_key=sk_live_123456", "token: abcdef0123456789abcdef0123456789abcd",
                    "call +1 (555) 123-4567"]

    def test_each_leak_is_found_without_returning_the_text(self):
        found = dm.scan_text("\n".join(self.SECRET_LINES))
        self.assertEqual({f["kind"] for f in found} >= {"email", "bearer-token", "api-key", "phone"}, True)
        self.assertNotIn("alice", str(found))
        self.assertEqual(sorted({f["line"] for f in found}), [1, 2, 3, 4, 5])

    def test_clean_text(self):
        self.assertEqual(dm.scan_text("session 7 finished in 25 minutes\nsynced 3 records"), [])

    def test_redactor_check(self):
        good = lambda t: "[redacted]"  # noqa: E731
        bad = lambda t: t.replace("alice", "a")  # noqa: E731
        self.assertEqual(dm.check_redactor(good, self.SECRET_LINES), [])
        self.assertIn("email", dm.check_redactor(bad, self.SECRET_LINES))


class PerfCase(unittest.TestCase):
    BASE = [100] * 12

    def test_pass_and_fail_by_median(self):
        self.assertEqual(dm.compare_perf(self.BASE, [105] * 12)["verdict"], "passed")
        got = dm.compare_perf(self.BASE, [130] * 12)
        self.assertEqual((got["verdict"], got["changePct"]), ("failed", 30.0))

    def test_too_few_samples_is_pending(self):
        self.assertEqual(dm.compare_perf(self.BASE, [100] * 3)["verdict"], "pending")
        self.assertEqual(dm.compare_perf([], [])["verdict"], "pending")

    def test_one_outlier_does_not_decide(self):
        self.assertEqual(dm.compare_perf(self.BASE, [100] * 11 + [900])["verdict"], "passed")

    def test_higher_is_better_metric(self):
        self.assertEqual(dm.compare_perf(self.BASE, [70] * 12, lower_is_better=False)["verdict"], "failed")
        self.assertEqual(dm.compare_perf(self.BASE, [70] * 12)["verdict"], "passed")

    def test_bad_samples_and_zero_baseline(self):
        self.assertEqual(dm.compare_perf(self.BASE, ["x"] * 12)["verdict"], "failed")
        self.assertEqual(dm.compare_perf([0] * 12, [1] * 12)["verdict"], "pending")


class ManualCase(unittest.TestCase):
    def test_uncovered_manual_checks_are_disclosed(self):
        self.assertEqual(set(dm.manual_checks_required(["contrast"])), {"talkback", "large-text", "rtl"})
        self.assertEqual(dm.manual_checks_required(list(dm.MANUAL_CHECKS)), {})


if __name__ == "__main__":
    unittest.main()
