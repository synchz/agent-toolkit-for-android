"""Tests of the delivery records and the rules between them."""

import copy
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import contracts  # noqa: E402

FIXTURES = HERE / "fixtures" / "contracts"
SCHEMAS = HERE.parent / "schemas" / "records"


def load(name):
    return json.loads((FIXTURES / (name + ".json")).read_text(encoding="utf-8"))


class FixtureCase(unittest.TestCase):
    def test_every_example_is_valid(self):
        for name, kind in (("workitem-feature", "workitem"), ("workitem-bug", "workitem"),
                           ("workitem-blocked", "workitem"), ("run", "run"),
                           ("evidence", "evidence"), ("policy", "policy"),
                           ("taskspec-feature", "taskspec"), ("taskspec-bug", "taskspec"),
                           ("clarification-open", "clarification"),
                           ("clarification-answered", "clarification")):
            with self.subTest(name):
                self.assertEqual(contracts.shape_problems(kind, load(name)), [])

    def test_committed_schemas_match_the_field_tables(self):
        self.assertEqual({p.name for p in SCHEMAS.iterdir()},
                         {k + ".v1.schema.json" for k in contracts.KINDS})
        for kind in contracts.KINDS:
            with self.subTest(kind):
                text = (SCHEMAS / (kind + ".v1.schema.json")).read_text(encoding="utf-8")
                self.assertEqual(json.loads(text), contracts.json_schema(kind))

    def test_unknown_missing_and_mistyped_fields(self):
        item = load("workitem-bug")
        self.assertTrue(contracts.shape_problems("workitem", dict(item, extra=1)))
        del item["title"]
        self.assertTrue(contracts.shape_problems("workitem", item))
        item = dict(load("workitem-bug"), revision=True)
        self.assertTrue(contracts.shape_problems("workitem", item))
        item = dict(load("workitem-bug"), schemaVersion=2)
        self.assertTrue(contracts.shape_problems("workitem", item))
        self.assertTrue(contracts.shape_problems("nothing", {}))
        self.assertTrue(contracts.shape_problems("run", []))


class ClarificationRecordCase(unittest.TestCase):
    def test_nullable_fields_and_answered_attribution(self):
        record = load("clarification-open")
        self.assertIsNone(record["answered_by"])
        self.assertEqual(contracts.shape_problems("clarification", record), [])
        answered = dict(record, status="answered")
        self.assertIn("clarification.answered_by: required when status is answered",
                      contracts.shape_problems("clarification", answered))
        self.assertEqual(contracts.shape_problems("clarification",
                                                  load("clarification-answered")), [])

    def test_unions_enums_and_patterns(self):
        record = load("clarification-answered")
        for change in ({"answer": 3}, {"answer": {"option_id": "x"}}, {"options": [1]},
                       {"respondent_role": "admin"}, {"answered_by": "toolkit"},
                       {"answer_timestamp": "yesterday"}, {"category": "other"},
                       {"source_of_ambiguity": "other"}, {"status": "closed"},
                       {"requirement_digest": "x"}, {"requirement_revision": 0}):
            with self.subTest(change):
                self.assertTrue(contracts.shape_problems("clarification",
                                                         dict(record, **change)))
        ok = dict(record, answer={"option_id": "queue-server-wins", "text": None})
        self.assertEqual(contracts.shape_problems("clarification", ok), [])

    def test_a_respondent_with_a_trailing_newline_is_rejected(self):
        record = load("clarification-answered")
        for field in ("answered_by", "authorized_respondent"):
            with self.subTest(field):
                self.assertEqual(contracts.shape_problems(
                    "clarification", dict(record, **{field: "owner:example"})), [])
                self.assertTrue(contracts.shape_problems(
                    "clarification", dict(record, **{field: "owner:example\n"})))
        self.assertIsNone(contracts.RESPONDENT.fullmatch("owner:example\n"))

    def test_the_schema_states_the_answered_rule(self):
        schema = contracts.json_schema("clarification")
        rule = schema["allOf"][0]
        self.assertEqual(rule["if"]["properties"]["status"], {"const": "answered"})
        self.assertEqual(sorted(rule["then"]["properties"]),
                         sorted(contracts.ANSWERED_REQUIRED))
        self.assertEqual(schema["properties"]["respondent_role"]["enum"],
                         ["owner", "delegated_architect", None])

    def test_requirement_binding(self):
        expected = contracts.requirement_binding(2, "a" * 64)
        self.assertEqual(contracts.requirement_binding_problems(dict(expected), expected), [])
        cases = {"not bound": {}, "stale": contracts.requirement_binding(1, "a" * 64),
                 "unknown": contracts.requirement_binding(3, "a" * 64),
                 "does not match": contracts.requirement_binding(2, "b" * 64),
                 "positive integer": {"requirementRevision": True,
                                      "requirementDigest": "a" * 64}}
        for text, record in cases.items():
            with self.subTest(text):
                self.assertTrue(any(text in p for p in
                                    contracts.requirement_binding_problems(record, expected)))

    def test_waiting_for_input_pauses_and_resumes(self):
        self.assertEqual(contracts.transition("running", "waiting_for_input"),
                         "waiting_for_input")
        self.assertEqual(contracts.transition("waiting_for_input", "running"), "running")
        with self.assertRaises(ValueError):
            contracts.transition("closed", "waiting_for_input")


