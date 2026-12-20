"""Integration tests of condition D (Dense retrieval identical to B, plus the deterministic evidence Guard).

Everything runs on test doubles at the interface level (canned Dense, fake adapter returning a canned model
output, character counter). No model is called, no inference is run, no real corpus is read. The doubles are
the ones of the condition B tests, so D is exercised through exactly the same wiring as B.
"""

from __future__ import annotations

import ast
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import dataclass, field
from pathlib import Path

from rift_d import guard as guard_module
from scripts import condition_d_metrics as metrics
from scripts import condition_d_pipeline as d_module
from scripts import run_condition_d_validation as runner
from scripts.condition_d_pipeline import ConditionDPipeline, guard_configuration
from scripts.dense_retrieval import ConditionBPipeline
from tests.test_dense_retrieval import CharCounter, FakeDense, SpyGold, make_gold

ROOT = Path(__file__).resolve().parents[1]
REQUEST = "Deux personnes de Lyon à Alger le 2027-02-15, budget 500 EUR par personne. Aller simple."
QUERY_KW = dict(experiment_id="exp-d", query_id="q-1", reference_date="2026-12-18")
KEYS = ["destination", "travellers", "budget_per_person", "indicative_budget_per_person", "currency",
        "departure_after", "arrival_before", "direct_flight", "excluded_suppliers", "profiles", "origin",
        "trip_type", "departure_before", "return_after", "return_before"]


def draft(**kw):
    base = {k: None for k in KEYS}
    base.update(currency="EUR", direct_flight="any", excluded_suppliers=[], profiles=[])
    base.update(kw)
    return base


GOOD = draft(destination="Alger", origin="Lyon", travellers=2, budget_per_person=500, trip_type="one_way",
             departure_after="2027-02-15", departure_before="2027-02-15")
# One invented value (a budget absent from the request) and one copied city: the Guard must reset only these.
INVENTED = draft(destination="Alger", origin="Lyon", travellers=2, budget_per_person=900, trip_type="one_way",
                 departure_after="2027-02-15", departure_before="2027-02-15")


@dataclass
class FakeTrace:
    status: str = "ok"
    prompt_hash: str = "hash"
    selected_demo_ids: tuple = ()
    parsed_output: dict | None = None
    schema_valid: bool = True
    validation_errors: list = field(default_factory=list)
    latency_ms: float = 1.0


class ModelAdapter:
    """Common-adapter double: records every call and returns a canned (already parsed) model output."""

    def __init__(self, log, output=GOOD, status="ok", schema_valid=True):
        self.log, self.output, self.status, self.schema_valid = log, output, status, schema_valid
        self.calls: list[dict] = []

    def run(self, query_text, *, experiment_id, condition, query_id, reference_date, demonstrations=None):
        self.log.append("adapter")
        self.calls.append(dict(query_text=query_text, condition=condition, reference_date=reference_date,
                               demonstrations=demonstrations))
        parsed = copy.deepcopy(self.output) if self.status == "ok" and self.schema_valid else None
        return FakeTrace(self.status, "prompt-hash", tuple(d["example_id"] for d in demonstrations or []),
                         parsed, self.schema_valid)


class SpyGuard:
    """Guard double that records its call and delegates to the real Guard."""

    def __init__(self, log):
        self.log, self.calls = log, []

    def validate(self, draft_, request, examples=(), reference_date=None):
        self.log.append("guard")
        self.calls.append(dict(draft=copy.deepcopy(draft_), request=request, examples=examples,
                               reference_date=reference_date))
        return guard_module.validate(draft_, request, examples, reference_date)

    check_invariant = staticmethod(guard_module.check_invariant)
    guard_identity = staticmethod(guard_module.guard_identity)


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.log: list[str] = []

    def build(self, cls=ConditionDPipeline, *, output=GOOD, status="ok", schema_valid=True, guard=None):
        self.adapter = ModelAdapter(self.log, output, status, schema_valid)
        kwargs = dict(dense=FakeDense(("train-0005", "train-0001", "train-0002"), self.log),
                      gold_source=SpyGold(make_gold(), self.log), token_counter=CharCounter(),
                      adapter=self.adapter, trace_dir=self.temp.name)
        if cls is ConditionDPipeline and guard is not None:
            kwargs["guard_module"] = guard
        self.pipeline = cls(**kwargs)
        return self.pipeline

    def run_query(self, request=REQUEST):
        return self.pipeline.run(request, **QUERY_KW)


