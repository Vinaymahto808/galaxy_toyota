# Neha for Galaxy Toyota: system design and latency budget

Status 2026-12-04. Owner goal: "answer in milliseconds; the AI shouldn't take time deciding".
Measurements: `bench/latency/` (probe.py, prof_turn.py, llm_ttft.py, tts_fmt.py, warm_fixed.py); progress log
`docs/PROGRESS_latency.md`. All numbers were taken on the development laptop (8 GB RAM) while it was also rendering
avatar clips and running a voice batch: CPU 90-100 %, 10-17k pages/s of paging. Absolute numbers are therefore worse
than on a dedicated box; the before/after comparisons were run under the same kind of load.

## 1. Architecture

```mermaid
flowchart LR
  subgraph Browser["Visitor's browser: site mirror + widget.js + embed.html (the card)"]
    MIC[mic / VAD] -->|PCM 24 kHz over WebSocket /stt/stream| RT
    MIC -->|fallback: webm POST /stt| STT
    CARD[card: SSE reader, audio queue, lip-sync from clip loudness, avatar clips]
  end
  subgraph Bot["human_bot/server/app.py (Python stdlib ThreadingHTTPServer, port 4001 live / 4064 test)"]
    RT[rt_stt relay] -->|OpenAI realtime transcription gpt-4o-mini-transcribe| OAI_STT[(OpenAI)]
    STT[/stt batch/] --> OAI_STT
    CHAT[/chat SSE/] --> ROUTER
    ROUTER{{"deterministic router (~10-20 ms CPU)\n1 language + mood + backchannel\n2 safety guardrails (persona/guardrails.py)\n3 llm/toyota.py fixed answers + booking flows\n4 GT-call Q&A fast path (llm/fastpath.py, 143 rows, tf-idf)\n5 pages / topics navigation\n6 reply cache (normalised question)"}}
    ROUTER -->|no fixed answer| KBQ[KB lookup, deferred until here]
    KBQ --> LLM[stream_reply: OpenAI gpt-4o-mini, Gemini hedge after 0.6 s, offline script last]
    ROUTER -->|fixed line| SPLIT
    LLM --> SPLIT[first clause / sentence splitter + humanizer]
    SPLIT -->|event: sentence| CARD
    SPLIT --> TTSJ[TTS job: memory LRU -> disk cache -> OpenAI gpt-4o-mini-tts marin, mp3 stream; Edge fallback]
    CARD -->|GET /tts?text=...| TTSJ
  end
  KBQ -->|HTTP /api/knowledge/search| KB[(kb/ node 4160: SQLite + FTS + Gemini embeddings, hit cache)]
  LLM --> OAI_LLM[(OpenAI chat)]
  TTSJ --> OAI_TTS[(OpenAI speech)]
  ROUTER -->|lead| LEADS[(human_bot/data/toyota_leads.jsonl)]
```

### Data flow of one turn
1. **Speech in.** The card streams mic PCM to `/stt/stream`; the server relays to an OpenAI realtime transcription
   session and starts the KB prefetch on partial transcripts. The batch path (`POST /stt`, gpt-4o-mini-transcribe) is
   the fallback. End of speech is the card's VAD + `eot_fields`.
2. **`POST /chat` (SSE).** Timer `t0`. Language, mood, a cached backchannel ("haan ji") is sent at once.
3. **Router (deterministic, no network).** Guardrails -> `toyota.turn()` (prices / EMI / offers / locations / timings /
   warranty / insurance / docs / exchange / colours / features from `data/structured`; test-drive, service, insurance,
   callback and brochure flows that file leads) -> GT-call Q&A fast path -> page navigation -> reply cache.
4. **Model turn only.** KB lookup (passages), then `stream_reply()` with the ~3.5k-token system prompt (static
   prefix, OpenAI prompt-cached) + 3 passages + history. First clause is flushed to TTS as soon as it exists.
5. **Speech out.** Every `sentence` event makes the server start that clip (`prefetch_tts`); the card asks
   `/tts` for the first one immediately: memory LRU (2000 clips) -> disk cache (`human_bot/data/tts_cache`) -> fresh
   OpenAI mp3 stream (race of 2 requests for the first sentence). Lip-sync uses the clip's own loudness envelope.

