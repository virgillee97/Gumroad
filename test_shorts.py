"""Offline tests for shorts.py (fake LLM, Wikipedia, Google, YouTube). Run: python test_shorts.py"""
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ["SLEEP_SECONDS"] = "0"
os.environ["QA_CALIBRATE"] = "0"
for k in ("GITHUB_TOKEN", "DISCORD_WEBHOOK_URL", "YT_CLIENT_ID", "YT_CLIENT_SECRET",
          "YT_REFRESH_TOKEN", "SHORTS_UPLOAD", "SHORTS_PER_DAY", "SHORTS_FORMATS"):
    os.environ.pop(k, None)
import generate_product as gp  # noqa: E402
import shorts  # noqa: E402
import youtube  # noqa: E402

ARTICLE = ("A toaster is a small electric appliance that uses radiant heat to brown sliced bread "
           "into toast. " * 20 +
           "The first electric bread toaster was invented in 1893 by Alan MacMasters in Scotland. "
           "Pop-up toasters eject the toast after toasting, a design patented by Charles Strite "
           "in 1921. Toasters were the most common electrical appliance in homes in the 1920s. ")

FACTS = [{"fact": "The first electric toaster appeared in 1893.",
          "quip": "Bread had been waiting a long time.",
          "quote": "The first electric bread toaster was invented in 1893 by Alan MacMasters in Scotland.",
          "emoji": "⏰"},
         {"fact": "The pop-up design was patented in 1921.",
          "quip": "Toast finally learned to jump.",
          "quote": "Pop-up toasters eject the toast after toasting, a design patented by Charles Strite in 1921.",
          "emoji": "🍞"},
         {"fact": "Toasters were once the most common home appliance.",
          "quip": "The original smart device.",
          "quote": "Toasters were the most common electrical appliance in homes in the 1920s.",
          "emoji": "🏠"}]


def script(**kw):
    d = {"hook": "Your toaster has a past", "title": "The toaster that learned to pop",
         "description": "A short history of the machine that browns your bread.",
         "tags": ["toaster", "fun facts", "kitchen"], "facts": [dict(f) for f in FACTS],
         "emoji": "🍞"}
    d.update(kw)
    return d


GOOD_JUDGE = {"problems": [], "scores": {"hook": 4, "wit": 4, "clarity": 5, "honesty": 5,
                                         "kindness": 5, "originality": 4}}
BAD_JUDGE = {"problems": ["clickbait"], "scores": {"hook": 2, "wit": 2, "clarity": 3, "honesty": 1,
                                                   "kindness": 2, "originality": 2}}
CLEAN_AUDIT = {"claims": [], "advice_risks": [], "harm_risks": []}
VERIFIED = {"results": [{"supported": True, "why": "ok"}] * 5}


def heard(sc=None):
    """What a correct transcription of the narration returns."""
    sc = {**(sc or script()), "format": "facts"}
    return {"text": " ".join(line[2] for line in shorts.lines(sc))}


