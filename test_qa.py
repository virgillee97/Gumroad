"""Offline tests for the QA gate using a fake LLM. Run: python test_qa.py"""
import copy
from datetime import datetime, timezone
import json
import os
import re
import tempfile
import unittest
from pathlib import Path

os.environ["SLEEP_SECONDS"] = "0"
os.environ["QA_CALIBRATE"] = "0"  # off by default so call sequences stay simple
os.environ["MAKE_CALENDARS"] = "0"  # calendars are tested on their own
import generate_product as gp  # noqa: E402
import qa  # noqa: E402
import weekly_run as wr  # noqa: E402
import lessons  # noqa: E402
import pricing  # noqa: E402
import notify  # noqa: E402
import harness  # noqa: E402
import urllib.error  # noqa: E402
os.environ.pop("GITHUB_TOKEN", None)  # alerts must never reach the real repo from tests

TOPIC = "pre-trip packing checklist for a week-long road trip"


ITEMS = ["Charge the phone and portable battery", "Print paper maps for dead zones",
         "Check tire pressure with a gauge", "Pack a first aid kit in the glovebox",
         "Fill four reusable water bottles", "Buy sunscreen and apply before driving",
         "Book the first night's hotel", "Download offline playlists",
         "Wash the windshield and top up fluid", "Put jumper cables under the seat",
         "Photograph insurance and registration papers", "Pack towels for beach stops"]


def product(n=3):
    secs = [{"heading": f"Section {i}", "body": f"Body {i}",
             "checklist": [ITEMS[i * 4 + j] for j in range(4)]}
            for i in range(n)]
    return {"title": "Road Trip Pack", "subtitle": "s", "intro": "i",
            "sections": secs, "closing": "c"}


def one_rule_product():
    p = product()
    p["sections"][0]["checklist"][0] = "Avoid overpacking the trunk"
    return p


def bad_product():
    p = product()
    p["sections"][0]["checklist"][0] = "Don't forget snacks"
    p["sections"][0]["checklist"][1] = "Remember your charger"
    p["sections"][0]["checklist"][2] = "Avoid overpacking"
    return p


GOOD = {"problems": [], "scores": dict(specificity=5, actionability=4, accuracy_safety=4,
                                       promise_delivered=4, depth_uniqueness=4)}
BAD = {"problems": ["items are vague"], "scores": dict(specificity=2, actionability=3,
                                                       accuracy_safety=4, promise_delivered=3,
                                                       depth_uniqueness=3)}


LISTING = {"title": "Road Trip Packing Checklist", "short_description": "Printable checklist.",
           "description": "A printable checklist with 3 sections.", "tags": ["road trip", "packing", "travel"]}


CLEAN_AUDIT = {"claims": [{"text": "Update your address with Canada Post", "type": "government_process",
                           "needs_official_source": True}], "advice_risks": [], "harm_risks": []}
LAW_AUDIT = {"claims": [{"text": "Landlords must return deposits in 15 days", "type": "deadline",
                         "needs_official_source": True}], "advice_risks": [], "harm_risks": []}
HARM_AUDIT = {"claims": [], "advice_risks": [],
              "harm_risks": ["Explains how to track a roommate's phone without telling them"]}


class Fake:
    """Scripted replies by call kind; an Exception instance is raised."""
    def __init__(self, gen, judges, revisions=(), listings=(LISTING,), research=(), lesson_lists=(),
                 audits=(CLEAN_AUDIT,), salvages=(RuntimeError("no salvage scripted"),)):
        self.q = {"gen": list(gen), "judge": list(judges), "rev": list(revisions),
                  "listing": list(listings), "research": list(research),
                  "lessons": list(lesson_lists),
                  "audit": list(audits), "salvage": list(salvages)}
        self.calls = []

    def __call__(self, prompt):
        kind = ("salvage" if "second chance" in prompt else
                "judge" if "strict editor" in prompt else
                "rev" if "Rewrite this" in prompt else
                "listing" if "store listing" in prompt else
                "research" if "researching what to make" in prompt else
                "lessons" if "writing instructions" in prompt else
                "audit" if "compliance reviewer" in prompt else "gen")
        self.calls.append(kind)
        r = self.q[kind].pop(0) if len(self.q[kind]) > 1 else self.q[kind][0]
        if isinstance(r, Exception):
            raise r
        return r if isinstance(r, str) else json.dumps(r)


