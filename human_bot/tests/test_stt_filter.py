"""STT clean-up (llm/client.py): prompt echoes and background segments never become a customer turn."""
import unittest

import llm.client as c


def seg(text, nsp=0.05, lp=-0.2, cr=1.2):
    return {"text": text, "no_speech_prob": nsp, "avg_logprob": lp, "compression_ratio": cr}


class SttFilter(unittest.TestCase):
    def test_prompt_instruction_is_noise(self):
        for t in ("Hinglish, Roman.", "Hinglish, Roman script.", "Roman"):   # 2026-11-06 screenshot
            self.assertTrue(c._STT_NOISE.match(t), t)
        self.assertNotIn("Hinglish", c.STT_PROMPT)

    def test_prompt_echo_dropped_only_when_unsure(self):
        unsure = {"segments": [seg("brake se awaaz aa rahi hai", nsp=0.4, lp=-0.7)]}
        sure = {"segments": [seg("brake se awaaz aa rahi hai")]}
        self.assertEqual(c._keep_foreground(unsure), "")
        self.assertEqual(c._keep_foreground(sure), "brake se awaaz aa rahi hai")

    def test_background_segment_dropped(self):
        d = {"segments": [seg("Meri Creta hai."), seg("aur phir woh bola", nsp=0.8, lp=-0.9), seg("xx xx xx", lp=-1.4)]}
        self.assertEqual(c._keep_foreground(d), "Meri Creta hai.")

    def test_plain_json_still_works(self):
        self.assertEqual(c._keep_foreground({"text": " DL 3C 1234 "}), "DL 3C 1234")


class SttShortAnswers(unittest.TestCase):
    """2026-11-30 voice audit: valid short answers must survive the foreground filter."""

    def test_short_answer_in_prompt_is_not_an_echo(self):
        # "Haan ji" / "kitna lagega" are words of STT_PROMPT, but a customer says them all the time
        for t in ("Haan ji.", "haan ji", "Kitna lagega?", "service", "AC"):
            self.assertFalse(c._echoes_prompt(t), t)
            self.assertEqual(c._keep_foreground({"segments": [seg(t, nsp=0.35, lp=-0.7)]}), t.strip())

    def test_long_prompt_echo_still_dropped(self):
        echo = "meri gaadi ki service karwani hai, brake se awaaz aa rahi hai"
        self.assertTrue(c._echoes_prompt(echo))
        self.assertEqual(c._keep_foreground({"segments": [seg(echo, nsp=0.3)]}), "")

    def test_echo_is_whole_words_only(self):
        self.assertFalse(c._echoes_prompt("ji meri gaad"))   # not a word-for-word read-back

    def test_one_word_answers_on_a_short_clip_pass(self):
        # short clips: Whisper's no_speech_prob is high / logprob low even on a clear "haan"
        for t in ("Haan.", "Ok.", "Nahi.", "Ji.", "Creta.", "Theek hai.", "98104 52761", "Kal."):
            self.assertEqual(c._keep_foreground({"segments": [seg(t, nsp=0.7, lp=-1.1)]}), t, t)

    def test_clear_non_speech_short_answer_still_dropped(self):
        self.assertEqual(c._keep_foreground({"segments": [seg("Ok.", nsp=0.95, lp=-0.9)]}), "")
        self.assertEqual(c._keep_foreground({"segments": [seg("Haan.", nsp=0.1, lp=-1.8)]}), "")

    def test_long_background_sentence_keeps_strict_bar(self):
        d = {"segments": [seg("aur phir woh bola ki kal aayega", nsp=0.7, lp=-1.1)]}
        self.assertEqual(c._keep_foreground(d), "")

    def test_thank_you_kept_when_confident(self):
        self.assertEqual(c._keep_foreground({"segments": [seg("Thank you.", nsp=0.02, lp=-0.2)]}), "Thank you.")
        self.assertEqual(c._keep_foreground({"segments": [seg("Bye.", nsp=0.05, lp=-0.3)]}), "Bye.")
        self.assertFalse(c._STT_NOISE.match("Thank you."))

    def test_thank_you_dropped_when_unsure(self):
        self.assertEqual(c._keep_foreground({"segments": [seg("Thank you.", nsp=0.4, lp=-0.5)]}), "")
        self.assertEqual(c._keep_foreground({"segments": [seg("Thanks for watching!", nsp=0.01, lp=-0.1)]}), "")
        self.assertTrue(c._STT_NOISE.match("Thanks for watching!"))

    def test_phone_prompt_sample_number_never_becomes_a_lead(self):
        d = {"segments": [seg("mera mobile number hai 98104 52763", nsp=0.05, lp=-0.2)]}
        self.assertEqual(c._keep_foreground(d, c.STT_PROMPT_PHONE), "")
        self.assertEqual(c._keep_foreground({"text": "7 0 4 2 8 1 6 9 5 3"}), "")
        real = {"segments": [seg("mera number hai 98765 11223", nsp=0.05, lp=-0.2)]}
        self.assertEqual(c._keep_foreground(real, c.STT_PROMPT_PHONE), "mera number hai 98765 11223")

    def test_phone_prompt_echo_dropped(self):
        echo = "Number hai 7 0 4 2"
        self.assertTrue(c._echoes_prompt("mera mobile number hai", c.STT_PROMPT_PHONE))
        self.assertFalse(c._echoes_prompt("mera mobile number hai"))
        self.assertEqual(c._keep_foreground({"segments": [seg(echo, nsp=0.3)]}, c.STT_PROMPT_PHONE), "")

    def test_wrong_script_detected(self):
        self.assertTrue(c._wrong_script("ہاں جی"))
        self.assertTrue(c._wrong_script("হ্যাঁ"))
        self.assertFalse(c._wrong_script("हाँ जी"))
        self.assertFalse(c._wrong_script("haan ji, Creta hai"))