class WorkItemCase(unittest.TestCase):
    def test_scope_hash_must_match(self):
        item = load("workitem-feature")
        self.assertEqual(contracts.check_workitem(item), [])
        item["criteria"][0]["text"] = "changed"
        self.assertTrue(any("scopeHash" in p for p in contracts.check_workitem(item)))

    def test_criteria_are_required_and_unique(self):
        item = load("workitem-bug")
        item["criteria"] = []
        item["scopeHash"] = contracts.scope_hash(item["title"], [])
        self.assertTrue(any("at least one" in p for p in contracts.check_workitem(item)))
        item = load("workitem-feature")
        item["criteria"][1]["id"] = "C1"
        item["scopeHash"] = contracts.scope_hash(item["title"], item["criteria"])
        self.assertTrue(any("duplicate" in p for p in contracts.check_workitem(item)))


class TaskSpecCase(unittest.TestCase):
    def setUp(self):
        self.item = load("workitem-feature")
        self.task = load("taskspec-feature")
        self.policy = load("policy")

    def problems(self):
        return contracts.check_taskspec(self.task, self.item, self.policy)

    def test_valid(self):
        self.assertEqual(self.problems(), [])

    def test_stale_revision_and_scope(self):
        self.item["revision"] = 2
        self.assertTrue(any("stale" in p for p in self.problems()))
        self.item["scopeHash"] = "f" * 64
        self.assertTrue(any("scopeHash" in p for p in self.problems()))

    def test_unknown_criterion_and_missing_check(self):
        self.task["criteria"].append("C9")
        self.assertTrue(any("unknown criterion C9" in p for p in self.problems()))
        self.task["criteria"].remove("C9")
        self.task["checks"].pop()
        self.assertTrue(any("C2 has no test" in p for p in self.problems()))

    def test_forbidden_and_unsafe_paths(self):
        for path in (".github/workflows/ci.yml", "keys/release.jks", ".github"):
            with self.subTest(path):
                self.task["allowedPaths"] = [path]
                self.assertTrue(any("forbidden" in p for p in self.problems()))
        for path in ("/etc/passwd", "../outside", "a/../../b", "C:/x", "a\\b"):
            with self.subTest(path):
                self.task["allowedPaths"] = [path]
                self.assertTrue(self.problems())
        self.task["allowedPaths"] = []
        self.assertTrue(self.problems())

    def test_tools_and_budget_against_policy(self):
        self.task["tools"] = ["shell"]
        self.task["budget"]["maxAttempts"] = 9
        found = self.problems()
        self.assertTrue(any("shell" in p for p in found))
        self.assertTrue(any("maxAttempts" in p for p in found))

    def test_wrong_work_item(self):
        self.item["id"] = "OTHER"
        self.assertTrue(any("different work item" in p for p in self.problems()))


class GraphCase(unittest.TestCase):
    def tasks(self):
        first = load("taskspec-feature")
        second = copy.deepcopy(first)
        second.update(id="TASK-2", allowedPaths=["docs/"], dependencies=["TASK-1"])
        return first, second

    def test_acyclic_disjoint_graph_is_clean(self):
        self.assertEqual(contracts.check_graph(list(self.tasks())), [])

    def test_cycle_unknown_dependency_and_duplicate(self):
        first, second = self.tasks()
        first["dependencies"] = ["TASK-2"]
        self.assertTrue(any("cycle" in p for p in contracts.check_graph([first, second])))
        second["dependencies"] = ["GONE"]
        first["dependencies"] = []
        self.assertTrue(any("unknown task" in p for p in contracts.check_graph([first, second])))
        self.assertTrue(any("duplicate" in p for p in contracts.check_graph([first, first])))

    def test_overlapping_paths_need_an_order(self):
        first, second = self.tasks()
        second["allowedPaths"] = ["app/src/main/feature/"]
        second["dependencies"] = []
        self.assertTrue(any("both own" in p for p in contracts.check_graph([first, second])))
        second["dependencies"] = ["TASK-1"]
        self.assertEqual(contracts.check_graph([first, second]), [])


