"""Turn deadline for the model's first token (llm/client.stream_reply `deadline`). No network.
    python -m pytest human_bot/tests/test_llm_deadline.py -q

2026-11-28 follow-up: the knowledge lookup (~1.4 s) ran before the LLM's own ~4.5 s budget started, so worst-case
turns took ~6 s. `_chat` now passes `deadline = turn start + LLM_TURN_BUDGET_S`; whatever the lookup used is gone
from the model's time, and a model that cannot start before the deadline gives way to the offline answer."""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from llm import client  # noqa: E402


class _Brain:
    def stream(self, _messages):
        yield "Offline answer."


MSGS = [{"role": "user", "content": "brake pads kitne ka"}]


class DeadlineTests(unittest.TestCase):
    def setUp(self):
        self.saved = (client.OPENAI_KEY, client.GROQ_KEY, client.GEMINI_KEY, client.stream_gemini,
                      client.LLM_BUDGET_S, client.LLM_LAST_BUDGET_S)
        client._DEAD.clear()
        client._FAILS.clear()
        client.OPENAI_KEY = client.GROQ_KEY = None
        client.GEMINI_KEY = "x"
        client.LLM_BUDGET_S, client.LLM_LAST_BUDGET_S = 2.2, 4.5

    def tearDown(self):
        (client.OPENAI_KEY, client.GROQ_KEY, client.GEMINI_KEY, client.stream_gemini,
         client.LLM_BUDGET_S, client.LLM_LAST_BUDGET_S) = self.saved
        client._DEAD.clear()
        client._FAILS.clear()

    @staticmethod
    def _provider(latency: float, text: str = "Model answer."):
        def gen(_messages):
            time.sleep(latency)
            yield text
        return gen

    def test_slow_provider_cut_at_deadline_not_at_own_budget(self):
        # a 1.4 s lookup already used most of a 2 s turn: the 1.5 s model would fit its own 4.5 s budget,
        # but not what is left of the turn
        client.stream_gemini = self._provider(1.5)
        turn_start = time.monotonic()
        deadline = turn_start + 2.0
        time.sleep(1.4)                     # the knowledge lookup
        out = "".join(client.stream_reply(MSGS, fallback=_Brain(), deadline=deadline))
        took = time.monotonic() - turn_start
        self.assertEqual(out, "Offline answer.")
        self.assertLess(took, 2.0 + 0.3)

    def test_fast_provider_inside_deadline_answers(self):
        client.stream_gemini = self._provider(0.2)
        deadline = time.monotonic() + 1.0
        out = "".join(client.stream_reply(MSGS, fallback=_Brain(), deadline=deadline))
        self.assertEqual(out, "Model answer.")

    def test_deadline_already_past_skips_the_model(self):
        called = []

        def gen(_messages):
            called.append(1)
            yield "Model answer."
        client.stream_gemini = gen
        t0 = time.monotonic()
        out = "".join(client.stream_reply(MSGS, fallback=_Brain(), deadline=time.monotonic() - 0.1))
        self.assertEqual(out, "Offline answer.")
        self.assertEqual(called, [])
        self.assertLess(time.monotonic() - t0, 0.1)

    def test_no_deadline_keeps_the_provider_budget(self):
        client.stream_gemini = self._provider(0.6)
        out = "".join(client.stream_reply(MSGS, fallback=_Brain()))
        self.assertEqual(out, "Model answer.")

    def test_two_providers_share_the_deadline(self):
        client.GROQ_KEY = "y"
        saved_openai = client.stream_openai
        saved_order, saved_off = client.LLM_ORDER, client.LLM_DISABLED
        client.LLM_ORDER, client.LLM_DISABLED = ["groq", "openai-compatible", "gemini"], set()   # independent of the .env
        try:
            client.stream_openai = lambda *_a, **_k: self._provider(5.0)(None)   # groq hangs
            client.stream_gemini = self._provider(0.5)   # hedged in at LLM_HEDGE_S (0.6 s): 0.6 + 0.5 > the 1.0 s deadline
            t0 = time.monotonic()
            out = "".join(client.stream_reply(MSGS, fallback=_Brain(), deadline=t0 + 1.0))
            self.assertEqual(out, "Offline answer.")      # neither provider answers inside the shared second
            self.assertLess(time.monotonic() - t0, 1.3)
        finally:
            client.stream_openai = saved_openai
            client.LLM_ORDER, client.LLM_DISABLED = saved_order, saved_off


if __name__ == "__main__":
    unittest.main()