class SameAsBTests(Base):
    """D differs from B only by the Guard: same demonstrations, same prompt, same adapter flow."""

    def test_d_is_a_subclass_of_b_and_overrides_no_retrieval_step(self):
        self.assertTrue(issubclass(ConditionDPipeline, ConditionBPipeline))
        own = set(vars(ConditionDPipeline))
        for name in ("dense", "pack", "_persist", "_check_gold_covers_candidates"):
            self.assertNotIn(name, own)
        self.assertEqual(own - {"__module__", "__doc__", "__init__", "from_defaults", "static_description", "run",
                                "__annotations__", "__firstlineno__", "__static_attributes__", "__qualname__"}, set())

    def test_same_demonstrations_and_same_adapter_inputs_as_b(self):
        b = self.build(ConditionBPipeline)
        b_adapter = self.adapter
        b.run(REQUEST, **QUERY_KW)
        b_call = b_adapter.calls[0]
        self.setUp()
        self.build()
        self.run_query()
        d_call = self.adapter.calls[0]
        self.assertEqual(d_call["demonstrations"], b_call["demonstrations"])
        self.assertEqual(d_call["query_text"], b_call["query_text"])
        self.assertEqual(d_call["reference_date"], b_call["reference_date"])
        self.assertEqual((b_call["condition"], d_call["condition"]), ("B", "D"))

    def test_the_label_is_the_only_adapter_difference_and_is_not_in_the_prompt(self):
        from scripts import experiment_adapter

        demos = [{"example_id": "train-0001", "query_text": "x", "gold_output": draft()}]
        b_messages = experiment_adapter.build_messages(REQUEST, "2026-12-18", demos)
        d_messages = experiment_adapter.build_messages(REQUEST, "2026-12-18", demos)
        self.assertEqual(experiment_adapter.prompt_hash(b_messages), experiment_adapter.prompt_hash(d_messages))
        self.assertNotIn('"D"', json.dumps(b_messages))

    def test_the_static_description_equals_bs_apart_from_the_d_only_keys(self):
        from scripts.d_vs_b_analysis import D_ONLY_PIPELINE_KEYS

        b = ConditionBPipeline(dense=FakeDense(("train-0005",), self.log), gold_source=SpyGold(make_gold(), self.log),
                               token_counter=CharCounter(), adapter=ModelAdapter(self.log), trace_dir=self.temp.name)
        d = self.build()
        strip = lambda x: {k: v for k, v in x.items() if k not in D_ONLY_PIPELINE_KEYS}  # noqa: E731
        self.assertEqual(strip(b.static_description()), strip(d.static_description()))
        self.assertEqual(set(d.static_description()) - set(b.static_description()), {"base_condition", "base_retrieval", "spec_source_d", "guard"})

    def test_trace_is_identified_as_d_with_the_guard_identity(self):
        self.build()
        description = self.pipeline.static_description()
        self.assertEqual((description["condition"], description["base_condition"]), ("D", "B"))
        self.assertEqual(description["guard"], guard_configuration())
        self.assertRegex(description["guard"]["guard_sha256"], r"^[0-9a-f]{64}$")
        self.assertFalse(description["guard"]["retrieved_demonstrations_are_evidence"])