class HandoffKindsCase(unittest.TestCase):
    """The contract types of agent handoff sections are existing record
    kinds (docs/decisions/002, DEC-05), and recommendations never become
    task dependencies."""

    def test_handoff_kinds_are_existing_record_kinds(self):
        self.assertLessEqual(set(contracts.HANDOFF_KINDS), set(contracts.KINDS))
        self.assertNotIn("run-event", contracts.HANDOFF_KINDS)
        self.assertNotIn("run", contracts.HANDOFF_KINDS)
        self.assertEqual(len(set(contracts.HANDOFF_KINDS)), len(contracts.HANDOFF_KINDS))

    def test_registry_copy_agrees(self):
        import registry
        self.assertEqual(registry.HANDOFF_CONTRACT_TYPES, contracts.HANDOFF_KINDS)

    def test_catalog_inputs_are_handoff_kinds_with_a_schema(self):
        catalog = json.loads((HERE.parent / "catalog" / "agent-wiring.v1.json")
                             .read_text(encoding="utf-8"))
        for record in catalog["agents"]:
            with self.subTest(agent=record["agent"]):
                self.assertTrue(record["acceptedInputs"])
                for kind in record["acceptedInputs"]:
                    self.assertIn(kind, contracts.HANDOFF_KINDS)
                    self.assertTrue((SCHEMAS / (kind + ".v1.schema.json")).is_file())

    def test_a_repair_cycle_as_task_dependencies_is_still_rejected(self):
        # A coordinator may send a review back to a fixer and the fix back
        # to a reviewer, but each round is a new task; a plan whose tasks
        # depend on each other in a cycle stays invalid.
        fix = load("taskspec-bug")
        review = copy.deepcopy(fix)
        review.update(id="TASK-REVIEW", allowedPaths=["docs/review/"],
                      dependencies=[fix["id"]])
        fix["dependencies"] = ["TASK-REVIEW"]
        self.assertTrue(any("cycle" in p for p in contracts.check_graph([fix, review])))
        fix["dependencies"] = []
        self.assertEqual(contracts.check_graph([fix, review]), [])


class RequiredReviewCase(unittest.TestCase):
    def test_the_declaration_is_validated(self):
        self.assertEqual(contracts.REQUIRED_REVIEW_ROLES, ("security-reviewer",))
        self.assertEqual(contracts.required_review_problems([]), [])
        self.assertEqual(contracts.required_review_problems(["security-reviewer"]), [])
        cases = {"must be a list": "security-reviewer",
                 "supported mandatory review": ["reviewer"],
                 "twice": ["security-reviewer", "security-reviewer"]}
        for text, value in cases.items():
            with self.subTest(text):
                self.assertIn(text, contracts.required_review_problems(value)[0])
        self.assertIn("writing workflow",
                      contracts.required_review_problems(["security-reviewer"], writes=False)[0])

    def test_runtime_names_the_same_reviews(self):
        import runtime
        self.assertEqual(tuple(runtime.REQUIRED_REVIEWS), contracts.REQUIRED_REVIEW_ROLES)

    def test_no_record_schema_gained_a_field(self):
        # DEC-05: the declaration lives in orchestrator plans; version 1
        # records keep their meaning, so their schemas are unchanged.
        for kind in contracts.KINDS:
            with self.subTest(kind):
                self.assertNotIn("requiredReviews", json.dumps(contracts.json_schema(kind)))


class EvidenceCase(unittest.TestCase):
    def setUp(self):
        self.task = load("taskspec-bug")
        self.good = load("evidence")
        self.sha = self.good["revision"]

    def problems(self, *records):
        return contracts.check_evidence(self.task, list(records), self.sha)

    def test_passed_evidence_at_the_tested_revision(self):
        self.assertEqual(self.problems(self.good), [])

    def test_no_evidence_fails(self):
        self.assertTrue(self.problems())

    def test_stale_revision_never_passes(self):
        self.assertTrue(self.problems(dict(self.good, revision="d" * 40)))

    def test_only_passed_counts(self):
        for verdict in ("failed", "blocked", "skipped", "unavailable"):
            with self.subTest(verdict):
                self.assertTrue(self.problems(dict(self.good, verdict=verdict)))

    def test_zero_executed_tests_or_nonzero_exit_never_passes(self):
        self.assertTrue(self.problems(dict(self.good, executedTests=0)))
        self.assertTrue(self.problems(dict(self.good, exitCode=1)))

    def test_a_build_command_without_the_sealed_kind_still_needs_a_test(self):
        for task in (":app:assembleDebug", ":app:lintDebug", "test",
                     ":app:testDebugUnitTest", ":core:domain:test"):
            with self.subTest(task):
                record = dict(self.good, command="./gradlew " + task, executedTests=0)
                self.assertTrue(self.problems(record))
                self.assertFalse(contracts.is_build_record(record))

    def test_the_relaxed_minimum_needs_the_sealed_kind_and_a_build_command(self):
        for task in (":app:assembleDebug", ":app:lintDebug"):
            with self.subTest(task):
                self.assertTrue(contracts.is_build_record(
                    {"command": "./gradlew " + task, "taskKind": "build"}))
        for record in ({"command": "./gradlew :app:test", "taskKind": "build"},
                       {"command": "./gradlew :app:lintDebug", "taskKind": "test"},
                       {"command": "./gradlew :app:lintDebug"}):
            with self.subTest(record):
                self.assertFalse(contracts.is_build_record(record))

    def test_a_task_kind_field_is_not_part_of_the_contract_record(self):
        record = dict(self.good, command="./gradlew :app:lintDebug", executedTests=0,
                      taskKind="build")
        self.assertTrue(self.problems(record))

    def test_malformed_record_is_ignored(self):
        self.assertTrue(self.problems(dict(self.good, extra=1)))

    def test_manual_check_needs_no_tests(self):
        task = load("taskspec-bug")
        task["checks"][0]["kind"] = "manual"
        record = dict(self.good, executedTests=0, exitCode=0)
        self.assertEqual(contracts.check_evidence(task, [record], self.sha), [])


