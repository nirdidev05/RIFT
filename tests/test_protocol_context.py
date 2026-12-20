"""Context-window contract: explicit num_ctx, blocking check, same guard for A, B and C. No model, no test split."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import experiment_adapter, model_setup
from scripts import protocol_context as ctx

SCHEMA = {"type": "object"}
MESSAGES = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]


class CharCounter:
    """Deterministic stand-in for the GGUF counter: one token per character."""

    def count_tokens(self, text):
        return len(text)


class BrokenCounter:
    def count_tokens(self, text):
        raise RuntimeError("tokenizer crashed")


def needed(messages=MESSAGES, schema=SCHEMA, counter=CharCounter()):
    return ctx.count_prompt_tokens(messages, schema, counter)["prompt_tokens"]


class ContextCheckTests(unittest.TestCase):
    def test_configuration_is_explicit_and_compatible_with_the_model(self):
        configuration = ctx.context_configuration()
        self.assertIsInstance(configuration["num_ctx"], int)
        self.assertLessEqual(configuration["num_ctx"], configuration["model_native_context"])
        self.assertEqual(configuration["num_predict"], configuration["reserved_generation_tokens"])  # cap = reserve
        self.assertEqual(ctx.NUM_PREDICT, 1024)
        self.assertGreater(configuration["num_ctx"], configuration["reserved_generation_tokens"])

    def test_below_exactly_at_and_above_the_limit(self):
        prompt = needed()
        reserved = 10
        below = ctx.check_context(MESSAGES, SCHEMA, CharCounter(), num_ctx=prompt + reserved + 1, reserved=reserved)
        self.assertTrue(below["fits"])
        exact = ctx.check_context(MESSAGES, SCHEMA, CharCounter(), num_ctx=prompt + reserved, reserved=reserved)
        self.assertTrue(exact["fits"])
        self.assertEqual(exact["required_tokens"], prompt + reserved)
        with self.assertRaisesRegex(ctx.ContextBudgetError, f"needs {prompt} tokens .* num_ctx {prompt + reserved - 1}"):
            ctx.check_context(MESSAGES, SCHEMA, CharCounter(), num_ctx=prompt + reserved - 1, reserved=reserved)

    def test_overflow_is_a_setup_error_so_the_adapter_records_a_failed_generation(self):
        self.assertTrue(issubclass(ctx.ContextBudgetError, model_setup.SetupError))

    def test_tokenizer_failure_is_never_swallowed(self):
        with self.assertRaisesRegex(RuntimeError, "tokenizer crashed"):
            ctx.check_context(MESSAGES, SCHEMA, BrokenCounter())

    def test_chat_prompt_follows_the_qwen_template_and_rejects_unknown_roles(self):
        self.assertEqual(ctx.render_chat_prompt(MESSAGES),
                         "<|im_start|>system\ns<|im_end|>\n<|im_start|>user\nu<|im_end|>\n<|im_start|>assistant\n")
        with self.assertRaises(ValueError):
            ctx.render_chat_prompt([{"role": "tool", "content": "x"}])


class GuardedApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.log = Path(self.temp.name) / "context_checks.jsonl"
        self.sent: list = []

    def real_api(self, path, payload=None, *args, **kwargs):
        self.sent.append((path, payload))
        return {"ok": True}

    def payload(self, messages=MESSAGES):
        return {"model": "m", "messages": messages, "format": SCHEMA, "options": {"temperature": 0}, "stream": False}

    def test_num_ctx_is_injected_and_the_original_payload_is_untouched(self):
        api = ctx.guarded_api(self.real_api, CharCounter(), num_ctx=500, reserved=10, log_path=self.log)
        original = self.payload()
        api("/api/chat", original)
        self.assertEqual(self.sent[0][1]["options"], {"temperature": 0, "num_ctx": 500, "num_predict": 10})  # cap = reserve
        self.assertEqual(original["options"], {"temperature": 0})
        entry = json.loads(self.log.read_text().splitlines()[0])
        self.assertTrue(entry["fits"])
        self.assertEqual(entry["prompt_tokens"], needed())

    def test_overflow_blocks_before_the_request_is_sent_and_is_logged(self):
        api = ctx.guarded_api(self.real_api, CharCounter(), num_ctx=20, reserved=10, log_path=self.log)
        with self.assertRaises(ctx.ContextBudgetError):
            api("/api/chat", self.payload())
        self.assertEqual(self.sent, [])
        self.assertFalse(json.loads(self.log.read_text().splitlines()[0])["fits"])
        self.assertEqual(ctx.summarize_log(self.log)["rejected_requests"], 1)

    def test_other_endpoints_pass_through_unchanged(self):
        api = ctx.guarded_api(self.real_api, CharCounter(), num_ctx=1, reserved=1)
        api("/api/tags", None)
        self.assertEqual(self.sent, [("/api/tags", None)])

    def test_a_real_adapter_call_that_does_not_fit_never_reaches_ollama(self):
        calls: list = []
        guarded = ctx.guarded_api(lambda *a, **k: calls.append(a) or {}, CharCounter(), num_ctx=100, reserved=10, log_path=self.log)
        adapter = experiment_adapter.ExperimentAdapter(Path(self.temp.name) / "traces")
        with (
            patch.object(model_setup, "configured_model", return_value=model_setup.MANIFEST["ollama_name"]),
            patch.object(model_setup, "check_runtime", return_value="ollama"),
            patch.object(model_setup, "verify_registered_model", return_value={}),
            patch.object(model_setup, "api", guarded),
        ):
            trace = adapter.run("Lyon Alger", experiment_id="e", condition="A", query_id="q",
                                reference_date="2026-12-18", demonstrations=[])
        self.assertEqual(calls, [])
        self.assertEqual(trace.status, "provider_error")
        self.assertIn("ContextBudgetError", " ".join(trace.validation_errors))
        self.assertIn("never truncated", " ".join(trace.validation_errors))

    def test_the_same_guard_and_the_same_num_ctx_serve_a_b_and_c(self):
        demo = {"example_id": "train-0001", "query_text": "q", "gold_output": {"destination": "Alger"}}
        sent_options = {}
        for condition, demos in (("A", []), ("B", [demo]), ("C", [demo, dict(demo, example_id="train-0002")])):
            seen: list = []
            api = ctx.guarded_api(lambda p, payload=None, *a, **k: seen.append(payload) or {}, CharCounter(),
                                  num_ctx=10**6, reserved=ctx.RESERVED_GENERATION_TOKENS)
            api("/api/chat", {"messages": experiment_adapter.build_messages("Lyon Alger", "2026-12-18", demos),
                              "format": experiment_adapter.OUTPUT_SCHEMA, "options": {}})
            sent_options[condition] = seen[0]["options"]["num_ctx"]
        self.assertEqual(set(sent_options.values()), {10**6})
        # the pipeline of A hands the adapter no demonstrations, so the check sees the A prompt only
        self.assertNotIn("Selected demonstrations", experiment_adapter.build_messages("x", "2026-12-18", [])[1]["content"])


class ResponseLoggingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.log = Path(self.temp.name) / "context_checks.jsonl"

    def call(self, response=None, error=None):
        def real(path, payload=None, *a, **k):
            if error:
                raise error
            return response
        api = ctx.guarded_api(real, CharCounter(), num_ctx=5000, reserved=10, log_path=self.log)
        return api("/api/chat", {"messages": MESSAGES, "format": SCHEMA, "options": {}})

    def entries(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_the_answers_own_counters_are_logged_next_to_the_request(self):
        self.call({"done_reason": "stop", "prompt_eval_count": 30, "eval_count": 7, "message": {"content": "{}"}})
        request, response = self.entries()
        self.assertEqual((request["type"], response["type"]), ("request", "response"))
        self.assertEqual((response["done_reason"], response["prompt_eval_count"], response["eval_count"]), ("stop", 30, 7))
        self.assertEqual(response["messages_sha256"], request["messages_sha256"])
        summary = ctx.summarize_log(self.log)
        self.assertEqual((summary["responses_logged"], summary["violations"], summary["max_total_tokens"]), (1, 0, 37))

    def test_a_failed_call_is_logged_as_an_api_error(self):
        with self.assertRaises(OSError):
            self.call(error=OSError("connection refused"))
        self.assertEqual([e["type"] for e in self.entries()], ["request", "api_error"])
        self.assertEqual(ctx.summarize_log(self.log)["api_errors"], 1)

    def test_violations_are_computed_from_the_file_alone(self):
        n = needed()
        self.call({"done_reason": "length", "prompt_eval_count": 10, "eval_count": 5})            # cut
        self.call({"done_reason": "stop", "prompt_eval_count": 4000, "eval_count": 2000})         # beyond the window
        self.call({"done_reason": "stop", "prompt_eval_count": n + 5, "eval_count": 1})           # count not an upper bound
        self.call({"done_reason": "stop"})                                                         # no counters: reported only
        summary = ctx.summarize_log(self.log)
        self.assertEqual(summary["violations"], 4)  # cut; window exceeded (+ not an upper bound); not an upper bound
        self.assertEqual(summary["responses_without_token_counts"], 1)
        self.assertEqual(summary["done_reasons"], {"length": 1, "stop": 3})


class CommandLineHeadTests(unittest.TestCase):
    def test_the_official_consolidation_cannot_be_started_without_the_recorded_registry_head(self):
        import contextlib
        import io

        from scripts import protocol_consolidate, run_protocol

        error = io.StringIO()
        with (
            patch.object(protocol_consolidate, "consolidate") as consolidate,
            contextlib.redirect_stderr(error),
            patch("scripts.run_condition_c_validation.load_eval_records", return_value=([], {"sha256": "x"})),
            patch("scripts.run_condition_c_validation.load_coalitiontravel", return_value=None),
            patch.object(protocol_consolidate, "make_official_scorer", return_value=None),
        ):
            code = run_protocol.main(["consolidate", "--protocol-id", "p", "--mode", "official", "--source-root", "/s"])
        self.assertEqual(code, 1)
        self.assertIn("--expected-registry-head is required", error.getvalue())
        consolidate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
