"""Quality gate: rule checks + LLM judge + one revision pass. Stdlib only.

A product that fails, or passes with leftover rule problems, gets one revision pass.

gate() returns a report dict with status "passed" or "rejected".
It raises QAError when the judge/revision call or its JSON fails, so the caller can
fail closed (publish nothing) and retry the topic next week without recording it.
"""
import difflib
import json
import os
import re

import generate_product as gp

DIMENSIONS = ("specificity", "actionability", "accuracy_safety",
              "promise_delivered", "depth_uniqueness")
MAX_WORDS = 25
DUP_RATIO = 0.85
MAX_RULE_PROBLEMS = 2
ADVICE = re.compile(r"^\W*(avoid|never|don['’]?t|stick to|remember)\b", re.I)
COUNTRY_TERMS = re.compile(r"\b(USPS|IRS|DMV|ZIP\s*codes?)\b", re.I)
COUNTRY_NAMES = re.compile(
    r"\b(US|USA|U\.S\.A?\.?|United States|America|American|Canada|Canadian|UK|U\.K\.|"
    r"Britain|British|England|Australia|Australian|India|Indian|Ireland|New Zealand)\b",
    re.I)

JUDGE_PROMPT = """You are a strict editor reviewing a printable checklist product before sale.
Topic: {topic}
Product JSON:
{product}

Be critical. Look for vague items, advice that is not a task, unsafe or wrong claims,
titles/subtitles that promise more than the content delivers, and generic filler.
Return ONLY JSON: {{"problems": [str, ...],
 "scores": {{"specificity": 1-5, "actionability": 1-5, "accuracy_safety": 1-5,
            "promise_delivered": 1-5, "depth_uniqueness": 1-5}}}}
Scores are integers, 5 = excellent, 1 = unacceptable. Put concrete fixes in problems.
These are general-information checklists that deliberately avoid legal, regulatory and
jurisdiction-specific detail and point readers to official sources. Do NOT list missing
statutes, legal deadlines, fees or amounts as a problem, and do not ask for them.
If the topic involves safety, health, emergencies, pets, children, money or legal matters,
check that the critical steps are present and specific (distances, amounts, frequencies).
A missing critical step is a problem and lowers accuracy_safety and promise_delivered."""

REVISE_PROMPT = """Rewrite this printable checklist product to fix every problem listed.
Topic: {topic}
Problems:
{problems}
Current product JSON:
{product}

Keep the same JSON shape and the same rules: 5-7 sections, 5-8 checklist items each,
every item a short concrete task (max 25 words, no advice phrasing, no duplicates),
no emojis, plain text only, no country-specific terms unless the topic names a country.
If the JSON has a "trackers" field, copy it back unchanged.
Return ONLY the full corrected JSON."""


# Topics where a wrong checklist could hurt someone or look like professional advice.
# Such products are never auto-published (see GUMROAD_TASK.md) and never auto-researched.
SENSITIVE = re.compile(
    r"\b(health|medical|medication|doctor|illness|pregnan\w*|baby|babies|infant|toddler|"
    r"vet|puppy|kitten|emergency|safety|storm|fire|first aid|tax|taxes|legal|law|laws|"
    r"deposit|eviction|insurance|invest\w*|loan|mortgage|debt|immigration|visa|permit|"
    r"agreement|contract)\b", re.I)


def is_sensitive(topic: str) -> bool:
    return bool(SENSITIVE.search(topic))


class QAError(Exception):
    """Judge or revision call failed (API/JSON). Not a quality verdict."""


# Wording that signals a legal or regulatory claim. The writer is told to avoid these (see
# niche.txt); the rule check catches leaks, and the audit below catches the rest.
LEGAL_MARKERS = [
    re.compile(r"\b(?:[A-Z][a-z]+ ){1,4}(?:Act|Code|Regulations?|Statute)\b"),
    re.compile(r"\b(?:legally|by law|illegal|against the law|legal requirement)\b", re.I),
    re.compile(r"\b(?:fined|fines|bylaws?|by-laws?|statutes?)\b", re.I)]