class TransitionCase(unittest.TestCase):
    def test_forward_path(self):
        state = "received"
        for nxt in ("refined", "ready", "designed", "planned", "running",
                    "integrated", "verified", "in_review", "merged",
                    "released", "observed", "closed"):
            state = contracts.transition(state, nxt)
        self.assertEqual(state, "closed")

    def test_invalid_transitions(self):
        for old, new in (("received", "running"), ("running", "verified"),
                         ("planned", "merged"), ("closed", "running"),
                         ("cancelled", "running"), ("running", "nonsense")):
            with self.subTest((old, new)), self.assertRaises(ValueError):
                contracts.transition(old, new)

    def test_pause_cancel_and_resume(self):
        for state in ("received", "running", "in_review", "observed"):
            for nxt in ("cancelled", "needs_input", "waiting_approval", "blocked"):
                self.assertEqual(contracts.transition(state, nxt), nxt)
        self.assertEqual(contracts.transition("waiting_approval", "running"), "running")
        with self.assertRaises(ValueError):
            contracts.transition("cancelled", "needs_input")

    def test_review_findings_return_to_running(self):
        self.assertEqual(contracts.transition("in_review", "running"), "running")


class TaskPathsCase(unittest.TestCase):
    def test_lists_of_strings_are_returned_as_new_lists(self):
        given = ["app/", "core/"]
        got = contracts.task_paths({"id": "T1", "allowedPaths": given})
        self.assertEqual(got, given)
        self.assertIsNot(got, given)
        self.assertEqual(contracts.task_paths({"id": "T1", "paths": ["x/"]}), ["x/"])
        self.assertEqual(contracts.task_paths({"id": "T1"}), [])
        self.assertEqual(contracts.task_paths({"id": "T1", "allowedPaths": []}), [])

    def test_values_that_are_not_a_list_of_strings_are_refused(self):
        for value in (None, "app/", "", 3, True, ("app/",), {"app/": 1}, ["app/", 3],
                      [None], [["app/"]]):
            for key in ("allowedPaths", "paths"):
                with self.subTest((key, value)):
                    with self.assertRaisesRegex(ValueError,
                                                "%s must be a list of strings" % key):
                        contracts.task_paths({"id": "T1", key: value})

    def test_a_bad_legacy_field_is_refused_even_beside_a_good_one(self):
        with self.assertRaisesRegex(ValueError, "paths must be a list of strings"):
            contracts.task_paths({"id": "T1", "allowedPaths": ["a/"], "paths": "a/"})

    def test_differing_fields_are_still_refused(self):
        with self.assertRaisesRegex(ValueError, "different values"):
            contracts.task_paths({"id": "T1", "allowedPaths": ["a/"], "paths": ["b/"]})


class MigrationCase(unittest.TestCase):
    def old(self):
        return {"id": "ITEM-1", "source": "s", "sourceId": "1", "revision": 1,
                "title": "T", "criteria": ["first", "second"]}

    def test_version_zero_work_item(self):
        old = self.old()
        before = copy.deepcopy(old)
        new = contracts.migrate("workitem", old)
        self.assertEqual(old, before)
        self.assertEqual(contracts.check_workitem(new), [])
        self.assertEqual([c["id"] for c in new["criteria"]], ["C1", "C2"])

    def test_current_version_is_returned_unchanged(self):
        item = load("workitem-bug")
        self.assertEqual(contracts.migrate("workitem", item), item)

    def test_unknown_version_is_refused(self):
        for record in (dict(self.old(), schemaVersion=7), []):
            with self.assertRaises(ValueError):
                contracts.migrate("workitem", record)


if __name__ == "__main__":
    unittest.main()