class GuardPlacementTests(Base):
    def test_the_guard_runs_after_the_model_and_only_once(self):
        spy = SpyGuard(self.log)
        self.build(guard=spy)
        self.run_query()
        self.assertEqual(self.log[0], "dense")
        self.assertEqual([e for e in self.log if e in ("adapter", "guard")], ["adapter", "guard"])
        self.assertEqual(len(self.adapter.calls), 1)          # the model is called once; the Guard never calls it
        self.assertEqual(len(spy.calls), 1)

    def test_the_guard_receives_the_current_request_the_raw_output_and_the_explicit_reference_date(self):
        spy = SpyGuard(self.log)
        self.build(guard=spy)
        result = self.run_query()
        call = spy.calls[0]
        self.assertEqual(call["request"], REQUEST)
        self.assertEqual(call["draft"], GOOD)
        self.assertEqual(call["reference_date"], "2026-12-18")
        self.assertEqual(call["examples"], result.packed.demonstrations)

    def test_raw_and_guarded_outputs_are_kept_apart_and_differ_only_on_rejected_fields(self):
        self.build(output=INVENTED)
        result = self.run_query()
        self.assertEqual(result.raw_output, INVENTED)
        self.assertEqual(result.guarded_output["budget_per_person"], None)      # reset to the schema unknown value
        changed = [k for k in INVENTED if INVENTED[k] != result.guarded_output[k]]
        self.assertEqual(changed, ["budget_per_person"])
        self.assertEqual(set(result.guard["rejected"]), {"budget_per_person"})
        self.assertEqual(result.guard["clarify"], ["budget_per_person"])
        self.assertEqual(result.guard["invariant_violations"], [])
        self.assertEqual(result.status, "ok")

    def test_a_supported_output_is_returned_unchanged(self):
        self.build()
        result = self.run_query()
        self.assertEqual(result.guarded_output, GOOD)
        self.assertEqual(result.guard["rejected"], {})
        self.assertEqual(result.guard["field_status"]["budget_per_person"], "supported")
        self.assertEqual(result.guard["field_status"]["currency"], "default")     # a default is never a proof

    def test_retrieved_demonstrations_never_change_the_decisions(self):
        demos = [{"example_id": "train-0009", "query_text": "autre", "gold_output": draft(budget_per_person=900)}]
        with_demos = guard_module.validate(INVENTED, REQUEST, demos, "2026-12-18")
        without = guard_module.validate(INVENTED, REQUEST, (), "2026-12-18")
        self.assertEqual(with_demos["accepted"], without["accepted"])
        self.assertEqual(with_demos["field_status"], without["field_status"])
        self.assertEqual(set(with_demos["rejected"]), set(without["rejected"]))
        # The demonstrations only NAME the reason of a rejection that was already decided.
        self.assertEqual(with_demos["rejected"]["budget_per_person"], "copied_from_example")
        self.assertEqual(without["rejected"]["budget_per_person"], "value_not_in_request")


class ErrorHandlingTests(Base):
    def test_a_model_failure_is_not_a_guard_rejection(self):
        self.build(status="schema_invalid", schema_valid=False)
        result = self.run_query()
        self.assertFalse(result.guard_applied)
        self.assertIsNone(result.guard)
        self.assertIsNone(result.raw_output)
        self.assertEqual(result.status, "adapter_schema_invalid")
        row = runner.outcome_row({"id": "q-1", "reference_date": "2026-12-18"}, result=result)
        self.assertEqual(row["error"], "adapter_schema_invalid")
        self.assertFalse(row["guard_applied"])
        summary = metrics.guard_decision_metrics([row])
        self.assertEqual((summary["guard_applied"], summary["guard_not_applied"]), (0, 1))
        self.assertEqual(summary["fields"]["unsupported"], 0)

    def test_a_guard_contract_error_is_surfaced_and_never_repaired(self):
        class Broken(SpyGuard):
            def validate(self, draft_, request, examples=(), reference_date=None):
                result = super().validate(draft_, request, examples, reference_date)
                result["accepted"]["destination"] = "Atlantide"       # changed without being rejected
                return result

        self.build(guard=Broken(self.log))
        result = self.run_query()
        self.assertEqual(result.status, "guard_contract_error")
        self.assertIsNone(result.guarded_output)
        self.assertEqual(result.raw_output, GOOD)                       # the raw output is still available
        self.assertTrue(result.guard["invariant_violations"])
        row = runner.outcome_row({"id": "q-1", "reference_date": "2026-12-18"}, result=result)
        self.assertEqual((row["error"], row["parsed_output"]), ("guard_contract_error", None))

    def test_a_guard_exception_is_a_contract_error_not_a_crash(self):
        class Raising(SpyGuard):
            def validate(self, *a, **k):
                raise RuntimeError("boom")

        self.build(guard=Raising(self.log))
        result = self.run_query()
        self.assertEqual(result.status, "guard_contract_error")
        self.assertIsNone(result.guarded_output)
        self.assertIsNone(result.guard)

    def test_null_and_empty_fields_are_handled(self):
        self.build(output=draft())
        result = self.run_query()
        self.assertEqual(result.guarded_output, draft())
        self.assertEqual(set(result.guard["field_status"].values()), {"empty", "default"})