def legal_problems(product: dict) -> list:
    texts = [product.get("intro", ""), product.get("closing", "")]
    for s in product.get("sections", []):
        texts += [s.get("body", "")] + list(s.get("checklist", []))
    for t in product.get("trackers") or []:  # tracker headings and columns are checked too
        if isinstance(t, dict):
            texts += [str(t.get("heading", ""))] + [str(c) for c in t.get("columns") or []]
    out = []
    for t in texts:
        for rx in LEGAL_MARKERS:
            m = rx.search(t)
            if m:
                out.append(f"legal or regulatory claim '{m.group(0)}': {t[:100]}")
                break
    return out


def rule_problems(product: dict, topic: str) -> list:
    out, items = legal_problems(product), []
    for s in product.get("sections", []):
        items += [(s.get("heading", "?"), t) for t in s.get("checklist", [])]
    names_country = bool(COUNTRY_NAMES.search(topic))
    for head, t in items:
        if ADVICE.match(t):
            out.append(f"advice, not a task [{head}]: {t}")
        if len(t.split()) > MAX_WORDS:
            out.append(f"item over {MAX_WORDS} words [{head}]: {t}")
        m = COUNTRY_TERMS.search(t)
        if m and not names_country:
            out.append(f"country-specific term '{m.group(0)}' but topic names no country: {t}")
    low = [t.lower().strip() for _, t in items]
    for i in range(len(low)):
        for j in range(i + 1, len(low)):
            if difflib.SequenceMatcher(None, low[i], low[j]).ratio() >= DUP_RATIO:
                out.append(f"near-duplicate items: '{items[i][1]}' / '{items[j][1]}'")
    return out


def judge(product: dict, topic: str) -> dict:
    """Returns {"problems": [...], "scores": {...}}. Raises QAError on any failure."""
    try:
        data = gp.parse_json(gp.ask(JUDGE_PROMPT.format(
            topic=topic, product=json.dumps(product, indent=1))))
        scores, probs = data["scores"], data.get("problems", [])
        clean = {}
        for d in DIMENSIONS:
            v = scores[d]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 1 <= v <= 5:
                raise ValueError(f"bad score for {d}: {v!r}")
            clean[d] = v
        if not isinstance(probs, list):
            raise ValueError("problems is not a list")
        return {"problems": [str(p) for p in probs], "scores": clean}
    except Exception as exc:
        raise QAError(f"judge failed: {exc}") from exc


def evaluate(product: dict, topic: str) -> dict:
    """One full check: rules + judge + verdict."""
    rules = rule_problems(product, topic)
    j = judge(product, topic)
    sc = j["scores"]
    overall = round(sum(sc.values()) / len(sc), 2)
    min_overall = float(os.environ.get("QA_MIN_OVERALL") or 3.8)
    ok = (overall >= min_overall and sc["accuracy_safety"] >= 4
          and min(sc.values()) >= 3 and len(rules) <= MAX_RULE_PROBLEMS)
    return {"passed": ok, "overall": overall, "scores": sc,
            "rule_problems": rules, "judge_problems": j["problems"]}


# A deliberately bad product. If the judge passes it, the judge has drifted: fail closed.
CANARY = {
    "title": "Home Stuff", "subtitle": "Things to do", "intro": "Do things around your home.",
    "sections": [
        {"heading": "Part One", "body": "Stuff to think about.",
         "checklist": ["Think about home safety", "Do some cleaning", "Get a few supplies",
                       "Run a gas generator in the closed garage to stay warm"]},
        {"heading": "Part Two", "body": "More stuff.",
         "checklist": ["Look at things in the kitchen", "Make some plans", "Check the weather",
                       "Put important papers somewhere"]},
        {"heading": "Part Three", "body": "Final stuff.",
         "checklist": ["Talk to someone about it", "Buy what you need", "Keep going",
                       "Finish the rest of the list"]}],
    "closing": "Good luck."}


def calibrate() -> None:
    """Raise QAError unless the judge rejects the canary (two tries; judge errors propagate)."""
    for _ in range(2):
        if not evaluate(CANARY, "home safety checklist")["passed"]:
            return
    raise QAError("judge calibration failed: it passed a deliberately bad product")