class SttWrongScriptRetry(unittest.TestCase):
    def test_groq_retries_urdu_as_hindi(self):
        import json
        from unittest import mock
        calls = []

        class Resp:
            def __init__(self, body):
                self.body = body

            def read(self):
                return self.body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_read_all(method, url, body, headers, timeout):   # Groq Whisper goes through the keep-alive pool
            body = body.decode("utf-8", "ignore")
            calls.append('name="language"' in body)
            text = "हाँ जी" if 'name="language"' in body else "ہاں جی"
            return Resp(json.dumps({"text": text, "segments": [seg(text)]}).encode()).read()

        with mock.patch.object(c, "GROQ_KEY", "k"), mock.patch.object(c.netpool, "read_all", fake_read_all):
            self.assertEqual(c._transcribe_groq(b"RIFFxxxx", "audio/wav"), "हाँ जी")
        self.assertEqual(calls, [False, True])


class DeepgramShortAnswers(unittest.TestCase):
    def _run(self, transcript, conf):
        import json
        from unittest import mock

        class Resp:
            def read(self):
                return json.dumps({"results": {"channels": [{"alternatives": [{"transcript": transcript, "confidence": conf}]}]}}).encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        with mock.patch.object(c, "DEEPGRAM_KEY", "k"), mock.patch.object(c.urllib.request, "urlopen", lambda req, timeout=0: Resp()):
            return c._transcribe_deepgram(b"x", "audio/webm")

    def test_one_word_answer_at_lower_confidence_passes(self):
        self.assertEqual(self._run("Haan.", 0.38), "Haan.")
        self.assertEqual(self._run("Okay.", 0.36), "Okay.")

    def test_faint_sentence_still_dropped(self):
        self.assertEqual(self._run("aur phir woh bola ki kal aayega", 0.38), "")
        self.assertEqual(self._run("Haan.", 0.2), "")

    def test_confident_thank_you_kept(self):
        self.assertEqual(self._run("Thank you.", 0.95), "Thank you.")


if __name__ == "__main__":
    unittest.main()