class RunnerTests(Base):
    RECORD = {"id": "q-1", "reference_date": "2026-12-18"}

    def test_the_official_output_is_the_guarded_one_and_the_row_holds_no_gold(self):
        self.build(output=INVENTED)
        row = runner.outcome_row(self.RECORD, result=self.run_query())
        self.assertEqual(row["parsed_output"]["budget_per_person"], None)
        self.assertEqual(row["raw_output"]["budget_per_person"], 900)
        self.assertIsNone(row["error"])
        for key in row:
            self.assertNotIn("expected", key)
            self.assertNotIn("gold", key)
        json.dumps(row)                                                  # serialisable

    def test_the_manifest_identifies_d_and_the_guard(self):
        self.build()
        parameters = {"system_prompt_sha256": "p", "output_schema_sha256": "s",
                      "pipeline": self.pipeline.static_description()}
        manifest = runner.build_run_manifest_d(
            experiment_id="e", split="validation", dataset_sha256="d" * 64, git_commit="c" * 40,
            model_digest="m", parameters=parameters, retrieval_only=False, runtime={})
        self.assertEqual(manifest["condition"], "D")
        self.assertEqual(manifest["base_condition"], "B")
        self.assertEqual(manifest["guard_sha256"], guard_configuration()["guard_sha256"])

    def test_a_different_guard_is_a_different_run_and_resume_refuses_it(self):
        from scripts.run_condition_c_validation import RunnerError, prepare_run_manifest

        def manifest_for(identity):
            self.build()
            description = self.pipeline.static_description()
            description["guard"] = {**description["guard"], **identity}
            return runner.build_run_manifest_d(
                experiment_id="e", split="validation", dataset_sha256="d" * 64, git_commit="c" * 40,
                model_digest="m", retrieval_only=False, runtime={},
                parameters={"system_prompt_sha256": "p", "output_schema_sha256": "s", "pipeline": description})

        first = manifest_for({})
        second = manifest_for({"guard_sha256": "0" * 64, "guard_version": "d-guard-X"})
        self.assertNotEqual(first["parameters_sha256"], second["parameters_sha256"])
        out = Path(self.temp.name) / "run"
        out.mkdir()
        prepare_run_manifest(out, first, resume=False)
        prepare_run_manifest(out, first, resume=True)                    # same guard: accepted
        with self.assertRaises(RunnerError):
            prepare_run_manifest(out, second, resume=True)               # other guard: refused

    def test_resume_skips_finished_queries(self):
        self.build()
        path = Path(self.temp.name) / "results.jsonl"
        records = [{"id": "q-1", "reference_date": "2026-12-18", "text": REQUEST}]
        runner.run_queries(self.pipeline, records, experiment_id="e", results_path=path, resume=False, log=lambda *_: None)
        calls = len(self.adapter.calls)
        done = runner.run_queries(self.pipeline, records, experiment_id="e", results_path=path, resume=True,
                                  log=lambda *_: None)
        self.assertEqual(len(self.adapter.calls), calls)
        self.assertEqual(list(done), ["q-1"])
        with self.assertRaises(Exception):
            runner.run_queries(self.pipeline, records, experiment_id="e", results_path=path, resume=False,
                               log=lambda *_: None)

    def test_the_test_split_requires_the_explicit_confirmation_and_is_never_read_before(self):
        code = runner.main(["--split", "test", "--source-root", self.temp.name])
        self.assertEqual(code, 2)