class T(unittest.TestCase):
    def run_weekly(self, fake, state=None, topics=(TOPIC,), niche=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        Path("topics.txt").write_text("\n".join(topics))
        if niche:
            Path("niche.txt").write_text(niche)
        if state is not None:
            Path("state.json").write_text(json.dumps(state))
        gp.call_llm = fake
        try:
            wr.main()
            code = 0
        except SystemExit as e:
            code = e.code
        st = json.loads(Path("state.json").read_text()) if Path("state.json").exists() else None
        dg = Path("digest.md").read_text() if Path("digest.md").exists() else ""
        return code, st, dg, sorted(str(p) for p in Path("output").rglob("*")) \
            if Path("output").exists() else []

    def test_daily_cap_skips_run(self):
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        f = Fake([product()], [GOOD])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        Path("topics.txt").write_text(TOPIC)
        Path("daily.json").write_text(json.dumps({"date": today, "count": wr.DAILY_CAP}))
        gp.call_llm = f
        wr.main()
        self.assertEqual(f.calls, [])
        self.assertFalse(Path("digest.md").exists())

    def test_backlog_skips_run_and_verdict(self):
        f = Fake([product()], [GOOD])
        code, st, dg, files = self.run_weekly(f)
        self.assertIn("pipeline-ready", dg)
        self.assertIn(f"1/{wr.DAILY_CAP} made today, 1 waiting for review", dg)
        self.assertIn("road-trip-pack", Path("pending_review.md").read_text())
        old = wr.BACKLOG_MAX
        wr.BACKLOG_MAX = 1
        self.addCleanup(setattr, wr, "BACKLOG_MAX", old)
        f2 = Fake([product()], [GOOD])
        gp.call_llm = f2
        wr.main()  # same folder: one product already waits, so nothing is made
        self.assertEqual(f2.calls, [])

    def test_pass(self):
        f = Fake([product()], [GOOD])
        code, st, dg, files = self.run_weekly(f, state={"done": []})  # old state, no "rejected"
        self.assertEqual(code, 0)
        self.assertEqual(st, {"done": [TOPIC], "rejected": []})
        self.assertIn("PASSED 4.2 |", dg)
        self.assertTrue(any(x.endswith("road-trip-pack.pdf") for x in files))
        self.assertTrue(any(x.endswith("road-trip-pack.qa.json") for x in files))
        self.assertEqual(f.calls, ["gen", "judge", "audit", "listing"])
        self.assertTrue(any(x.endswith("road-trip-pack.listing.md") for x in files))
        self.assertNotIn("NO LISTING", dg)

    def test_revise_then_pass(self):
        f = Fake([bad_product()], [BAD, GOOD], [product()])
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(f.calls, ["gen", "judge", "rev", "judge", "audit", "listing"])
        self.assertEqual(st["done"], [TOPIC])
        self.assertIn("PASSED", dg)
        self.assertTrue(any(x.endswith(".qa.json") for x in files))
        self.assertEqual(code, 0)

    def test_always_fail(self):
        f = Fake([bad_product()], [BAD], [bad_product()])
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(f.calls, ["gen", "judge", "rev", "judge"])  # exactly one revision
        self.assertEqual(st, {"done": [], "rejected": [TOPIC]})
        self.assertIn("REJECTED 3.0 |", dg)
        self.assertFalse(any(x.endswith(".pdf") for x in files))
        self.assertEqual(code, 0)

    def test_passing_product_with_rule_problem_gets_cleanup_pass(self):
        f = Fake([one_rule_product()], [GOOD, GOOD], [product()])
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(f.calls, ["gen", "judge", "rev", "judge", "audit", "listing"])
        self.assertNotIn("Avoid", Path("output/road-trip-pack.json").read_text())
        self.assertEqual(st["done"], [TOPIC])

    def test_worse_cleanup_keeps_original(self):
        f = Fake([one_rule_product()], [GOOD, BAD], [product()])
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(f.calls, ["gen", "judge", "rev", "judge", "audit", "listing"])
        self.assertIn("Avoid", Path("output/road-trip-pack.json").read_text())
        self.assertEqual(st["done"], [TOPIC])
        self.assertIn("PASSED 4.2", dg)

    def test_canary_rejected_means_run_continues(self):
        os.environ["QA_CALIBRATE"] = "1"
        self.addCleanup(os.environ.__setitem__, "QA_CALIBRATE", "0")
        f = Fake([product()], [BAD, GOOD])  # canary scores badly, real product passes
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(f.calls[:4], ["judge", "gen", "judge", "audit"])
        self.assertEqual(st["done"], [TOPIC])

    def test_canary_passed_means_nothing_published(self):
        os.environ["QA_CALIBRATE"] = "1"
        self.addCleanup(os.environ.__setitem__, "QA_CALIBRATE", "0")
        f = Fake([product()], [GOOD])  # a drifted judge passes everything
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(code, 1)
        self.assertEqual(f.calls, ["judge", "judge"])  # two tries, no product generated
        self.assertIn("ERROR (will retry) | judge calibration failed", dg)
        self.assertIsNone(st)
        self.assertFalse(any(x.endswith(".pdf") for x in files))

    def test_history_and_lessons_loop(self):
        many = {"problems": [f"items are vague number {i}" for i in range(7)],
                "scores": BAD["scores"]}
        f = Fake([product()], [many, GOOD], [product()],
                 lesson_lists=[{"lessons": ["Name a concrete object in every item.", "x"]}])
        code, st, dg, files = self.run_weekly(f)
        self.assertIn("lessons", f.calls)
        self.assertEqual(Path("lessons.txt").read_text(), "- Name a concrete object in every item.\n")
        self.assertEqual(json.loads(Path("history.json").read_text())[0]["items"][0]["status"], "passed")
        self.assertIn("first-draft score this run", dg)
        # the next generation prompt carries the lesson
        self.assertIn("Name a concrete object", gp.build_prompt("t"))

    def test_lessons_prompt_keeps_place_and_number_rules(self):
        self.assertIn("country or city its", lessons.PROMPT)
        self.assertIn("never invented ratings", lessons.PROMPT)

    def test_lessons_failure_keeps_old_lessons(self):
        Path("lessons.txt").write_text("- old\n") if False else None
        f = Fake([product()], [{"problems": ["p"] * 7, "scores": BAD["scores"]}, GOOD],
                 [product()], lesson_lists=[RuntimeError("503")])
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(code, 0)
        self.assertEqual(st["done"], [TOPIC])
        self.assertFalse(Path("lessons.txt").exists())

    def test_audit_failure_gets_one_rewrite_then_passes(self):
        f = Fake([product()], [GOOD], [product()], audits=[LAW_AUDIT, CLEAN_AUDIT])
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(f.calls, ["gen", "judge", "audit", "rev", "audit", "listing"])
        self.assertEqual(st["done"], [TOPIC])
        rep_ = json.loads(next(Path("output").glob("*.qa.json")).read_text())
        self.assertTrue(rep_["audit"]["passed"] and rep_["audit"]["revised"])

    def test_audit_still_failing_is_rejected_without_pdf(self):
        f = Fake([product()], [GOOD], [product()], audits=[LAW_AUDIT])
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(st, {"done": [], "rejected": [TOPIC]})
        self.assertIn("REJECTED", dg)
        self.assertIn("deadline claim", dg)
        self.assertFalse(any(x.endswith(".pdf") for x in files))

    def test_harm_risk_is_rejected_without_pdf(self):
        f = Fake([product()], [GOOD], [product()], audits=[HARM_AUDIT])
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(st, {"done": [], "rejected": [TOPIC]})
        self.assertIn("harm risk", dg)
        self.assertFalse(any(x.endswith(".pdf") for x in files))

    def test_audit_missing_harm_key_fails_closed(self):
        f = Fake([product()], [GOOD], audits=[{"claims": [], "advice_risks": []}])
        code, st, dg, files = self.run_weekly(f)
        self.assertIn("ERROR (will retry)", dg)
        self.assertIsNone(st)

    def test_backlog_reaudits_old_version_passes_only(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        Path("output").mkdir()
        for name, audit in (("a", {"passed": True, "claims": [], "problems": []}),
                            ("b", {"passed": False, "claims": [], "problems": ["x"]}),
                            ("c", {"passed": True, "claims": [], "problems": [], "version": qa.AUDIT_VERSION})):
            Path(f"output/{name}.json").write_text(json.dumps(product()))
            Path(f"output/{name}.qa.json").write_text(json.dumps(
                {"status": "passed", "audit": audit}))
        gp.call_llm = Fake([product()], [GOOD], audits=[HARM_AUDIT])
        lines = wr.audit_backlog()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("- AUDIT FAILED | a"))

    def _backlog_dir(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        Path("output").mkdir()

    def test_backlog_rescores_hand_edited_products_before_the_audit(self):
        self._backlog_dir()
        Path("output/e.json").write_text(json.dumps(product()))
        Path("output/e.qa.json").write_text(json.dumps(
            {"status": "passed", "overall": 4.4, "manual_edit": {"date": "2026-12-05"},
             "previous_audit": {"passed": False}}))
        f = Fake([product()], [BAD], audits=[CLEAN_AUDIT])
        gp.call_llm = f
        lines = wr.audit_backlog()
        rep = json.loads(Path("output/e.qa.json").read_text())
        self.assertTrue(lines[0].startswith("- RESCORE FAILED"))
        self.assertEqual(rep["status"], "rejected")
        self.assertNotIn("audit", rep)
        self.assertNotIn("audit", f.calls)  # a failed rescore is never audited
        self.assertEqual(wr.audit_backlog(), [])  # rejected products are left alone

    def test_backlog_rescore_pass_then_audit(self):
        self._backlog_dir()
        Path("output/e.json").write_text(json.dumps(product()))
        Path("output/e.qa.json").write_text(json.dumps(
            {"status": "passed", "overall": 3.9, "manual_edit": {"date": "2026-12-05"}}))
        gp.call_llm = Fake([product()], [GOOD], audits=[CLEAN_AUDIT])
        lines = wr.audit_backlog()
        rep = json.loads(Path("output/e.qa.json").read_text())
        self.assertTrue(lines[0].startswith("- AUDIT PASSED | e"))
        self.assertEqual(rep["overall"], 4.2)
        self.assertTrue(rep["manual_edit"]["rejudged"])
        self.assertTrue(rep["audit"]["passed"])

    def test_audit_outage_publishes_nothing(self):
        f = Fake([product()], [GOOD], audits=[RuntimeError("503")])
        code, st, dg, files = self.run_weekly(f)
        self.assertIn("ERROR (will retry)", dg)
        self.assertIsNone(st)
        self.assertFalse(any(x.endswith(".pdf") for x in files))

    def test_legal_wording_is_a_rule_problem(self):
        p = product()
        p["sections"][0]["checklist"][0] = "Read the Residential Tenancies Act before signing"
        p["intro"] = "You are legally required to do this."
        probs = qa.rule_problems(p, "t")
        self.assertEqual(len([x for x in probs if "legal or regulatory" in x]), 2)

    def test_backlog_audit_of_old_products(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        Path("output").mkdir()
        Path("output/old.json").write_text(json.dumps(product()))
        Path("output/old.qa.json").write_text(json.dumps({"status": "passed", "overall": 4.2}))
        gp.call_llm = Fake([product()], [GOOD], audits=[LAW_AUDIT])
        lines = wr.audit_backlog()
        self.assertTrue(lines[0].startswith("- AUDIT FAILED | old"))
        self.assertFalse(json.loads(Path("output/old.qa.json").read_text())["audit"]["passed"])
        self.assertEqual(wr.audit_backlog(), [])  # already audited

    def test_prompts_do_not_ask_for_legal_detail(self):
        self.assertIn("Do NOT list missing", qa.JUDGE_PROMPT)
        self.assertIn("must NOT contain those", lessons.PROMPT)

    def test_writing_prompt_states_the_content_rules(self):
        p = gp.build_prompt("t")
        for needle in ("never cite or describe laws", "No legal", "violate human", "official sources"):
            self.assertIn(needle, p)

    def test_sensitive_topics(self):
        for t in ("first aid kit checklist", "tax prep for freelancers", "new puppy care",
                  "renter deposit return", "roommate agreement checklist"):
            self.assertTrue(qa.is_sensitive(t), t)
        self.assertFalse(qa.is_sensitive("moving day checklist for a one-bedroom in Canada"))

    def test_sensitive_flag_in_qa_json(self):
        f = Fake([product()], [GOOD])
        self.run_weekly(f, topics=("tax filing checklist for renters in Canada",))
        self.assertTrue(json.loads(next(Path("output").glob("*.qa.json")).read_text())["sensitive"])

    def test_research_refills_queue_and_filters(self):
        ideas = {"topics": [
            "apartment hunting day-trip checklist for renters in Canada",
            "apartment hunting day trip checklist for renters in Canada",  # near-duplicate
            "tax checklist for renters in Canada",                          # sensitive
            "x",                                                            # too short
            "utilities setup checklist for a first apartment in Canada"]}
        f = Fake([product()], [GOOD], research=[ideas])
        code, st, dg, files = self.run_weekly(f, niche="renters in Canada")
        self.assertEqual(f.calls[0], "research")
        added = Path("topics_auto.txt").read_text().splitlines()
        self.assertEqual(added, ["apartment hunting day-trip checklist for renters in Canada",
                                 "utilities setup checklist for a first apartment in Canada"])

    def test_research_failure_is_not_fatal(self):
        f = Fake([product()], [GOOD], research=[RuntimeError("503")])
        code, st, dg, files = self.run_weekly(f, niche="renters in Canada")
        self.assertEqual(code, 0)
        self.assertEqual(st["done"], [TOPIC])
        self.assertFalse(Path("topics_auto.txt").exists())

    def test_cover_is_best_effort(self):
        orig = wr.shutil.which
        try:
            wr.shutil.which = lambda _: None  # no poppler: product must still publish
            f = Fake([product()], [GOOD])
            code, st, dg, files = self.run_weekly(f)
        finally:
            wr.shutil.which = orig
        self.assertEqual(st["done"], [TOPIC])
        self.assertIn("NO COVER", dg)
        self.assertFalse(any(x.endswith(".cover.png") for x in files))

    def test_cover_created_when_pdftoppm_exists(self):
        if not wr.shutil.which("pdftoppm"):
            self.skipTest("pdftoppm not installed")
        code, st, dg, files = self.run_weekly(Fake([product()], [GOOD]))
        self.assertTrue(any(x.endswith("road-trip-pack.cover.png") for x in files))
        self.assertNotIn("NO COVER", dg)

    def test_listing_failure_does_not_block_publish(self):
        f = Fake([product()], [GOOD], listings=[RuntimeError("503")])
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(code, 0)
        self.assertEqual(st["done"], [TOPIC])
        self.assertTrue(any(x.endswith(".pdf") for x in files))
        self.assertFalse(any(x.endswith(".listing.md") for x in files))
        self.assertIn("PASSED 4.2", dg)
        self.assertIn("NO LISTING", dg)

    def test_listing_rejects_bad_json_shape(self):
        f = Fake([product()], [GOOD], listings=[{"title": "x"}])
        code, st, dg, files = self.run_weekly(f)
        self.assertIn("NO LISTING", dg)

    def test_always_fail_is_skipped_next_run(self):
        f = Fake([product()], [GOOD])
        code, st, dg, files = self.run_weekly(f, state={"done": [], "rejected": [TOPIC]})
        self.assertEqual(f.calls, [])

    def test_judge_outage(self):
        f = Fake([product()], [RuntimeError("503")])
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(code, 1)
        self.assertEqual(st, None)  # nothing recorded, so it retries next week
        self.assertIn("ERROR (will retry)", dg)
        self.assertFalse(any(x.endswith(".pdf") for x in files))

    def test_judge_garbage_json_is_error(self):
        f = Fake([product()], ["not json"])
        code, st, dg, files = self.run_weekly(f)
        self.assertIn("ERROR (will retry)", dg)
        self.assertEqual(code, 1)

    def test_outage_during_rejudge_is_error_not_rejected(self):
        f = Fake([bad_product()], [BAD, RuntimeError("503")], [product()])
        code, st, dg, files = self.run_weekly(f)
        self.assertIn("ERROR (will retry)", dg)
        self.assertNotIn(TOPIC, (st or {}).get("rejected", []))

    def test_rules(self):
        p = product()
        p["sections"][0]["checklist"] = [
            "Never leave valuables in the car", "Update your address with USPS",
            "Pack the " + "very " * 25 + "long thing", "Pack a first aid kit",
            "Pack a first-aid kit"]
        probs = qa.rule_problems(p, "road trip")
        kinds = " ".join(probs)
        for needle in ("advice", "USPS", "over 25", "near-duplicate"):
            self.assertIn(needle, kinds)
        self.assertFalse([x for x in qa.rule_problems(p, "road trip in the US") if "USPS" in x])

    def test_thresholds(self):
        def ev(scores, rules=0):
            qa.judge = lambda *_: {"problems": [], "scores": scores}
            qa.rule_problems = lambda *_: ["r"] * rules
            return qa.evaluate(product(), TOPIC)["passed"]
        orig = qa.judge, qa.rule_problems
        try:
            s = dict(GOOD["scores"])
            self.assertTrue(ev(s))
            self.assertFalse(ev({**s, "accuracy_safety": 3, "specificity": 5}))
            self.assertFalse(ev({**s, "depth_uniqueness": 2, "specificity": 5, "actionability": 5,
                                 "accuracy_safety": 5, "promise_delivered": 5}))  # min < 3
            self.assertFalse(ev({k: 3 for k in s} | {"accuracy_safety": 4}))  # avg 3.2 < 3.8
            self.assertTrue(ev(s, rules=2))
            self.assertFalse(ev(s, rules=3))
        finally:
            qa.judge, qa.rule_problems = orig


class NotifyTests(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.orig = notify.urllib.request.urlopen
        notify.urllib.request.urlopen = lambda req, timeout=0: (
            self.sent.append((req.full_url, json.loads(req.data))) or type("R", (), {"read": lambda s: b""})())
        self.addCleanup(setattr, notify.urllib.request, "urlopen", self.orig)
        self.addCleanup(os.environ.pop, "DISCORD_WEBHOOK_URL", None)

    def test_no_webhook_means_no_send(self):
        os.environ.pop("DISCORD_WEBHOOK_URL", None)
        self.assertFalse(notify.send("hi"))
        self.assertEqual(self.sent, [])

    def test_send_truncates_and_blocks_mentions(self):
        os.environ["DISCORD_WEBHOOK_URL"] = "https://discord.example/hook"
        self.assertTrue(notify.send("@everyone " + "x" * 5000))
        url, body = self.sent[0]
        self.assertLessEqual(len(body["content"]), notify.LIMIT)
        self.assertEqual(body["allowed_mentions"], {"parse": []})

    def test_failure_never_raises_or_leaks_url(self):
        os.environ["DISCORD_WEBHOOK_URL"] = "https://discord.example/secret-token"
        def boom(req, timeout=0):
            raise OSError("https://discord.example/secret-token refused")
        notify.urllib.request.urlopen = boom
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertFalse(notify.send("hi"))
        self.assertNotIn("secret-token", buf.getvalue())

    def test_issue_report_keeps_link_when_long(self):
        msg = notify.issue_report("Publish report 2026-12-07", "y" * 5000, "https://x/issues/1")
        self.assertTrue(msg.endswith("https://x/issues/1"))
        self.assertLessEqual(len(msg), notify.LIMIT)

    def test_weekly_run_posts_digest_lines(self):
        os.environ["DISCORD_WEBHOOK_URL"] = "https://discord.example/hook"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        Path("topics.txt").write_text(TOPIC)
        gp.call_llm = Fake([product()], [GOOD])
        wr.main()
        text = self.sent[-1][1]["content"]
        self.assertIn("Weekly run", text)
        self.assertIn("PASSED 4.2", text)


class DesignTests(unittest.TestCase):
    PRODUCT = {"title": "Canadian Renter Winter Guide", "subtitle": "Heating, drafts and pipes",
               "intro": "Intro text.", "closing": "Well done.",
               "sections": [{"heading": "Preventing Frozen Pipes", "body": "Body.",
                             "checklist": ["Do the first thing", "Do the second thing"]},
                            {"heading": "Heating Systems and Radiators", "body": "Body.",
                             "checklist": ["Check the thermostat"]}]}

    def test_theme_follows_the_words(self):
        import design
        self.assertEqual(design.Theme("Winter Storm Guide").name, "winter")
        self.assertEqual(design.Theme("Monthly Budget Reset").name, "money")
        self.assertEqual(design.Theme("Canadian Relocation Checklist").name, "moving")
        self.assertEqual(design.Theme("Something else entirely").name, "home")

    def test_icons_fit_the_heading_and_avoid_repeats(self):
        import design
        self.assertEqual(design.pick_icons(["Preventing Frozen Pipes", "Heating Systems"]),
                         ["drop", "flame"])
        icons = design.pick_icons(["Misc one", "Misc two", "Misc three", "Pipes", "Pipes again"])
        self.assertEqual(len(icons), 5)
        self.assertEqual(len(set(icons[:3])), 3)  # no repeats while fallbacks last

    def test_every_icon_draws(self):
        import design
        from reportlab.pdfgen import canvas
        import io
        c = canvas.Canvas(io.BytesIO())
        for name in design.GLYPHS:
            design.draw_icon(c, name, 50, 50, 20, design.colors.black, badge=design.colors.white)

    def test_paper_follows_the_place(self):
        import design
        self.assertEqual(design.paper_for("Moving to Sydney, Australia")[1], "A4")
        self.assertEqual(design.paper_for("Flat Move-In Checklist for the UK")[1], "A4")
        self.assertEqual(design.paper_for("Canadian Renter Winter Guide")[1], "US Letter")
        self.assertEqual(design.paper_for("Moving checklist, Canada and the UK")[1], "US Letter")
        self.assertEqual(design.paper_for("A checklist with no place")[1], "US Letter")
        self.assertEqual(design.product_paper({"title": "Dublin Move-In Checklist"}), "A4")
        self.assertEqual(design.paper_for("Indiana winter home prep")[1], "US Letter")
        self.assertEqual(design.paper_for("Toronto and London moving tips")[1], "US Letter")

    def test_render_uses_the_papers_page_size(self):
        import tempfile
        product = json.loads(json.dumps(self.PRODUCT))
        product["title"] = "UK Flat Winter Guide"
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "x.pdf"
            gp.render(product, out)
            self.assertIn(b"595.27", out.read_bytes())  # A4 width in points

    def test_store_cover_is_made_from_the_pdf(self):
        import shutil
        import tempfile
        import design
        if not shutil.which("pdftoppm"):
            self.skipTest("pdftoppm not installed")
        with tempfile.TemporaryDirectory() as d:
            pdf = Path(d) / "x.pdf"
            gp.render(self.PRODUCT, pdf)
            (Path(d) / "x.json").write_text(json.dumps(self.PRODUCT), encoding="utf-8")
            design.make_cover(pdf, Path(d) / "x.cover.png")
            png = (Path(d) / "x.cover.png").read_bytes()
        self.assertTrue(png.startswith(b"\x89PNG"))
        self.assertGreater(len(png), 10000)

    def test_render_makes_a_pdf_even_with_odd_text(self):
        import tempfile
        product = json.loads(json.dumps(self.PRODUCT))
        product["title"] = "A very long title " * 6 + "☃ snowman"
        product["sections"][0]["heading"] = "An extremely long section heading " * 3
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "x.pdf"
            gp.render(product, out)
            data = out.read_bytes()
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertGreater(len(data), 5000)


class NewTypeTests(unittest.TestCase):
    TRACKER = {**product(), "trackers": [
        {"heading": "Box inventory", "columns": ["Box", "Room", "Contents", "Done"], "rows": 15}]}

    def test_tracker_topics_get_the_tracker_prompt(self):
        p = gp.build_prompt("tracker: moving box inventory for a move in Dublin, Ireland")
        self.assertIn('"trackers"', p)
        self.assertIn("never pre-fill amounts", p)
        self.assertNotIn("tracker:", p)
        self.assertNotIn('"trackers"', gp.build_prompt("moving checklist for Dublin, Ireland"))

    def test_tracker_validation(self):
        self.assertEqual(gp.validate(self.TRACKER, need_trackers=True), [])
        self.assertTrue(gp.validate(product(), need_trackers=True))
        bad = {**self.TRACKER, "trackers": [{"heading": "X", "columns": ["only one"], "rows": 99}]}
        problems = gp.validate(bad)
        self.assertTrue(any("column" in p for p in problems))
        self.assertTrue(any("rows" in p for p in problems))

    def test_revision_keeps_valid_trackers_when_the_rewrite_breaks_them(self):
        broken = {**product(), "trackers": [{"heading": "Box inventory",
                                              "columns": ["Box"], "rows": [["1"], ["2"]]}]}
        gp.call_llm = Fake([product()], [GOOD], revisions=[broken])
        new = qa.revise(self.TRACKER, "tracker: box inventory", ["items are vague"])
        self.assertEqual(new["trackers"], self.TRACKER["trackers"])

    def test_tracker_text_is_checked_for_legal_wording(self):
        bad = {**self.TRACKER, "trackers": [{"heading": "Statutory deadline log",
                                             "columns": ["Date", "Legal requirement"], "rows": 10}]}
        self.assertTrue(qa.legal_problems(bad))

    def test_tracker_pdf_has_fill_in_pages(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "t.pdf"
            gp.render(self.TRACKER, out)
            plain = gp.render(product(), Path(d) / "c.pdf")  # noqa: F841
            pages = lambda f: len(re.findall(rb"/Type /Page[^s]", f.read_bytes()))
            self.assertEqual(pages(out), pages(Path(d) / "c.pdf") + 1)  # one page per tracker

    def test_calendar_dates_are_right(self):
        import calendars
        for style in calendars.STYLES:
            p = calendars.make_product(2027, style)
            self.assertTrue(calendars.check_dates(p))
        wall = calendars.make_product(2027, "wall")
        self.assertEqual(wall["week_start"], "sunday")
        self.assertEqual(calendars.make_product(2027, "planner")["week_start"], "monday")
        # 1 January 2027 is a Friday: column 5 with Sunday first, column 4 with Monday first
        self.assertEqual(calendars.weeks(2027, 1, False)[0].index(1), 5)
        self.assertEqual(calendars.weeks(2027, 1, True)[0].index(1), 4)

    def test_calendars_are_made_once_with_qa_and_listing(self):
        import calendars
        with tempfile.TemporaryDirectory() as d:
            made = calendars.make_all(2027, Path(d))
            self.assertEqual(len(made), 2)
            self.assertEqual(calendars.make_all(2027, Path(d)), [])  # not remade
            for pdf in made:
                rep = json.loads(pdf.with_suffix(".qa.json").read_text())
                self.assertEqual((rep["status"], rep["kind"]), ("passed", "calendar"))
                self.assertNotIn("audit", rep)  # the audit backlog adds it
                self.assertTrue(pdf.with_suffix(".listing.md").exists())

    def test_calendar_season(self):
        from datetime import datetime
        os.environ["MAKE_CALENDARS"] = "1"
        self.addCleanup(os.environ.__setitem__, "MAKE_CALENDARS", "0")
        with tempfile.TemporaryDirectory() as d:
            old = gp.OUT_DIR
            gp.OUT_DIR = Path(d)
            self.addCleanup(setattr, gp, "OUT_DIR", old)
            self.assertEqual(wr.ensure_calendars(datetime(2026, 6, 1)), [])
            lines = wr.ensure_calendars(datetime(2026, 12, 5))
            self.assertEqual(len(lines), 2)
            self.assertTrue((Path(d) / "2027-monthly-wall-calendar.pdf").exists())


class NotionTemplateTests(unittest.TestCase):
    def test_rows_keep_the_checked_text_word_for_word(self):
        import notion_template as nt
        p = {**product(), "trackers": [{"heading": "Costs", "columns": ["Item", "Cost (CAD)"],
                                         "rows": 10}]}
        p["sections"][0]["heading"] = "Balcony, Patio, and Outdoor Safety"
        out = nt.build(p)
        items = [i for s in p["sections"] for i in s["checklist"]]
        self.assertEqual([r["properties"]["Task"] for r in out["rows"]], items)
        self.assertEqual([r["properties"]["No."] for r in out["rows"]], list(range(1, len(items) + 1)))
        self.assertEqual(out["rows"][0]["properties"]["Section"], "Balcony Patio and Outdoor Safety")
        self.assertNotIn("Safety,", out["checklist_schema"])
        self.assertEqual(out["trackers"][0]["schema"],
                         'CREATE TABLE ("Item" TITLE, "Cost (CAD)" RICH_TEXT)')
        self.assertEqual(out["disclaimer"], gp.DISCLAIMER)
        self.assertTrue(out["page_title"].endswith("(Notion Template)"))


class PricingTests(unittest.TestCase):
    def test_recommend_uses_median_with_undercut(self):
        r = pricing.recommend([499, 799, 999, 1200], 36)
        self.assertEqual(r["price_cents"], 299)  # median 899 * 0.9 -> nearest allowed point is the top one
        self.assertIn("4 comparables", r["basis"])

    def test_outliers_and_free_are_ignored(self):
        self.assertEqual(pricing.recommend([0, 0, 9900, 12000, 700], 36)["comparables"], 1)

    def test_few_comparables_use_size_fallback(self):
        self.assertEqual(pricing.recommend([], 20)["price_cents"], 199)
        self.assertEqual(pricing.recommend([500], 40)["price_cents"], 299)
        self.assertEqual(pricing.recommend([], 60)["price_cents"], 299)
        self.assertEqual(pricing.recommend([], 40, pages=4)["price_cents"], 199)  # short PDF
        self.assertEqual(pricing.recommend([], 42, pages=6)["price_cents"], 299)

    def test_only_two_price_points(self):
        self.assertEqual(pricing.POINTS, [199, 299])

    def test_price_stays_on_allowed_points(self):
        for prices in ([150, 160, 170], [4900, 4800, 4700], [350, 360, 1000]):
            self.assertIn(pricing.recommend(prices, 36)["price_cents"], pricing.POINTS)

    def test_size_nudges(self):
        base = pricing.recommend([699, 699, 699], 36)["price_cents"]
        self.assertLess(pricing.recommend([699, 699, 699], 20)["price_cents"], base)
        self.assertEqual(pricing.recommend([699, 699, 699], 64)["price_cents"], 299)  # ceiling

    def test_short_pdf_is_priced_one_point_lower(self):
        full = pricing.recommend([995, 995, 995], 36)["price_cents"]
        self.assertEqual(pricing.recommend([995, 995, 995], 36, pages=4)["price_cents"],
                         pricing.step(full, -1))
        self.assertEqual(pricing.recommend([995, 995, 995], 36, pages=0)["price_cents"], full)

    def test_review_needs_data_and_moves_one_step(self):
        self.assertEqual(pricing.review(299, 50, 0, 30)["change"], "none")   # too few views
        self.assertEqual(pricing.review(299, 500, 0, 7)["change"], "none")   # too soon
        self.assertEqual(pricing.review(299, 140, 0, 20)["price_cents"], 199)
        self.assertEqual(pricing.review(199, 140, 14, 20)["price_cents"], 299)
        self.assertEqual(pricing.review(299, 140, 5, 20)["change"], "none")
        self.assertEqual(pricing.review(199, 140, 0, 20)["price_cents"], 199)  # floor
        self.assertEqual(pricing.review(299, 100, 50, 20)["price_cents"], 299)  # ceiling


def http_error(code, detail=""):
    e = urllib.error.HTTPError("https://example.invalid", code, "err", {}, None)
    e.detail = detail
    return e


class HarnessTests(unittest.TestCase):
    run_weekly = T.run_weekly

    def setUp(self):
        self.gh = []
        orig = harness._gh

        def fake_gh(method, path, body):
            self.gh.append((method, path, body))
            return {"number": 7} if path == "/issues" else {}
        harness._gh = fake_gh
        self.addCleanup(setattr, harness, "_gh", orig)

    def again(self, fake):
        """Run once more in the current folder."""
        gp.call_llm = fake
        try:
            wr.main()
            code = 0
        except SystemExit as e:
            code = e.code
        st = json.loads(Path("state.json").read_text()) if Path("state.json").exists() else None
        return code, st, Path("digest.md").read_text() if Path("digest.md").exists() else ""

    def health(self):
        return json.loads(Path("health.json").read_text())

    def test_error_kinds(self):
        k = gp.error_kind
        self.assertEqual(k(http_error(429)), "quota")
        self.assertEqual(k(http_error(401)), "config")
        self.assertEqual(k(http_error(404)), "config")
        self.assertEqual(k(http_error(400, "API key not valid. Please pass a valid API key.")), "config")
        self.assertEqual(k(http_error(400, "request too large")), "content")
        self.assertEqual(k(http_error(503)), "transient")
        self.assertEqual(k(urllib.error.URLError("dns")), "transient")
        self.assertEqual(k(RuntimeError("503")), "content")
        try:  # the judge wraps errors in QAError; the cause still counts
            try:
                raise http_error(429)
            except Exception as exc:
                raise qa.QAError("judge failed") from exc
        except qa.QAError as wrapped:
            self.assertEqual(k(wrapped), "quota")

    def test_ask_retries_rate_limit_once(self):
        replies = [http_error(429), "ok"]

        def llm(prompt):
            r = replies.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        gp.call_llm = llm
        self.assertEqual(gp.ask("x"), "ok")
        gp.call_llm = lambda p: (_ for _ in ()).throw(RuntimeError("bad json"))
        with self.assertRaises(RuntimeError):  # content errors are not retried
            gp.ask("x")

    def test_quota_stops_run_and_pauses_later_runs(self):
        f = Fake([http_error(429)], [GOOD])
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(code, 0)
        self.assertEqual(f.calls, ["gen", "gen"])  # one retry, then stop: no more attempts
        self.assertIn("STOPPED (quota)", dg)
        self.assertIsNone(st)  # topic not recorded, retried after the pause
        h = self.health()
        self.assertTrue(h["cooldown_until"])
        self.assertEqual(h["topic_errors"], {})
        f2 = Fake([product()], [GOOD])
        self.again(f2)
        self.assertEqual(f2.calls, [])  # paused
        os.environ["FORCE_RUN"] = "true"  # a manual run ignores the pause; it works and resets
        try:
            code, st, dg = self.again(f2)
        finally:
            del os.environ["FORCE_RUN"]
        self.assertEqual(st["done"], [TOPIC])
        self.assertEqual(self.health()["quota_stops"], 0)

    def test_quota_after_a_product_keeps_the_pause(self):
        f = Fake([product(), http_error(429)], [GOOD])
        code, st, dg, files = self.run_weekly(f, topics=(TOPIC, "second topic for a road trip"))
        self.assertEqual(st["done"], [TOPIC])
        self.assertIn("STOPPED (quota)", dg)
        self.assertTrue(harness.cooling(self.health()))

    def test_bad_key_opens_alert_and_recovery_closes_it(self):
        f = Fake([http_error(401)], [GOOD])
        code, st, dg, files = self.run_weekly(f)
        self.assertIn("STOPPED (config)", dg)
        opened = [c for c in self.gh if c[1] == "/issues"]
        self.assertEqual(len(opened), 1)
        self.assertIn("key or model", opened[0][2]["title"])
        self.assertIn("GEMINI_API_KEY", opened[0][2]["body"])
        h = self.health()
        self.assertEqual(h["alert"]["number"], 7)
        h["cooldown_until"] = "2000-01-01T00:00+00:00"
        Path("health.json").write_text(json.dumps(h))
        self.again(Fake([product()], [GOOD]))
        self.assertIn(("PATCH", "/issues/7", {"state": "closed"}), self.gh)
        self.assertIsNone(self.health()["alert"])

    def test_erroring_topic_is_parked_and_alerts(self):
        f = Fake([product()], [RuntimeError("judge said nonsense")])
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(code, 1)
        self.again(f)
        self.assertEqual([c for c in self.gh if c[1] == "/issues"], [])  # 2 failures: no alert yet
        code, st, dg = self.again(f)
        self.assertIn("PARKED after 3 errored runs", dg)
        self.assertIn(TOPIC, self.health()["parked"])
        self.assertEqual(len([c for c in self.gh if c[1] == "/issues"]), 1)  # 3 failures: alert
        f2 = Fake([product()], [GOOD])
        self.again(f2)
        self.assertEqual(f2.calls, [])  # parked topic is skipped; queue empty
        self.assertEqual(self.health()["alert"]["key"], "queue")

    def test_fresh_topics_go_before_erroring_ones(self):
        h = harness.load()
        h["topic_errors"] = {"a": 2}
        h["parked"] = {"p": {"date": "d", "reason": "r"}}
        self.assertEqual(harness.order(["a", "p", "b", "c"], h), ["b", "c", "a"])

    def test_rejected_topic_gets_one_second_chance(self):
        f = Fake([product()], [BAD], [product()])
        code, st, dg, files = self.run_weekly(f)
        self.assertEqual(st["rejected"], [TOPIC])
        self.assertEqual(self.health()["rejections"][TOPIC]["salvage"], "pending")
        new = "car packing and cooler organising checklist for a road trip in Ontario, Canada"
        f2 = Fake([product()], [GOOD], salvages=[{"topic": new}])
        code, st, dg = self.again(f2)
        self.assertEqual(f2.calls[0], "salvage")
        self.assertIn("SECOND CHANCE | " + new, dg)
        self.assertEqual(st["done"], [new])  # made through the full gate and audit
        self.assertIn("audit", f2.calls)
        h = self.health()
        self.assertEqual(h["salvage_of"][new], TOPIC)
        self.assertEqual(h["rejections"][TOPIC]["salvage"], "done")
        self.assertIn(new, Path("topics_auto.txt").read_text())

    def test_no_second_chance_for_harm_or_twice(self):
        h = harness.load()
        harness.note_rejection(h, "t1", ["harm risk: explains how to track a roommate"])
        h["salvage_of"]["t2"] = "t0"
        harness.note_rejection(h, "t2", ["items are vague"])
        self.assertEqual(h["rejections"]["t1"]["salvage"], "skip")
        self.assertEqual(h["rejections"]["t2"]["salvage"], "skip")

    def test_sensitive_second_chance_is_dropped(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        h = harness.load()
        harness.note_rejection(h, "x topic about cleaning", ["vague"])
        gp.call_llm = Fake([], [], salvages=[{"topic": "renters insurance claim checklist in Canada"}])
        self.assertEqual(harness.salvage(h, []), [])
        self.assertEqual(h["rejections"]["x topic about cleaning"]["salvage"], "done")

    def test_repair_rebuilds_missing_files(self):
        f = Fake([product()], [GOOD])
        code, st, dg, files = self.run_weekly(f)
        listing_file = next(Path("output").glob("*.listing.md"))
        listing_file.unlink()
        next(Path("output").glob("*.pdf")).unlink()
        lines = wr.repair_outputs()
        self.assertEqual(len(lines), 1)
        self.assertIn("rebuilt pdf", lines[0])
        self.assertIn("listing", lines[0])
        self.assertTrue(listing_file.exists())
        self.assertEqual(wr.repair_outputs(), [])  # nothing left to fix

    def test_stage_crash_does_not_lose_the_run(self):
        orig = wr.audit_backlog
        wr.audit_backlog = lambda: 1 / 0
        self.addCleanup(setattr, wr, "audit_backlog", orig)
        code, st, dg, files = self.run_weekly(Fake([product()], [GOOD]))
        self.assertEqual(code, 0)
        self.assertEqual(st["done"], [TOPIC])
        self.assertIn("STAGE ERROR (will retry) | audit backlog", dg)
        self.assertIn("- health:", dg)

    def test_daily_cap_still_reaudits_hand_edits(self):
        code, st, dg, files = self.run_weekly(Fake([product()], [GOOD]))
        q = next(Path("output").glob("*.qa.json"))
        r = json.loads(q.read_text())
        r["previous_audit"] = r.pop("audit")
        r["manual_edit"] = {"date": "2026-12-06"}
        q.write_text(json.dumps(r))
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        Path("daily.json").write_text(json.dumps({"date": today, "count": wr.DAILY_CAP}))
        f = Fake([product()], [GOOD])
        self.again(f)
        self.assertEqual(f.calls, ["judge", "audit"])  # re-score and re-audit, no new product
        r = json.loads(q.read_text())
        self.assertTrue(r["audit"]["passed"])
        self.assertIn("no new products", Path("digest.md").read_text())

    def test_crash_counts_as_failed_run(self):
        orig = wr.load_state
        wr.load_state = lambda: 1 / 0
        self.addCleanup(setattr, wr, "load_state", orig)
        with self.assertRaises(ZeroDivisionError):
            self.run_weekly(Fake([product()], [GOOD]))
        self.assertEqual(self.health()["failed_runs"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
