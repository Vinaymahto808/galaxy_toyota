"""2026-12-05 owner: "voice kabhi kabhi change ho raha hai". Regression guard: inside one call every clip is made by
ONE provider / model / voice with ONE instruction text and no rate or pitch change, whatever the emotion, language,
sentence length, wire format (live WAV or MP3) or transient failure - unless the main voice is down for the whole
call (an explicit outage, then the call is Edge from its start). All HTTP is mocked."""
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from llm import client  # noqa: E402
from tests.test_tts_openai import FakeConn, FakeResp, OpenAITTSBase  # noqa: E402

EMB = Path(__file__).resolve().parents[1] / "web" / "embed.html"
SENTENCES = ["hmm", "Haan ji.", "Samajh gayi.", "Fortuner ki price 34.76 lakh rupaye se shuru hoti hai.",
             "Waiting period and delivery depend on the variant.", "Shukriya, number 98104 52763 note kar liya.",
             "फॉर्च्यूनर की कीमत क्या है?"]
VOICES = [None, "en-IN-NeerjaNeural", "hi-IN-SwaraNeural", "marin"]


class OneVoiceEveryClip(OpenAITTSBase):
    def setUp(self):
        super().setUp()
        self.edge_calls = []

        def fake_edge(text, voice=None, emotion="neutral", words=None):
            self.edge_calls.append(text)
            yield b"EDGE" * 200

        for p in (patch.object(client, "TTS_CHAIN", ["openai", "edge"]), patch.object(client, "_edge_stream", fake_edge),
                  patch.object(client.time, "sleep")):
            p.start()
            self.patches.append(p)

    def _bodies(self):
        return [r["body"] for r in FakeConn.requests]

    @patch.object(client, "OPENAI_TTS_LIVE_FMT", "wav")     # opt-in live WAV on: must not change the voice either
    def test_every_emotion_voice_length_and_format_sends_the_same_voice(self):
        n = 0
        for text in SENTENCES:
            for emo in list(client.OPENAI_TTS_EMOTION) + ["angry", None]:
                for voice in VOICES:
                    for info in ({}, {"live_fmt": True}, {"live_fmt": True, "race": True}, {"background": True}):
                        FakeConn.script = [FakeResp(), FakeResp()]
                        b"".join(client.synthesize_stream(text, voice, emotion=emo or "neutral", info=dict(info),
                                                          provider="openai"))
                        FakeConn.script = []
                        n += 1
        bodies = self._bodies()
        self.assertGreaterEqual(len(bodies), n)
        sig = {(b["model"], b["voice"], b.get("instructions"), b.get("speed"), b.get("pitch")) for b in bodies}
        self.assertEqual(len(sig), 1, sig)                       # one model, one voice, one style, no speed / pitch
        model, voice, instr, speed, pitch = sig.pop()
        self.assertEqual((model, voice, speed, pitch), ("gpt-4o-mini-tts", "marin", None, None))
        self.assertEqual(instr, client.OPENAI_TTS_STYLE.strip())
        self.assertEqual({b["response_format"] for b in bodies}, {"mp3", "wav"})   # only the container differs
        self.assertEqual(self.edge_calls, [])

    def test_live_wav_only_for_live_clips(self):
        self.assertEqual(client.OPENAI_TTS_LIVE_FMT, "mp3")      # default: Chrome buffers a streamed WAV ~0.6 s
        self.assertEqual(client.openai_wire_fmt({"live_fmt": True}), "mp3")
        with patch.object(client, "OPENAI_TTS_LIVE_FMT", "wav"):
            self.assertEqual(client.openai_wire_fmt({"live_fmt": True}), "wav")
            self.assertEqual(client.openai_wire_fmt({"live_fmt": True, "background": True}), "mp3")   # warm-up
            self.assertEqual(client.openai_wire_fmt(None), "mp3")

    def test_failures_inside_a_call_never_change_model_voice_or_provider(self):
        # every kind of transient trouble, then success: same voice all along, never Edge, never tts-1 / tts-1-hd
        script = [FakeResp(500, b"x"), TimeoutError("timed out"), FakeResp(429, b"rate"), FakeResp(503, b"x"),
                  FakeResp(404, b'{"error": "model gpt-4o-mini-tts not found"}'), FakeResp()]
        FakeConn.script = list(script)
        try:
            b"".join(client.synthesize_stream("Ek sentence.", info={"live_fmt": True}, provider="openai"))
        except client.TTSUnavailable:
            pass                                                # not spoken at all is allowed; another voice is not
        self.assertEqual(self.edge_calls, [])
        self.assertEqual({(b["model"], b["voice"]) for b in self._bodies()}, {("gpt-4o-mini-tts", "marin")})
        self.assertEqual(client._OPENAI["model"], "gpt-4o-mini-tts")

    def test_marin_has_no_fallback_model(self):
        # tts-1 / tts-1-hd do not have marin: the model switch must never be possible for the configured voice
        self.assertNotIn(client.OPENAI_VOICE, client.TTS1_VOICES)

    def test_only_an_outage_gives_a_call_another_voice_and_then_for_all_of_it(self):
        self.assertEqual(client.tts_session_provider(), "openai")
        client._tts_main_failed("openai HTTP 401")
        lock = client.tts_session_provider()
        self.assertEqual(lock, "edge")
        for t in SENTENCES:
            b"".join(client.synthesize_stream(t, provider=lock))
        self.assertEqual(len(self.edge_calls), len(SENTENCES))
        self.assertEqual(self._bodies(), [])

    def test_instructions_and_cache_profile_do_not_depend_on_emotion_or_language(self):
        texts = {client.openai_instructions(e, v) for e in list(client.OPENAI_TTS_EMOTION) + [None] for v in VOICES}
        self.assertEqual(len(texts), 1)
        self.assertEqual(client.OPENAI_TTS_SPEED, 1.0)

    def test_server_keys_and_labels_are_one_voice(self):
        import app  # noqa: PLC0415
        with patch.object(client, "TTS_CHAIN", ["openai", "edge"]):
            labels = {app.clip_voice_label("openai", v, e, "x") for e in app.EMOTIONS for v in VOICES}
            self.assertEqual(len(labels), 1, labels)
            keys = {app.tts_key("Haan ji.", None, e, provider="openai") for e in app.EMOTIONS}
            self.assertEqual(len(keys), 1)                  # one clip per sentence, not one per emotion

    def test_live_wav_clip_is_cached_with_real_sizes(self):
        import struct  # noqa: PLC0415

        import app  # noqa: PLC0415
        hdr = b"RIFF\xff\xff\xff\xffWAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 24000, 48000, 2, 16) + b"data\xff\xff\xff\xff"
        wav = hdr + b"\x01\x00" * 3000 + b"\x07"                # an odd trailing byte: dropped
        fixed = app.wav_finalize(wav)
        self.assertEqual(struct.unpack("<I", fixed[4:8])[0], len(fixed) - 8)
        self.assertEqual(struct.unpack("<I", fixed[40:44])[0], 6000)
        self.assertEqual(fixed[44:], b"\x01\x00" * 3000)
        self.assertEqual(app.wav_finalize(b"\xff\xf3" + b"\x00" * 500), b"\xff\xf3" + b"\x00" * 500)

        def fake_synth(text, voice=None, emotion="neutral", words=None, info=None, provider=None):
            self.assertTrue(info.get("live_fmt"))
            info["provider"] = "openai"
            yield wav[:100]
            yield wav[100:]

        with patch.object(app, "synthesize_stream", fake_synth), patch.object(app, "_disk_put") as put, \
                patch.object(app, "_clip_to_cache") as to_cache, patch.object(app, "TTS_CACHE", {}), \
                patch.object(app, "TTS_CUES", {}), patch.object(app, "TTS_WORDS", {}), \
                patch.object(client, "TTS_CHAIN", ["openai", "edge"]):
            job = app.TtsJob("Live clip.", None, "neutral", provider="openai")
            job.run()
            streamed = b"".join(job.stream(timeout_s=1))
            self.assertEqual(streamed, wav)                    # the card got the stream as it came
            key = app.tts_key("Live clip.", None, "neutral", provider="openai")
            self.assertEqual(app.TTS_CACHE[key], fixed)
            for _ in range(50):                               # pitch check + MP3 run on their own thread
                if to_cache.called:
                    break
                import time  # noqa: PLC0415
                time.sleep(0.01)
            self.assertEqual(to_cache.call_args[0][:2], (key, fixed))
            put.assert_not_called()                           # the disk gets the checked (MP3) copy, not this one

    def test_off_pitch_live_clip_is_not_kept(self):
        import math  # noqa: PLC0415
        import struct  # noqa: PLC0415

        import app  # noqa: PLC0415

        def tone(hz, secs=1.5):
            pcm = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * hz * i / 24000))) for i in range(int(24000 * secs)))
            return app.wav_finalize(b"RIFF\xff\xff\xff\xffWAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 24000, 48000, 2, 16)
                                    + b"data\xff\xff\xff\xff" + pcm)
        on, off = tone(app.TTS_F0_REF), tone(app.TTS_F0_REF * 1.3)
        self.assertAlmostEqual(app.pcm_f0_median(on[44:]), app.TTS_F0_REF, delta=8)
        self.assertFalse(app.wav_pitch_off(on))
        self.assertTrue(app.wav_pitch_off(off))
        with patch.object(app, "mp3_to_pcm", return_value=off[44:]):   # an MP3 clip is decoded (ffmpeg) and checked too
            self.assertTrue(app.wav_pitch_off(b"\xff\xf3" + b"\x00" * 5000))
        with patch.object(app, "mp3_to_pcm", return_value=None):       # no ffmpeg: unknown, kept
            self.assertFalse(app.wav_pitch_off(b"\xff\xf3" + b"\x00" * 5000))
        with patch.object(app, "_disk_put") as put, patch.object(app, "wav_to_mp3", return_value=None), \
                patch.object(app, "TTS_CACHE", {"k": off, "k2": on}):
            app._clip_to_cache("k", off, [], [])
            app._clip_to_cache("k2", on, [], [])
            self.assertNotIn("k", app.TTS_CACHE)               # dropped: a repeat renders it again
            self.assertIs(app.TTS_CACHE["k2"], on)
            self.assertEqual([c[0][0] for c in put.call_args_list], ["k2"])