class MetricsTests(unittest.TestCase):
    def _row(self, qid, raw, guarded_status, rejected=(), clarify=()):
        field_status = {k: "empty" for k in KEYS}
        field_status.update(currency="default", direct_flight="default", **guarded_status)
        return {"id": qid, "guard_applied": True, "status": "ok", "raw_output": raw,
                "guard": {"field_status": field_status, "rejected": dict(rejected), "clarify": list(clarify),
                          "evidence": {f: {"status": s, "note": "n"} for f, s in guarded_status.items()
                                       if s == "unverified"}}}

    def setUp(self):
        self.reference = {
            "q1": draft(destination="Alger", budget_per_person=500, travellers=2),
            "q2": draft(destination="Rome", budget_per_person=300),
        }
        self.rows = [
            # q1: destination supported+correct, budget supported+correct, travellers unverified+correct
            self._row("q1", draft(destination="Alger", budget_per_person=500, travellers=2),
                      dict(destination="supported", budget_per_person="supported", travellers="unverified")),
            # q2: budget wrong & rejected (true rejection), destination right but rejected (false rejection)
            self._row("q2", draft(destination="Rome", budget_per_person=999),
                      dict(destination="unsupported", budget_per_person="unsupported"),
                      rejected={"destination": "role_mismatch_place", "budget_per_person": "value_not_in_request"},
                      clarify=("destination", "budget_per_person")),
            {"id": "q3", "guard_applied": False, "status": "adapter_schema_invalid", "guard": None},
        ]

    def test_decision_metrics_and_denominators(self):
        m = metrics.guard_decision_metrics(self.rows)
        self.assertEqual((m["queries"], m["guard_applied"], m["guard_not_applied"]), (3, 2, 1))
        self.assertEqual(m["fields"]["evaluable"], 5)                    # 3 supported/unverified + 2 unsupported
        self.assertEqual((m["fields"]["supported"], m["fields"]["unverified"], m["fields"]["unsupported"]), (2, 1, 2))
        self.assertAlmostEqual(m["supported_rate"], 0.4)
        self.assertAlmostEqual(m["unverified_rate"], 0.2)
        self.assertAlmostEqual(m["rejection_rate"], 0.4)
        self.assertEqual(m["evidence_coverage"], m["supported_rate"])    # unverified is never counted as support
        self.assertAlmostEqual(m["clarification_rate"], 0.5)             # 1 of the 2 queries where the Guard ran
        self.assertEqual(m["fields"]["default"], 4)                      # currency + direct_flight, two queries

    def test_reference_metrics(self):
        m = metrics.guard_metrics_against_reference(self.rows, self.reference,
                                                    case_type_by_id={"q1": "a_x", "q2": "b_y"})
        t = m["totals"]
        self.assertEqual(t["counts"]["supported_correct"], 2)
        self.assertEqual(t["counts"]["unverified_correct"], 1)
        self.assertEqual(t["counts"]["unsupported_correct"], 1)          # the false rejection
        self.assertEqual(t["counts"]["unsupported_wrong"], 1)            # the true rejection
        self.assertAlmostEqual(t["false_rejection_rate"], 1 / 4)         # 1 of the 4 correct evaluable raw fields
        self.assertAlmostEqual(t["detection_rate"], 1.0)                 # 1 of the 1 wrong evaluable raw field
        self.assertAlmostEqual(t["false_acceptance_rate"], 0.0)
        self.assertEqual(m["clarification"]["precision"], 1.0)
        self.assertEqual(m["clarification"]["recall"], 1.0)
        self.assertEqual(set(m["by_case_family"]), {"a", "b"})

    def test_unverified_is_never_support_in_the_rates(self):
        row = self._row("q1", draft(travellers=7), dict(travellers="unverified"))
        m = metrics.guard_metrics_against_reference([row], {"q1": draft(travellers=2)})
        self.assertEqual(m["totals"]["false_support_rate"], 0.0)
        self.assertEqual(m["totals"]["unverified_wrong_rate"], 1.0)
        self.assertEqual(m["totals"]["false_acceptance_rate"], 1.0)