## 2. Where the time goes (latency budget)

### 2.1 Per stage, per route (probe: 40 GT-call eval rows + 42 bench turns, text; 12 spoken)

ms from `POST /chat` unless noted; p50 / p90. Three runs with the same 82 text turns + 12 spoken turns, the box at
90-100 % CPU every time: **before** (code as of 2026-12-03, Normal priority, `before.md`), **code** (this round's code,
Normal priority, `after_code.md`), **final** (code + TTS pre-warm, `after_final.md`; the AboveNormal setting of that run only reached the venv launcher,
not the server child, so it ran at Normal priority like the others). The priority effect was measured on its own:
gt set first text p50 320 -> 174 ms (`before2_gt.md` vs `prio_gt.md`).

| | before | code | final |
|---|---|---|---|
| text turns answered without the LLM | 72/82 (88 %) | 82/82 (2 via reply cache) | **80/82 (98 %)** |
| GT-call eval rows without the LLM | 30/40 (75 %) | 40/40 (2 via reply cache) | **38/40 (95 %)** |
| turns with first text < 50 ms | 0 % | 20 % | **32 %** |

All text turns, p50 / p90:

| stage | before | code | final |
|---|---|---|---|
| request parse -> "understood" (lang, mood, backchannel) | 130 / 388 | 4 / 47 | **3 / 46** |
| router done (`pre`: guardrails + toyota + fast path [+ KB on model turns]) | 182 / 1177 | 62 / 386 | **18 / 137** |
| first sentence on the wire (client) | 278 / 2206 | 128 / 478 | **68 / 364** |
| first audio byte | 503 / 4172 | 286 / 824 | **210 / 567** |
| first audio byte, clip cached | 453 / 1922 | 293 / 815 | 212 / 567 |
| first audio byte, clip fresh | 606 / 4427 | 208 / 878 | 170 / 486 |

Fixed-answer turns only, final: pre 17 / 102, first text 67 / 243, first audio 204 / 515 (before: 148 / 725,
254 / 768, 440 / 1387).

Model turns, before (10 turns): understood 212, KB wait 659 / 1118, router+KB `pre` 810 / 1266, first token
2720 / 5018, first text 2894, first audio 4300 / 17623 (two 16-17 s turns: provider timeouts on the saturated box),
TTS first byte after the sentence 1222 / 1754. Final (2 turns, both garbled agent-side fragments): KB 151, first
token 1330, first audio 1428.

Spoken turns (batch `/stt` + `/chat`), end of speech -> first audio: before 1774 / 5208, code 1140 / 3107,
**final 1020 / 2322**; STT round trip 1080 -> 766 ms p50 (network variance; STT itself unchanged).

TTS coverage of fixed answers: a 252-question bank (`warm_fixed.py`: every model x price / EMI / offers / warranty /
colours / mileage / seats / test drive / on-road / brochure, Hinglish + English, 18 areas, generic service / insurance /
docs questions) routes 252/252 without the LLM; its first clip was cached for 41 % before the pre-warm, and every
sentence of all 252 answers is now in the shared disk cache: re-check (`warm_fixed.py --dry`) 252/252 = 100 %.

### 2.2 Isolated measurements (what each leg costs without the laptop's load)

| leg | measured | tool |
|---|---|---|
| router CPU, fixed answer (in-process, no network) | 7-30 ms to first sentence | prof_turn.py |
| OpenAI gpt-4o-mini TTFT, full 3.5k prompt (3456 tokens prompt-cached) | p50 ~780 ms (720-1500) | llm_ttft.py |
| same, 40-token prompt | p50 ~750 ms | llm_ttft.py |
| gpt-4.1-mini TTFT, full prompt | p50 ~660 ms | llm_ttft.py |
| `stream_reply()` first token in-process (hedge, wrappers) | 820-1500 ms | llm_inproc.py |
| KB search, uncached query (Gemini query embedding + FTS fuse) | 480-1430 ms | curl /api/knowledge/search |
| OpenAI TTS first byte, mp3 | p50 974 ms (700-1340) | tts_fmt.py |
| OpenAI TTS first byte, pcm | p50 679 ms (570-900) | tts_fmt.py |
| OpenAI TTS first byte, wav / opus | 837 / 993 ms | tts_fmt.py |
| OpenAI transcribe (batch, short utterance) | 0.8-1.1 s | probe --spoken |