class CardPlaysOneVoice(unittest.TestCase):
    """The card itself never changes the voice: no rate / pitch on her speaker element, no talking video with its own
    sound, no browser voice while a server voice is locked."""

    @classmethod
    def setUpClass(cls):
        cls.src = EMB.read_text(encoding="utf-8")

    def test_no_rate_or_pitch_on_the_speaker(self):
        # 2026-12-10 owner "bahut fast bolti hai, thoda dheere": ONE fixed rate for every clip (CLIP_RATE, pitch kept),
        # so it is still one voice; never a per-clip rate or a pitch change
        for m in re.finditer(r"(SPK\.el|\ba)\.(?:default)?[pP]laybackRate\s*=\s*([^;]+);", self.src):
            self.assertEqual(m.group(2).strip(), "CLIP_RATE", m.group(0))
        self.assertIn("a.preservesPitch = true", self.src)
        self.assertIsNone(re.search(r"\.detune\b", self.src))

    def test_every_video_element_is_muted_except_the_live_stream(self):
        tags = re.findall(r"<video\s[^>]*>", self.src)          # real elements (a bare "<video>" is in comments)
        self.assertGreaterEqual(len(tags), 5)
        for m in re.finditer(r'const (\w+) = document\.createElement\("video"\);', self.src):   # the M3 talk takes
            self.assertIn(f"{m.group(1)}.muted = true", self.src[m.end():m.end() + 200])
        for tag in tags:
            if 'id="live"' in tag:
                continue
            self.assertIn("muted", tag, tag)
        self.assertIn("v.muted = true", self.src)             # the pre-rendered talking video (tvStart) stays silent

    def test_browser_voice_only_without_a_locked_server_voice(self):
        i = self.src.index("if (state.ttsP) {")
        self.assertLess(i, self.src.index("return sayBrowser(c);"))
        self.assertEqual(self.src.count("speechSynthesis.speak("), 1)

    def test_every_tts_request_carries_the_lock(self):
        # every /tts URL the card builds goes through ttsUrl / ttsQ (which append &p=<locked provider>)
        bare = [m.start() for m in re.finditer(r'"/tts\?text="', self.src)]
        self.assertEqual(len(bare), 2, "a /tts URL outside ttsUrl")   # ttsUrl itself + the head prefetch (adds &p= itself)
        head = self.src[bare[0]:bare[0] + 300] if bare else ""
        self.assertTrue("&p=" in head or "ttsQ" in head)


if __name__ == "__main__":
    unittest.main()