class IsolationTests(unittest.TestCase):
    """Static guarantees: the Guard and the pipeline cannot reach the reference answers or the clock."""

    def _imports(self, path):
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add(node.module or "")
                names |= {f"{node.module}.{a.name}" for a in node.names}
        return names

    def test_nothing_that_runs_during_generation_imports_the_reference_metrics_or_the_eval_loaders(self):
        forbidden = ("condition_d_metrics", "load_eval_records", "score_rows", "gold_pass", "perturbations",
                     "corpus_loader", "gold_lookup")
        for path in (ROOT / "rift_d" / "guard.py", ROOT / "scripts" / "condition_d_pipeline.py"):
            joined = " ".join(self._imports(path))
            for name in forbidden:
                self.assertNotIn(name, joined, f"{path.name} imports {name}")

    def test_the_guard_has_no_clock_no_randomness_and_no_io(self):
        source = (ROOT / "rift_d" / "guard.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        modules = self._imports(ROOT / "rift_d" / "guard.py")
        for name in ("today", "now", "utcnow", "time", "random", "environ", "urlopen", "system"):
            self.assertNotIn(name, attributes)
        for name in ("random", "time", "os", "subprocess", "urllib", "socket", "requests"):
            self.assertNotIn(name, modules)
        # The only file access is guard_identity(), which hashes the Guard's own source for the run manifest.
        openers = set()
        for function in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
            for call in (n for n in ast.walk(function) if isinstance(n, ast.Call)):
                if isinstance(call.func, ast.Name) and call.func.id == "open":
                    openers.add(function.name)
        self.assertEqual(openers, {"guard_identity"})

    def test_the_pipeline_never_reads_the_evaluated_query_reference(self):
        import inspect

        parameters = set(inspect.signature(ConditionDPipeline.run).parameters)
        self.assertEqual(parameters, {"self", "query_text", "experiment_id", "query_id", "reference_date"})

    def test_the_test_split_is_never_loaded_by_the_d_modules(self):
        for path in (ROOT / "scripts" / "condition_d_pipeline.py", ROOT / "scripts" / "condition_d_metrics.py",
                     ROOT / "rift_d" / "guard.py"):
            self.assertNotIn("eval_test", path.read_text(encoding="utf-8"))


class DeterminismTests(unittest.TestCase):
    def test_same_input_same_output_across_processes_and_hash_seeds(self):
        script = (
            "import json,sys;sys.path.insert(0,'.');from rift_d.guard import validate;"
            "K=['destination','travellers','budget_per_person','indicative_budget_per_person','currency',"
            "'departure_after','arrival_before','direct_flight','excluded_suppliers','profiles','origin',"
            "'trip_type','departure_before','return_after','return_before'];"
            "d={k:None for k in K};d.update(currency='EUR',direct_flight='any',excluded_suppliers=['Calanqua'],"
            "profiles=[],destination='Rome',origin='Lyon',budget_per_person=500,departure_after='2028-10-23',"
            "departure_before='2028-10-23',trip_type='one_way',travellers=4);"
            "r=validate(d,'Lyon vers Rome pour 4 personnes. Calanqua ne me dérange pas. 500 euros. Départ le 23 octobre.',"
            "(),'2028-03-06');print(json.dumps(r,sort_keys=True,ensure_ascii=False))"
        )
        outputs = set()
        for seed in ("0", "1", "12345"):
            done = subprocess.run([sys.executable, "-B", "-c", script], cwd=ROOT, capture_output=True, text=True,
                                  env={"PYTHONHASHSEED": seed, "PATH": "/usr/bin:/bin"}, check=True)
            outputs.add(done.stdout)
        self.assertEqual(len(outputs), 1)

    def test_unicode_normal_forms_give_the_same_decision(self):
        composed, decomposed = "Départ de Lyon pour Alger. Aller simple.", "De\u0301part de Lyon pour Alger. Aller simple."
        a = guard_module.validate(draft(origin="Lyon", destination="Alger", trip_type="one_way"), composed)
        b = guard_module.validate(draft(origin="Lyon", destination="Alger", trip_type="one_way"), decomposed)
        self.assertEqual(a["field_status"], b["field_status"])
        self.assertEqual(a["rejected"], b["rejected"])


if __name__ == "__main__":
    unittest.main()