### 2.3 Floors
- **Fixed answer, cached clip:** CPU only. ~10-30 ms router + ~5 ms clip serve on an idle box; on the loaded laptop
  final p50 67 ms to text / 204 ms to audio (scheduling, paging, the card's /tts round trip). Server-side the router is
  done in 17 ms p50; < 50 ms to the first sentence holds on an idle box, and for 32 % of turns even at 100 % CPU
  (0 % before).
- **Model turn:** KB 0.5-1.4 s + LLM TTFT ~0.75 s + TTS first byte ~1.0 s (mp3) = **~2.3-3 s to first audio**, all
  network/vendor time. The backchannel clip (~30 ms) covers the silence but not the answer.
- **Spoken turn:** + STT. Streaming STT (already on) hides most of it; the batch fallback adds 0.8-1.1 s.

## 3. Bottlenecks (ranked by customer-felt delay)

1. **Turns that reach the model** cost 2.5-4.5 s to first audio vs < 0.3 s for fixed ones. Before: 12 % of turns
   (25 % of GT-call fragments). Fix = more deterministic routes (done) + reply cache.
2. **KB wait on model turns** (p50 0.66 s, tail 1.1 s + timeouts at 2.5-4 s): one Gemini embedding per uncached query.
3. **Fresh TTS first byte** (~1.0 s mp3): every model sentence and every fixed sentence not yet in the disk cache.
4. **CPU contention on the shared laptop**: 100 % CPU + paging turned a 15 ms router into 130-700 ms. Process
   priority and fewer per-turn threads help; a dedicated box removes it.
5. **LLM TTFT** (~0.75 s from India to OpenAI): close to the vendor floor; prompt size barely matters (prompt cache
   already hits 3456/3490 tokens).
6. **The 0.6 s hedge** fires on almost every model turn (TTFT > 0.6 s), doubling vendor calls with no measured gain.

## 4. Improvements (ranked by expected saving; status)

| # | change | expected saving | status |
|---|---|---|---|
| 1 | Deterministic routes for the GT-call fragments that went to the model: roadside, battery warranty (from data), wash, "number aa gaya?", owner-of-model clarifier, "kaun si gaadi" -> line-up, bare "book karna hai" -> which booking (`toyota.call_fragment_answer`) | 2.5-4 s on each such turn; eval no-LLM 75 % -> 95 % (38/40 fresh, 2 more via reply cache) | **done** |
| 2 | KB lookup deferred until the fixed answers passed (Toyota persona), TTS socket prewarm only on model turns, GIL switch interval 1 ms | router p50 182 -> 62 ms, "understood" 130 -> 4 ms on the loaded box | **done** (`HUMAN_BOT_KB_DEFER`, `HUMAN_BOT_GIL_SWITCH_S`) |
| 3 | Bot process at AboveNormal priority (run_toyota.ps1) | gt set first text p50 320 -> 174 ms on the loaded laptop (measured alone; not in the final run) | **done** |
| 4 | TTS pre-warm of every fixed answer (models x price/EMI/offers/warranty/colours/..., showrooms, timings, insurance, docs...) into the shared disk cache | ~1 s on the first time each fixed sentence is spoken | **done** (`bench/latency/warm_fixed.py`; rerun after data changes) |
| 5 | Reply cache key folds case/punctuation/spacing; non-answers ("pata nahi", "network slow", "mera area nahi") are never cached | 2.5-4 s on a repeated question; stops replaying a non-answer | **done** |
| 6 | KB: local query embedding or lexical-first answer within ~50 ms, Gemini only to re-rank in the background | 0.4-1.2 s on every model turn | **done by KB agent** (`hybrid-local`, KB server 20-140 ms; bot-side `kb` mark on model turns now p50 21 / p90 33 ms, see #14) |
| 7 | TTS `response_format: pcm` for fresh clips (card plays PCM via WebAudio; loudness envelope is simpler on PCM) | ~250-300 ms per fresh clip (mp3 974 -> pcm 679 ms) | **built, opt-in, not on by default** (2026-12-05, see 4.1): server first byte really is ~300 ms earlier, but Chrome's `<audio>` buffers a streamed WAV ~0.58 s before playing (MP3 ~15 ms), so the customer hears it no sooner. Needs a WebAudio PCM player in the card to pay off |
| 8 | Hedge: raise `HUMAN_BOT_LLM_HEDGE_S` to ~1.2 s (above the TTFT p90) | fewer duplicate vendor calls, no latency change | proposed (config only) |
| 9 | Speculative answer on streaming-STT partials: run the router on each partial; when the final transcript equals the partial, the answer (and its clip) is already prepared | 50-300 ms on fixed turns, KB time on model turns | **not done (2026-12-05)**: KB prefetch already runs on partials; after #14 the whole router is 3-10 ms, so speculation would save < 10 ms on fixed turns, and starting the LLM on a partial risks answering words the customer did not finish |
| 10 | Model `gpt-4.1-mini` instead of `gpt-4o-mini` | ~120 ms TTFT | owner decision (cost ~2.7x per token) |
| 11 | Shorter system prompt | <= 100 ms (measured) | not worth it; prompt is already cached |
| 12 | Dedicated 2-vCPU / 4 GB box near OpenAI (or Render/Railway paid plan, not the free tier that sleeps) | removes the 100-700 ms contention tail, no cold starts | needs paid infra |
| 13 | Streaming TTS provider with ~200 ms TTFB (ElevenLabs Flash / Cartesia) | ~0.7 s per fresh clip | needs a paid plan + voice re-approval |
| 14 | Regex patterns compiled once (2026-12-05): `pages.word_re` (catalog words), `toyota._alias_re` / `_has` (model aliases, areas), `service_request._spellfix` (car spellings). Together ~1000 distinct patterns built per turn, more than `re`'s 512-entry cache, so every turn recompiled them (`bench/latency/prof_model.py`: 7.6 M calls / 14.9 s for 48 turns before, 0.38 M / 0.98 s after) | in-process model turn to first sentence 114-650 ms -> 9-27 ms; fixed turn 30-45 -> 3-7 ms | **done**. Probe (same 98 turns, box 45-100 % CPU): router `pre` all turns p50/p90 16/125 -> **10/32 ms**; model turns 151/203 -> **36/77 ms**; KB mark 49/69 -> 21/33 ms |
| 15 | First words early (2026-12-05, `HUMAN_BOT_FIRST_CHUNK_EARLY=1`): `no_regreet()` held every mid-call model reply until its first sentence ended (or 80 chars), so the first-clause flush (`split_first_phrase`: comma / clause joiner, 3-10 words, never inside numbers, lists or brackets) could not fire; now it lets go once the first word is complete and is not a greeting word. SSE socket `TCP_NODELAY` | the first clause instead of the whole first sentence: ~1 sentence of model streaming (~80-180 ms) on replies whose first sentence is long; nothing on replies that open with a short "Samajh gayi." (most of them). NODELAY: fixed turns, client first text minus server sentence p50 33 -> 11 ms | **done** (tests `test_first_chunk_early.py`; with n=9 model turns the stream effect is inside LLM TTFT noise) |
| 16 | Probe results 2026-12-05 (`bench/latency/base2_1205.md` -> `after_1205.md`, same turns, warm KB, fresh bot): fixed turns first text p50/p90 53/106 -> **26/50 ms**, turns < 50 ms 41 % -> **81 %**, first audio 208/350 -> 119/215 ms; model turns first text 1286/1414 -> 1140/1398 ms (LLM first token ~0.9-1.3 s is the floor) | | measured |

### 4.1 Voice path (2026-12-05): sentence -> sound, and one voice per call

Tools: `bench/latency/tts_http.py` (SSE "sentence" -> `/tts` first audio byte, as the card requests it),
`bench/latency/tts_browser.mjs` (headless Chromium on the real card: "sentence" -> `<audio>` "playing", the card's
own timeline fetch tells cache / fresh and when the first chunk reached the page, `__hhLIP.o` sampled per frame),
`tts_fmt2.py` (OpenAI first byte vs first 0.1 / 0.25 s of audio per format). Own bot on 4072, p50 / p90 (n).

| measure | before | after | note |
|---|---|---|---|
| cached clip: sentence -> sound (browser, turn's first) | 51 / 484 ms (6) | 52 / 70 ms (7), 62 / 155 (5) | floor: page + `/tts` round trip; nothing left |
| cached clip: server first byte (HTTP) | 22 / 56 ms (10) | 6-8 / 21-24 ms (8-10) | CPU noise of the shared box |
| fresh clip: server first byte, turn's first sentence (raced) | 1298 / 1395 (3) mp3 | 827 / 984 (4) wav; 1108 / 1148 (2) mp3 | OpenAI |
| fresh clip: server first byte, later sentences | 941 / 1844 (21) mp3 | 615 / 1128 (21) wav | OpenAI |
| fresh clip: sentence -> sound (browser, turn's first) | 1376 / 1443 (3), 1492 / 1635 (6) mp3 | 1469 / 1582 (3), 1362 / 1646 (7) wav | no audible gain |
| first audio chunk at the page -> "playing" | mp3 13 / 257 (3); cached 21-29 | wav **576 / 715** (3) | Chrome buffers a streamed WAV |
| lips move with the audio (`LIP.o` changes on > 20 % of frames, peak > 0.2) | 22/22 fresh, 19/19 cached | 39/39 fresh WAV, 38/39 fresh MP3, 13/13 cached | |

What was found and done:
- **PCM / WAV for fresh clips (#7)**: OpenAI really sends the first audio earlier as WAV/PCM (first chunk p50 ~700 vs
  ~1000 ms; the earliest gap-free start ~810 vs ~1100 ms; the "first byte" alone overstates it: the first 0.25 s of
  audio is not earlier). Built end to end (`HUMAN_BOT_OPENAI_TTS_LIVE_FMT=wav`: live clips stream as WAV, the server
  fixes the header sizes and turns the finished clip back into MP3 for the cache with ffmpeg; the card's timeline
  decode `wavFix` and the Anam PCM path `wavHead` read it; lips move on 39/39 WAV clips). But Chrome's `<audio>`
  waits ~0.58 s after the first WAV chunk before playing (MP3 ~15 ms), which eats the gain, so the default stays MP3.
  To cash the ~300 ms, the card would need its own WebAudio PCM player for fresh clips (lips, head nod and the talk
  video all read the `<audio>` element today) with a ~150 ms jitter buffer: OpenAI's PCM arrives in bursts
  (0.2 s of audio, then a ~300 ms gap), so playing the first chunk at once would stutter.
- **Keep-alive / parallel fetch (b)**: already in place: `keep_connections_warm` holds `OPENAI_TTS_RACE` (2) warm TLS
  sockets, every sentence's clip starts server-side at its SSE event (`prefetch_tts`, one thread each, in parallel),
  the card requests it at once (`prefetchClip`). Sound wait for a fresh clip once the previous one ended: p50 9-17 ms;
  p90 1.1-1.6 s is OpenAI still making it.
- **Pre-warm coverage (c)**: fixed answers' first clips were 252/252 cached before; after the pitch sweep below
  247/252, re-warmed (at most the 43 swept clips re-rendered; 2 came out off-pitch again and were not kept), dry
  check 252/252 (`bench/latency/warm_run_1205voice.out`, `warm_dry_1205voice.out`).
- **Browser-side wait (d)**: cached clip first chunk -> playing 21-29 ms, MP3 fresh 13 ms: nothing to remove.

**One voice per call** (owner: "voice kabhi kabhi change ho raha hai"). Checked, with evidence: every clip of a
15-turn call (55 clips, `bench/latency/voice_call.py`) is `openai:marin;gpt-4o-mini-tts;<one instructions hash>;1`;
no Edge / tts-1 in the logs; the tts-1-hd model switch can never fire for marin (not a tts-1 voice); no speed or pitch
parameter is sent; the card sets no rate / pitch on her speaker element, every `<video>` but the Anam stream is
muted, the browser voice cannot speak while a server voice is locked. What remains is **gpt-4o-mini-tts itself**: it
renders every clip independently, and some come out audibly higher or lower (speaker check with ECAPA embeddings +
median F0 in a scratch venv, `bench/latency/voice_similarity.py`, `voice_drift.py`: long sentences agree, cos 0.6-0.87
to the reference; the same short filler rendered 3 times lands anywhere between 157 and 214 Hz). The worst case was
the cache: the short fillers ("haan ji" 163 Hz, "sure" 163, "Samajh gayi." 222, "Ji, boliye?" 218, "theek hai" ...,
reference 195 Hz) are made once and replayed in EVERY call.
- Short fixed clips re-picked: 36 phrases x (cached + 4 new renders), the one within +-8 % of her pitch with the best
  speaker similarity (`filler_candidates.py` -> `filler_pick.py` -> `filler_install.py`; old clips kept in
  `bench/voice_consist/fillers/replaced`): 25 replaced, pitch-off 18 -> 0.
- Every new OpenAI clip is checked after it played (`server/app.py` `_clip_to_cache`, numpy autocorrelation, >= 1 s
  of audio): more than 12 % off 195 Hz (`HUMAN_BOT_TTS_F0_REF` / `_TOL`) -> not cached, so the odd rendering is not
  replayed to later customers. `cache_pitch_sweep.py --delete` moved the 43 / 1571 longer cached clips that were off
  to `bench/voice_consist/swept` (re-rendered by warm_fixed / on next use).
- Result on the same 15-turn call: clips more than 8 % off her pitch **16 -> 5, short fillers 11 -> 0** (the 5 left are
  long cached sentences at -9 .. -15 %, made before the check; the sweep removed the ones past 12 %).
- Guard: `tests/test_voice_consistency.py` (one model / voice / instruction text / no speed or pitch for every
  emotion, language, length, wire format and failure; only an outage gives a call another voice, then for all of it;
  card: no rate / pitch, muted videos, lock on every `/tts`; off-pitch clips are not kept).
- A running bot keeps the old filler clips in memory until it restarts.

**Floors (need another vendor / infra):** a fresh clip cannot sound before OpenAI's first audio (~0.6-1.1 s from
India, p90 ~1.6 s), plus ~0.6 s if it were WAV in `<audio>`. Below that needs a streaming TTS with ~200 ms first
audio (ElevenLabs Flash / Cartesia, #13: new voice approval) or speech-to-speech realtime; a cloned fixed voice would
also end the per-clip pitch drift, which gpt-4o-mini-tts cannot be told to avoid (no seed / speaker id).

## 5. Answer routing (why most turns never wait for the model)

Order inside `_chat` (all in memory, no I/O):
1. Booking-slot / guardrail check (injury, fire, injection, privacy... always first).
2. `toyota.turn()`: an open flow (test drive, service, insurance, callback, brochure) owns the turn; otherwise
   `info_answer()` (data answers) then `call_fragment_answer()` (new, GT-call fragments).
3. GT-call Q&A fast path: exact normalised phrasing or tf-idf >= 0.70 with margin >= 0.16; a soft Toyota kind
   (insurance, warranty, docs, service time, bodyshop) is replaced by an exact Q&A row.
4. Page / topic navigation lines.
5. Reply cache (context-free questions only: >= 3 words, no digits, no names, not inside a request, not a non-answer).
6. Only now: KB lookup + model.

Safety of the caches: the reply cache is shared by every session, so it refuses anything with digits or the
customer's name, any turn inside a booking, follow-up questions, and (new) non-answers. Fixed answers are never
cached per customer; booking turns are flows, never cached. TTS clips are keyed by sentence text + voice + emotion
and contain only server-produced text.

## 6. What would need paid infra
- A dedicated always-on server (no CPU sharing with renders, no free-tier sleep): removes the contention tail.
- A faster first-byte TTS vendor or OpenAI's realtime (speech-to-speech) API for model turns (~0.5 s end-to-end,
  but loses the fixed-answer control and costs ~10x per minute).
- A paid Gemini embedding tier or a small always-loaded local embedding model on that server for the KB (no 429s,
  ~20 ms queries).
