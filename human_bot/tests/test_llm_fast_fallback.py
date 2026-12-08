"""Fast backup LLMs after OpenAI (owner 2026-12-05): openai -> groq -> cerebras -> gemini. No network.
    python -m pytest human_bot/tests/test_llm_fast_fallback.py -q

stream_openai is replaced by a fake keyed on the base URL, so OpenAI, Groq (stream_groq) and Cerebras
(stream_cerebras) all go through the same fake; Gemini is replaced directly."""
import sys
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from llm import client  # noqa: E402

MSGS = [{"role": "user", "content": "Fortuner ka mileage kitna hai?"}]


class _Brain:
    def stream(self, _messages):
        yield "Offline answer."


def _http(code: int, msg: str = "") -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x/chat/completions", code, msg or f"HTTP {code}", {}, None)


class FastFallbackTests(unittest.TestCase):
    ATTRS = ("OPENAI_KEY", "OPENAI_BASE", "GROQ_KEY", "CEREBRAS_KEY", "GEMINI_KEY", "GROQ_MODELS", "GROQ_MODEL",
             "CEREBRAS_MODELS", "CEREBRAS_MODEL", "LLM_ORDER", "LLM_DISABLED", "stream_openai", "stream_gemini",
             "LLM_HEDGE_S")

    def setUp(self):
        self.saved = {a: getattr(client, a) for a in self.ATTRS}
        for d in (client._DEAD, client._FAILS, client._GROQ_SKIP, client._CEREBRAS_SKIP):
            d.clear()
        client.OPENAI_BASE = "https://api.openai.com/v1"
        client.OPENAI_KEY, client.GROQ_KEY, client.CEREBRAS_KEY, client.GEMINI_KEY = "o", "g", "c", "m"
        client.GROQ_MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
        client.GROQ_MODEL = client.GROQ_MODELS[0]
        client.CEREBRAS_MODELS = ["gpt-oss-120b", "llama-3.3-70b"]
        client.CEREBRAS_MODEL = client.CEREBRAS_MODELS[0]
        client.LLM_ORDER = ["openai-compatible", "groq", "cerebras", "gemini"]
        client.LLM_DISABLED = set()
        self.calls: list[tuple[str, str]] = []   # (provider, model) in call order
        self.behaviour: dict[str, object] = {}   # provider or "provider:model" -> text | HTTPError

        def fake_openai(messages, base, key, model):
            prov = ("groq" if "groq.com" in base else "cerebras" if "cerebras.ai" in base else "openai-compatible")
            self.calls.append((prov, model))
            b = self.behaviour.get(f"{prov}:{model}", self.behaviour.get(prov, f"{prov} answer."))
            if isinstance(b, Exception):
                raise b
            yield b

        def fake_gemini(messages):
            self.calls.append(("gemini", "gemini"))
            b = self.behaviour.get("gemini", "gemini answer.")
            if isinstance(b, Exception):
                raise b
            yield b

        client.stream_openai = fake_openai
        client.stream_gemini = fake_gemini

    def tearDown(self):
        for a, v in self.saved.items():
            setattr(client, a, v)
        for d in (client._DEAD, client._FAILS, client._GROQ_SKIP, client._CEREBRAS_SKIP):
            d.clear()

    def _reply(self) -> str:
        return "".join(client.stream_reply(MSGS, fallback=_Brain()))

    def _providers_called(self) -> list[str]:
        out: list[str] = []
        for p, _m in self.calls:
            if not out or out[-1] != p:
                out.append(p)
        return out

    def test_order_is_openai_groq_cerebras_gemini(self):
        for p in ("openai-compatible", "groq", "cerebras"):
            self.behaviour[p] = _http(500, "boom")
        self.assertEqual(self._reply(), "gemini answer.")
        self.assertEqual(self._providers_called(), ["openai-compatible", "groq", "cerebras", "gemini"])

    def test_openai_ok_answers_first(self):
        self.assertEqual(self._reply(), "openai-compatible answer.")
        self.assertEqual(self._providers_called(), ["openai-compatible"])

    def test_openai_failing_falls_to_groq(self):
        self.behaviour["openai-compatible"] = _http(429, "Rate limit, try again in 20s")
        self.assertEqual(self._reply(), "groq answer.")
        self.assertEqual(self._providers_called(), ["openai-compatible", "groq"])
        self.assertTrue(client._is_dead("openai-compatible"))

    def test_groq_first_model_429_uses_second_groq_model(self):
        self.behaviour["openai-compatible"] = _http(401, "bad key")
        self.behaviour["groq:openai/gpt-oss-120b"] = _http(429, "Rate limit reached. Please try again in 7.5s")
        self.assertEqual(self._reply(), "groq answer.")
        self.assertEqual([m for p, m in self.calls if p == "groq"], ["openai/gpt-oss-120b", "openai/gpt-oss-20b"])
        self.assertIn("openai/gpt-oss-120b", client._GROQ_SKIP)

    def test_groq_429_on_all_models_falls_to_cerebras(self):
        self.behaviour["openai-compatible"] = _http(500, "down")
        self.behaviour["groq"] = _http(429, "Rate limit reached. Please try again in 1m2s")
        self.assertEqual(self._reply(), "cerebras answer.")
        self.assertEqual([m for p, m in self.calls if p == "groq"], ["openai/gpt-oss-120b", "openai/gpt-oss-20b"])
        self.assertEqual(self._providers_called(), ["openai-compatible", "groq", "cerebras"])
        self.assertEqual(self.calls[-1], ("cerebras", "gpt-oss-120b"))
        self.assertTrue(client._is_dead("groq"))

    def test_cerebras_model_429_then_next_model(self):
        client.OPENAI_KEY = client.GROQ_KEY = None
        self.behaviour["cerebras:gpt-oss-120b"] = _http(429, "Too many tokens")
        self.assertEqual(self._reply(), "cerebras answer.")
        self.assertEqual([m for p, m in self.calls if p == "cerebras"], ["gpt-oss-120b", "llama-3.3-70b"])
        self.assertIn("gpt-oss-120b", client._CEREBRAS_SKIP)

    def test_missing_cerebras_key_is_skipped(self):
        client.CEREBRAS_KEY = None
        for p in ("openai-compatible", "groq"):
            self.behaviour[p] = _http(500, "boom")
        self.assertEqual(self._reply(), "gemini answer.")
        self.assertNotIn("cerebras", [p for p, _ in self.calls])
        self.assertFalse(client._is_dead("cerebras"))      # never tried, so never marked dead
        self.assertNotIn("cerebras", client.provider_name())

    def test_provider_name_includes_cerebras_when_configured(self):
        client.OPENAI_KEY = client.GROQ_KEY = None
        self.assertEqual(client.provider_name(), "cerebras:gpt-oss-120b")
        client.OPENAI_KEY = "o"
        self.assertTrue(client.provider_name().startswith("openai-compatible:"))

    def test_disabled_provider_not_used_or_named(self):
        client.LLM_DISABLED = {"openai-compatible"}
        self.assertEqual(self._reply(), "groq answer.")
        self.assertNotIn("openai-compatible", [p for p, _ in self.calls])
        self.assertTrue(client.provider_name().startswith("groq:"))

    def test_cerebras_gpt_oss_gets_low_reasoning(self):
        # the real stream_openai payload: capture what would be sent, without a network
        client.stream_openai = self.saved["stream_openai"]
        sent = {}

        class _R:
            def __iter__(self):
                return iter([b'data: {"choices":[{"delta":{"content":"Hi"}}]}', b"data: [DONE]"])

            def close(self):
                pass

        def fake_lines(method, url, body, hdrs, timeout, on_headers=None):
            import json
            sent["url"], sent["payload"] = url, json.loads(body)
            return _R()

        saved_lines = client.netpool.lines
        client.netpool.lines = fake_lines
        try:
            out = "".join(client.stream_openai(MSGS, "https://api.cerebras.ai/v1", "k", "gpt-oss-120b"))
        finally:
            client.netpool.lines = saved_lines
        self.assertEqual(out, "Hi")
        self.assertEqual(sent["url"], "https://api.cerebras.ai/v1/chat/completions")
        self.assertEqual(sent["payload"]["reasoning_effort"], "low")
        self.assertTrue(sent["payload"]["stream"])
        self.assertNotIn("include_reasoning", sent["payload"])


if __name__ == "__main__":
    unittest.main()