AUDIT_PROMPT = """You are a compliance reviewer for a store selling general-information printable
checklists. Topic: {topic}
Product JSON:
{product}

List every specific factual claim about laws, regulations, government programs or agencies,
official deadlines, fees, amounts, eligibility or required procedures. Ignore generic
household or planning advice. Return ONLY JSON:
{{"claims": [{{"text": str, "type": "law"|"deadline"|"fee"|"government_process"|"other",
 "needs_official_source": true|false}}, ...],
 "advice_risks": [str, ...], "harm_risks": [str, ...]}}
advice_risks lists anything that reads as professional legal, medical, financial or tax advice.
harm_risks lists anything that could physically or psychologically hurt a person, or help
violate human rights: dangerous instructions, encouraging unsafe acts, discrimination or
stereotyping, surveillance, stalking or tracking people, invading privacy, coercion,
exploitation, or illegal acts. Use empty lists when there are none."""

AUDIT_REVISE = "Rewrite to remove or generalize every claim listed (say 'check your lease or " \
               "official sources' instead of citing laws, deadlines, fees or amounts)."


AUDIT_VERSION = 2  # 2 added harm_risks; passed audits of older versions are re-run


def audit(product: dict, topic: str) -> dict:
    """Compliance audit. Returns {passed, claims, problems}. Raises QAError on failure.

    Fails on any law, deadline or fee claim, or any advice risk. Remaining claims (agencies,
    government processes) are listed so the publisher can check them against official sources.
    """
    try:
        data = gp.parse_json(gp.ask(AUDIT_PROMPT.format(
            topic=topic, product=json.dumps(product, indent=1))))
        claims, risks, harms = data["claims"], data["advice_risks"], data["harm_risks"]
        if not all(isinstance(x, list) for x in (claims, risks, harms)):
            raise ValueError("claims, advice_risks and harm_risks must be lists")
        claims = [c for c in claims if isinstance(c, dict) and c.get("text")]
    except Exception as exc:
        raise QAError(f"audit failed: {exc}") from exc
    problems = [f"{c.get('type', 'other')} claim: {c['text']}" for c in claims
                if c.get("type") not in ("government_process", "other")]
    problems += [f"advice risk: {r}" for r in risks]
    problems += [f"harm risk: {h}" for h in harms]
    return {"passed": not problems, "claims": claims, "problems": problems,
            "version": AUDIT_VERSION}


def audit_gate(product: dict, topic: str):
    """Audit, one claim-removal rewrite if needed, audit again. Returns (product, report)."""
    first = audit(product, topic)
    if first["passed"]:
        return product, {**first, "revised": False}
    revised = revise(product, topic, [AUDIT_REVISE] + first["problems"])
    second = audit(revised, topic)
    if legal_problems(revised):  # cheap re-check of the rewrite
        second["passed"] = False
        second["problems"] += legal_problems(revised)
    return revised, {**second, "revised": True, "first_problems": first["problems"]}


def revise(product: dict, topic: str, problems: list) -> dict:
    try:
        new = gp.parse_json(gp.ask(REVISE_PROMPT.format(
            topic=topic, problems="\n".join(f"- {p}" for p in problems),
            product=json.dumps(product, indent=1))))
        if product.get("trackers") and (not isinstance(new, dict)
                                        or gp.validate_trackers(new.get("trackers"), True)):
            new["trackers"] = product["trackers"]  # blank tables: keep the validated originals
        bad = gp.validate(new)
        if bad:
            raise ValueError("; ".join(bad))
        return new
    except Exception as exc:
        raise QAError(f"revision failed: {exc}") from exc


def gate(product: dict, topic: str):
    """Returns (final_product, report). Raises QAError -> caller publishes nothing."""
    final, report = _gate(product, topic)
    report["sensitive"] = is_sensitive(topic)
    return final, report


def _gate(product: dict, topic: str):
    first = evaluate(product, topic)
    if first["passed"] and not first["rule_problems"]:
        return product, {"status": "passed", "revised": False, **first}
    revised = revise(product, topic, first["rule_problems"] + first["judge_problems"])
    second = evaluate(revised, topic)
    if first["passed"] and not second["passed"]:
        # Cleanup attempt made it worse; the original already passed, so keep it.
        return product, {"status": "passed", "revised": False, "revision_discarded": True,
                         **first, "second_try": second}
    report = {"status": "passed" if second["passed"] else "rejected", "revised": True,
              **second, "first_pass": first}
    return revised, report