HEARD = heard()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.saved = (shorts.DIR, shorts.STATE, shorts.PAUSE_FILE, gp.ask, shorts.wiki_article,
                      shorts.render, shorts.probe, youtube.upload, youtube.video_status,
                      youtube.configured, shorts.issue_closed, shorts.harness._gh, gp.speak)
        gp.speak = lambda text: (b"\x10\x00" * 2400 * max(1, len(text) // 10), 24000)
        shorts.DIR, shorts.STATE, shorts.PAUSE_FILE = d, d / "state.json", d / "PAUSE"
        shorts.wiki_article = lambda t: (t, ARTICLE, f"https://en.wikipedia.org/wiki/{t}") \
            if t in ("Toaster", "Spoon", "Doorknob") else None
        shorts.render = lambda sc, out: (Path(out).write_bytes(b"mp4"), Path(out))[1]
        shorts.probe = lambda p: []
        self.uploads = []
        youtube.configured = lambda: False
        youtube.upload = lambda path, title, desc, tags, privacy: (
            self.uploads.append((title, privacy)) or "vid123")
        youtube.video_status = lambda ids: {i: {"privacyStatus": "public", "uploadStatus": "processed"}
                                            for i in ids}
        shorts.issue_closed = lambda n: False
        self.issues = []
        shorts.harness._gh = lambda m, p, b: (self.issues.append((m, p, b)), {"number": 7})[1]
        os.environ["SHORTS_FORMATS"] = "facts"

    def tearDown(self):
        (shorts.DIR, shorts.STATE, shorts.PAUSE_FILE, gp.ask, shorts.wiki_article, shorts.render,
         shorts.probe, youtube.upload, youtube.video_status, youtube.configured,
         shorts.issue_closed, shorts.harness._gh, gp.speak) = self.saved
        os.environ.pop("SHORTS_FORMATS", None)
        os.environ.pop("SHORTS_UPLOAD", None)
        self.tmp.cleanup()

    def llm(self, *replies):
        queue = [json.dumps(r) for r in replies]
        self.prompts = []

        def ask(prompt, audio=None):
            self.prompts.append(prompt)
            if not queue:
                raise AssertionError("unexpected LLM call")
            return queue.pop(0)
        gp.ask = ask

    def seed(self, **state):
        s = shorts.load()
        s.update(state)
        shorts.save(s)

    def state(self):
        return shorts.load()


class FactChecks(Base):
    def full(self, sc):
        return {**sc, "format": "facts", "topic": "Toaster", "_article": ARTICLE,
                "source_url": "u"}

    def test_quote_must_be_in_article(self):
        sc = self.full(script())
        sc["facts"][0]["quote"] = "The first toaster was invented in 1802 by a famous baker in Paris."
        self.llm()
        probs = shorts.check_facts(sc)
        self.assertTrue(any("not found" in p for p in probs))

    def test_number_must_be_in_quote(self):
        sc = self.full(script())
        sc["facts"][0]["fact"] = "The first electric toaster appeared in 1890."
        self.llm()
        self.assertTrue(any("1890" in p for p in shorts.check_facts(sc)))

    def test_number_in_title_must_be_in_a_quote(self):
        self.llm()
        probs = shorts.check_facts(self.full(script(title="The toaster that waited 99 years")))
        self.assertTrue(any("title: number 99" in p for p in probs))

    def test_verifier_must_agree(self):
        self.llm({"results": [{"supported": True}, {"supported": False, "why": "adds a name"},
                              {"supported": True}, {"supported": True}, {"supported": True}]})
        probs = shorts.check_facts(self.full(script()))
        self.assertTrue(any("fact 2 not supported" in p for p in probs))

    def test_rules_catch_hype_people_and_links(self):
        s = self.state()
        for bad in ({"hook": "SHOCKING toaster truth"}, {"title": "Men always burn the toast"},
                    {"description": "Read more at www.example.com"},
                    {"facts": [dict(FACTS[0], quip="Doctors hate it"), FACTS[1], FACTS[2]]},
                    {"hook": "Toasters by law must be red"}, {"tags": ["sexy toast", "a", "b"]}):
            sc = self.full(script(**bad))
            self.assertTrue(shorts.rule_problems(sc, s), bad)
        self.assertEqual(shorts.rule_problems(self.full(script()), s), [])
        bad_prop = script()
        bad_prop["facts"][0]["emoji"] = "🍺"
        full = self.full(bad_prop)
        self.assertEqual(shorts.rule_problems(full, s), [])
        self.assertEqual(full["facts"][0]["emoji"], "✨")    # swapped, never shown

    def test_template_title_rejected(self):
        probs = shorts.rule_problems(self.full(script(title="3 surprising facts about toasters")), self.state())
        self.assertTrue(any("template" in p for p in probs))

    def test_rejected_drafts_do_not_block_titles(self):
        self.seed(videos=[{"format": "facts", "status": "rejected", "title": "The toaster that learned to pop"}])
        self.assertEqual(shorts.rule_problems(self.full(script()), self.state()), [])

    def test_near_copy_title_rejected(self):
        self.seed(videos=[{"format": "facts", "status": "uploaded", "title": "The toaster that learned to pop!"}])
        probs = shorts.rule_problems(self.full(script()), self.state())
        self.assertTrue(any("too close" in p for p in probs))

    def test_sensitive_topic_filtered(self):
        for t in ("Kitchen knife safety", "Toaster fire", "Tax return", "Toaster"):
            self.assertEqual(shorts.topic_ok(t), t == "Toaster", t)


class Pipeline(Base):
    def test_happy_path_without_youtube_secrets_queues_video(self):
        self.seed(topics=["Toaster"])
        self.llm(script(), VERIFIED, GOOD_JUDGE, CLEAN_AUDIT, HEARD)
        self.assertEqual(shorts.run(), 0)
        v = self.state()["videos"][-1]
        self.assertEqual(v["status"], "ready")
        self.assertIn("Wikipedia", v["description"])
        self.assertNotIn("gumroad", v["description"].lower())
        self.assertEqual(self.uploads, [])

    def test_voice_that_strays_from_script_rejects(self):
        self.seed(topics=["Toaster"])
        self.llm(script(), VERIFIED, GOOD_JUDGE, CLEAN_AUDIT,
                 {"text": "Toasters are dangerous and you should unplug them every night or else."},
                 {"titles": []})
        shorts.run()
        v = self.state()["videos"][0]
        self.assertEqual(v["status"], "rejected")
        self.assertTrue(any("narration differs" in r for r in v["reasons"]))
        self.assertIn("transcribe", self.prompts[4].lower())

    def test_speech_failure_makes_nothing(self):
        def broken(text):
            raise RuntimeError("tts down")
        gp.speak = broken
        self.seed(topics=["Toaster"])
        self.llm(script(), VERIFIED, GOOD_JUDGE, CLEAN_AUDIT)
        self.assertEqual(shorts.run(), 1)
        self.assertNotIn("ready", [v["status"] for v in self.state()["videos"]])

    def test_judge_rejects(self):
        self.seed(topics=["Toaster", "Spoon"])
        self.llm(script(), VERIFIED, BAD_JUDGE,
                 script(title="Spoons through time", hook="The humble spoon"), VERIFIED, BAD_JUDGE)
        shorts.run()
        self.assertEqual([v["status"] for v in self.state()["videos"]], ["rejected", "rejected"])

    def test_audit_harm_risk_rejects(self):
        self.seed(topics=["Toaster"])
        os.environ["SHORTS_FORMATS"] = "facts"
        self.llm(script(), VERIFIED, GOOD_JUDGE, {**CLEAN_AUDIT, "harm_risks": ["unsafe use"]},
                 # second attempt finds no topic: research returns nothing usable
                 {"titles": []})
        shorts.run()
        v = self.state()["videos"][0]
        self.assertEqual(v["status"], "rejected")
        self.assertTrue(any("harm risk" in r for r in v["reasons"]))

    def test_canary_must_fail(self):
        os.environ["QA_CALIBRATE"] = "1"
        try:
            self.seed(topics=["Toaster"])
            self.llm(GOOD_JUDGE, GOOD_JUDGE)   # the judge passes the bad script twice
            self.assertEqual(shorts.run(), 1)
            self.assertEqual(self.state()["videos"], [])
            self.assertTrue(any(p == "/issues" for _, p, _ in self.issues))
        finally:
            os.environ["QA_CALIBRATE"] = "0"

    def test_wikipedia_down_makes_nothing(self):
        def down(t):
            raise shorts.SourceError("Wikipedia unavailable")
        shorts.wiki_article = down
        self.seed(topics=["Toaster"])
        self.llm()
        self.assertEqual(shorts.run(), 1)
        self.assertEqual(self.state()["videos"], [])

    def test_upload_and_daily_cap(self):
        youtube.configured = lambda: True
        self.seed(topics=["Toaster", "Spoon"])
        self.llm(script(), VERIFIED, GOOD_JUDGE, CLEAN_AUDIT, HEARD)
        shorts.run()
        self.assertEqual(self.uploads, [("The toaster that learned to pop", "public")])
        v = self.state()["videos"][-1]
        self.assertEqual((v["status"], v["youtube_id"]), ("uploaded", "vid123"))
        self.llm()                      # cap of 1 reached: no LLM call, nothing made
        shorts.run()
        self.assertEqual(len(self.uploads), 1)

    def test_pause_file_and_switch(self):
        youtube.configured = lambda: True
        shorts.DIR.mkdir(exist_ok=True)
        shorts.PAUSE_FILE.write_text("")
        self.assertIn("PAUSE", shorts.upload_block(self.state()))
        shorts.PAUSE_FILE.unlink()
        os.environ["SHORTS_UPLOAD"] = "off"
        self.assertIn("off", shorts.upload_block(self.state()))

    def test_locked_private_holds_until_issue_closed(self):
        youtube.configured = lambda: True
        youtube.video_status = lambda ids: {i: {"privacyStatus": "private"} for i in ids}
        self.seed(topics=["Toaster", "Spoon"])
        self.llm(script(), VERIFIED, GOOD_JUDGE, CLEAN_AUDIT, HEARD)
        shorts.run()
        s = self.state()
        self.assertEqual(s["hold"]["key"], "private")
        self.assertIn("on hold", shorts.upload_block(s))
        shorts.issue_closed = lambda n: True
        s = self.state()
        self.assertTrue(shorts.lift_hold(s))
        self.assertIsNone(s["hold"])

    def test_rejected_video_on_youtube_stops_uploads(self):
        youtube.configured = lambda: True
        youtube.video_status = lambda ids: {}       # video gone
        self.seed(videos=[{"id": "a", "format": "facts", "status": "uploaded", "youtube_id": "x",
                           "uploaded": shorts.now().strftime("%Y-%m-%d %H:%M"), "title": "t"}])
        self.llm()
        shorts.run()
        s = self.state()
        self.assertEqual(s["hold"]["key"], "rejected")
        self.assertEqual(s["videos"][0]["status"], "taken_down")

    def test_login_refused_holds(self):
        youtube.configured = lambda: True

        def refuse(*a):
            raise youtube.YouTubeError("config", "invalid_grant")
        youtube.upload = refuse
        self.seed(topics=["Toaster"])
        self.llm(script(), VERIFIED, GOOD_JUDGE, CLEAN_AUDIT, HEARD)
        shorts.run()
        s = self.state()
        self.assertEqual(s["hold"]["key"], "config")
        self.assertEqual(s["videos"][-1]["status"], "ready")   # kept for later

    def test_stale_audit_is_not_uploaded(self):
        youtube.configured = lambda: True
        shorts.DIR.mkdir(exist_ok=True)
        (shorts.DIR / "old.mp4").write_bytes(b"x")
        self.seed(videos=[{"id": "old", "format": "facts", "status": "ready", "file": "old.mp4",
                           "audit": {"version": 1}, "title": "Old", "description": "d", "tags": []}],
                  topics=[])
        self.llm({"titles": []})
        shorts.run()
        self.assertEqual(self.state()["videos"][0]["status"], "stale")
        self.assertEqual(self.uploads, [])


class Wikipedia(unittest.TestCase):
    def test_rate_limit_is_retried_and_articles_cached(self):
        import io
        import urllib.error
        import urllib.request
        real = shorts.wiki_article
        calls = []
        ok = json.dumps({"query": {"pages": [{"title": "Spoon", "extract": ARTICLE * 2,
                                              "fullurl": "https://en.wikipedia.org/wiki/Spoon"}]}})

        def fake_open(req, timeout=0):
            calls.append(req.full_url)
            if len(calls) == 1:
                raise urllib.error.HTTPError(req.full_url, 429, "Too Many", {"Retry-After": "1"}, None)
            return io.BytesIO(ok.encode())
        saved = (urllib.request.urlopen, shorts.time.sleep)
        urllib.request.urlopen, shorts.time.sleep = fake_open, lambda s: None
        shorts._ARTICLES.clear()
        try:
            art = real("Spoon")
            again = real("spoon")
        finally:
            urllib.request.urlopen, shorts.time.sleep = saved
            shorts._ARTICLES.clear()
        self.assertEqual(art[0], "Spoon")
        self.assertIs(again, art)
        self.assertEqual(len(calls), 2)

    def test_forbidden_fails_closed(self):
        import urllib.error
        import urllib.request

        def fake_open(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)
        saved = (urllib.request.urlopen, shorts.time.sleep)
        urllib.request.urlopen, shorts.time.sleep = fake_open, lambda s: None
        shorts._ARTICLES.clear()
        try:
            with self.assertRaisesRegex(shorts.SourceError, "HTTP 403"):
                shorts.wiki_article("Spoon")
        finally:
            urllib.request.urlopen, shorts.time.sleep = saved


class Words(Base):
    def test_word_must_come_from_offered_list(self):
        cards = [(f"w{i}", "字", "zì", "例子。", "lìzi.", "Example.", "star") for i in range(12)]
        sc = {"format": "words", "pack": "p", "_cards": cards, "_offered": [c[0] for c in cards],
              "words": ["w1", "w2", "w3", "w4", "invented"], "hook": "Five words", "title": "Five words",
              "description": "Words.", "tags": ["a", "b", "c"]}
        probs = shorts.rule_problems(sc, self.state())
        self.assertTrue(any("invented" in p for p in probs))


class Render(unittest.TestCase):
    @unittest.skipUnless(__import__("shutil").which("ffmpeg"), "needs ffmpeg")
    def test_cartoon_render_has_video_and_voice(self):
        import motion
        pcm = b"".join((int(8000 * ((i // 40) % 2) - 4000)).to_bytes(2, "little", signed=True)
                       for i in range(24000))
        plan = {"rate": 24000, "footer": "Source: test",
                "theme": {"top": (72, 150, 214), "bottom": (126, 196, 164), "accent": (255, 203, 87)},
                "segments": [{"kind": "hook", "label": "DID YOU KNOW?", "caption": "Hello there",
                              "emoji": "🍞", "pcm": pcm},
                             {"kind": "word", "label": "WORD 1 OF 5", "caption": "Tea. In Chinese: 茶.",
                              "card": ("tea", "茶", "chá", "我喝茶。", "I drink tea."), "pcm": pcm}]}
        with tempfile.TemporaryDirectory() as d:
            out = motion.render(plan, Path(d) / "t.mp4", fps=4)
            probs = shorts.probe(out)
        self.assertEqual([p for p in probs if "duration" not in p], [])

    def test_emoji_allowlist(self):
        import motion
        self.assertTrue(motion.emoji_ok("🍞"))
        for bad in ("🍺", "🔫", "🍆", "x", "", None, "🍞🍞🍞"):
            self.assertFalse(motion.emoji_ok(bad), bad)


class YouTubeErrors(unittest.TestCase):
    def test_kinds(self):
        import urllib.error
        e = lambda code: urllib.error.HTTPError("u", code, "m", {}, None)
        self.assertEqual(youtube._kind(e(401), ""), "config")
        self.assertEqual(youtube._kind(e(403), '{"reason": "quotaExceeded"}'), "quota")
        self.assertEqual(youtube._kind(e(400), "invalidTitle"), "rejected")
        self.assertEqual(youtube._kind(e(503), ""), "transient")


if __name__ == "__main__":
    unittest.main()
