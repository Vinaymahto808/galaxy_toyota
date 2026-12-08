# Latency / system-design work - progress (resume from here)

Owner goal: "answer in milliseconds; the AI shouldn't take time deciding".
Test bot: port 4064 (bench\latency\run_test_bot.ps1 [-Port 4064] [-Stop]; logs logs\lat4064.*.log). Live bot = 4001 (do not
touch until the end; restart with run_toyota.ps1 -BotPort 4001 only if code changed). KB 4160 shared, kb/ owned by the KB agent.

## M1 probe + baseline (done 2026-12-04)
- bench\latency\probe.py <port> <tag> [--sets eval,gt] [--spoken N] [--repeat]: 40 eval_calls rows + 42 questions_gt turns,
  card-like (/chat SSE, /tts at the first sentence), server marks from final.timing, TTS cache hit/miss from X-TTS-Voice,
  spoken turns = OpenAI-TTS question audio (bench\latency\audio, cached) -> POST /stt -> /chat.
- Baseline bench\latency\before.md (82 text + 12 spoken turns):
  no-LLM 72/82 (88%; eval 75%, gt 100%), but 0% under 50 ms: fixed turns p50 first_text 256 ms, p90 768 ms; server
  "understood" mark alone p50 130 ms on a Toyota turn (no understanding step runs for a sales persona -> overhead
  before toyota.turn). LLM turns p50 first_text 2.9 s, first_audio 4.3 s; two outliers 16-17 s. Spoken: STT p50 1.08 s.

## Next
- M2 profile the pre-answer path in-process (where do 130 ms go before toyota.turn?)
- M3 SYSTEM_DESIGN.md
- M4 quick wins + after measurement

## M2 profile + findings (2026-12-04)
- In-process (bench\latency\prof_turn.py, no network): a fixed Toyota turn is 10-20 ms of Python to the first sentence.
  The 130-170 ms "understood" on the server = CPU/GIL contention: the laptop sat at 100% CPU with ~10-17k pages/s
  (renders + voice batch). AboveNormal priority alone: gt first_text p50 320 -> 174 ms.
- LLM: raw gpt-4o-mini TTFT from this box ~0.75 s (prompt 3.5k tokens, 3456 of them already prompt-cached by OpenAI),
  short prompt ~0.62-0.75 s: shrinking the prompt saves ~0.1 s at most. gpt-4.1-mini ~0.12 s faster (costlier).
  The 0.6 s hedge fires on almost every turn (TTFT > 0.6 s) and adds a Gemini call; no gain measured.
- KB: uncached query 0.5-1.4 s (Gemini query embedding) = biggest wait on LLM turns (KB agent's area).
## M3 code (2026-12-04, test suite 362 passed)
- llm/toyota.py call_fragment_answer: roadside, battery warranty (data), wash, "number aa gaya?", owner-of-model
  clarifier, "kaun si gaadi" -> line-up, bare "book karna hai" -> which booking. test_toyota battery case updated.
- server/app.py: KB lookup deferred until the Toyota fixed answers passed (HUMAN_BOT_KB_DEFER=1); TTS socket prewarm only
  on model turns; sys.setswitchinterval(0.001) (HUMAN_BOT_GIL_SWITCH_S); chat reply cache key folds case/punctuation.
- bench\latency\warm_fixed.py: TTS pre-warm of fixed answers + coverage.
## M4 measured after code (bench\latency\after_code.md, Normal priority, box at ~95% CPU)
- no-LLM 82/82 text turns (eval 40/40: 38 by new fixed routes, 2 replayed from the reply cache of an earlier pass);
  understood p50 130 -> 4 ms, pre 182 -> 62 ms, first_text p50 278 -> 128 ms (20% < 50 ms, was 0%), first_audio p50
  503 -> 286 ms. Spoken end-of-speech -> first audio p50 1774 -> 1140 ms.
- Extra: reply cache never stores non-answers (_CACHE_NON_ANSWER). run_toyota.ps1 starts the bot AboveNormal.
- OpenAI TTS first byte: mp3 974 / pcm 679 / wav 837 / opus 993 ms (n=8) -> pcm proposal in SYSTEM_DESIGN.
- docs\SYSTEM_DESIGN.md written (architecture, budget, ranked list). warm_fixed.py running (BelowNormal) to warm the
  shared TTS disk cache; then final probe (after_final) at AboveNormal, then restart live 4001.
## M5 final (2026-12-04) - DONE
- warm_fixed.py: 252-question fixed-answer bank, 252/252 without the LLM; first clip cached 41% before -> every sentence
  warmed -> --dry re-check 252/252 = 100%.
- Final probe bench\latency\after_final.md (code + warm; Normal priority - the -Priority of run_test_bot only reached the
  venv launcher, fixed now): no-LLM 80/82 (98%), eval 38/40 (95%), 32% of turns first text < 50 ms; all turns p50/p90:
  understood 3/46, pre 18/137, first text 68/364, first audio 210/567 (before 278/2206 and 503/4172). Spoken end of
  speech -> first audio 1020/2322 (before 1774/5208).
- Tests: 362 passed. Test bot 4064 stopped. Live bot 4001 restarted with the new code (run_toyota.ps1 -BotPort 4001; KB
  4160 untouched), priority set AboveNormal on the listening process (run_toyota.ps1 now does this itself).
- Proposed, not done: TTS pcm for fresh clips (~300 ms), hedge 0.6 -> 1.2 s, KB fast query path (KB agent), paid infra.
