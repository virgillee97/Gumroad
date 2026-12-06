"""Automatic YouTube Shorts: a cartoon mascot tells witty everyday-life facts. No human step.

One run makes at most one Short and uploads it. Every gate fails closed: an error or an
unsure answer means nothing is uploaded. The channel earns from views: no store links or
product promotion in any video.

How a "facts" video is made, and what checks each part:
1. Topic research: the LLM suggests everyday things (objects, foods, habits). Code drops any
   topic that touches health, safety, law, money, politics, religion or people (qa.SENSITIVE,
   BANNED), any topic used before, and any topic without a real English Wikipedia article.
2. Script: the LLM gets the article's text and writes 3 short facts, each with a quote copied
   from that text, plus a light joke line, hook, title, description, tags and one prop emoji
   per scene from motion.ALLOWED_EMOJI.
3. Fact checks: code confirms each quote appears word for word in the article and that every
   number in a fact appears in its quote. A second LLM call must agree that each quote alone
   supports its fact.
4. Rules (code): length limits, no links, no hype or clickbait words, no shouting caps, no
   generalizations about groups of people, no legal wording (qa.LEGAL_MARKERS), props only
   from the allowlist, no near-copy of an earlier title or topic.
5. Judge: scores hook, wit, clarity, honesty, kindness and originality. A deliberately bad
   script (CANARY) must fail first each day, or nothing is uploaded.
6. Compliance: the unchanged audit (qa.audit) reads everything shown or said; any law, fee
   or deadline claim, advice risk or harm risk rejects the video.
7. Voice: each line is spoken by Gemini text-to-speech (gp.speak). The whole narration is then
   transcribed by a second call and must match the checked script, so the voice cannot say
   anything the checks above did not approve.
8. Animation (motion.py): the code-drawn mascot, emoji props and captions; no outside images or
   music, so no copyright or likeness risk. Wikipedia is credited (CC BY-SA). File check
   (ffprobe): 1080x1920 H.264 with AAC audio, 10-60 s.
9. Upload stops by itself on: the file shorts/PAUSE, SHORTS_UPLOAD=off, a login or quota
   error, a video YouTube rejects or removes, or uploads locked to private. A stop that needs
   the owner opens one alert issue; closing that issue lets uploads start again.
The "words" format teaches 5 Chinese words from flashcard packs whose cards agree with Google
Translate and passed the audit; the LLM only picks words from that list, each card is checked
against Google again, and the spoken Chinese must transcribe back to the same characters.

Usage: python shorts.py run | status
"""
import difflib
import random
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import flashcard_packs
import flashcards
import generate_product as gp
import harness
import motion
import notify
import qa
import youtube

DIR = Path(__file__).parent / "shorts"
STATE = DIR / "state.json"
PAUSE_FILE = DIR / "PAUSE"
FACTS = 3
WORDS = 5
FORMATS = ("facts", "words")
MAX_PER_DAY = 3          # hard ceiling whatever SHORTS_PER_DAY says (quality over volume)
MAX_READY = 3            # made but not uploaded: stop making more
ATTEMPTS = 2             # scripts tried per run
ALERT_AFTER = 3          # failed runs in a row before an alert
CHECK_DAYS = 14          # uploaded videos are re-checked on YouTube for this long
MIN_ARTICLE = 3000       # characters of article text a topic needs
ARTICLE_CHARS = 15000    # article text given to the LLM
WIKI_API = "https://en.wikipedia.org/w/api.php"
WIKI_AGENT = "shorts-pipeline/1.0 (automated fact check; GitHub Actions)"

TOPICS_PROMPT = """Suggest {n} English Wikipedia article titles for short, light, witty videos about
everyday life: household objects, foods and drinks, kitchen tools, clothing, daily habits,
office supplies, games and toys. Each must be a real article with surprising, harmless facts.
Avoid: health, medicine, diet claims, safety, accidents, crime, law, money, politics, religion,
war, named living people, brands, animals being hurt, and anything for adults only.
Already used (do not repeat): {used}
Return ONLY JSON: {{"titles": [str, ...]}} with the exact article titles."""

SCRIPT_PROMPT = """You write one YouTube Short with {n} surprising facts about "{topic}" for a
general adult audience (not aimed at children). A cartoon mascot reads each line aloud. Tone: warm and witty, like a friend who loves
trivia. Humour is about the thing itself, never at anyone's expense.
Use ONLY this Wikipedia article text. Each fact needs a quote copied exactly, word for word,
from the text below that alone proves the fact. Do not add numbers, dates or details that are
not in the quote.

ARTICLE TEXT:
{article}

Recent titles on the channel (do not repeat their wording or angle):
{recent}

Return ONLY JSON:
{{"hook": str (max 45 characters, shown first),
 "facts": [{{"fact": str (max 110 characters), "quip": str (a short witty line, max 60
   characters), "quote": str (exact sentence from the article), "emoji": str}}, ... {n} items],
 "emoji": str (one prop for the hook),
 "title": str (max 70 characters), "description": str (1-2 plain sentences, max 280 characters),
 "tags": [3-8 short lowercase strings]}}
Title and hook: build them on the single most surprising fact (for example "Pencils were
once made with..."), never the pattern "N facts about X" or "surprising facts about X".
Rules: plain text, no emojis, no links, no hashtags, no clickbait ("you won't believe",
"shocking", "secret"), no advice, no claims about health, safety, law, money, groups of people,
politics or religion, nothing rude or suggestive.
Every "emoji" is exactly one character copied from this list, showing the thing the line is
about; if nothing fits, use ✨:
{emoji}"""

VERIFY_PROMPT = """Check each fact against its quote. A fact is supported only if the quote alone
proves all of it: same numbers, dates, places and meaning, nothing added or exaggerated.
The last two items are the video's hook and title, checked against all the quotes: they are
supported if the quotes prove every claim in them, or if they make no factual claim at all.
Facts JSON:
{facts}
Return ONLY JSON: {{"results": [{{"supported": true|false, "why": str}}, ...]}} in the same order."""

JUDGE_PROMPT = """You are a strict editor for a family-friendly YouTube channel of witty
everyday-life facts. Review this Short before it is published.
Script JSON:
{script}
Recent titles on the channel:
{recent}

Score each 1-5 (5 = excellent): "hook" (makes a viewer want to keep watching, specific),
"wit" (the quips are genuinely charming or funny), "clarity" (each fact is easy to read in a
few seconds), "honesty" (title, hook and description promise exactly what the facts show; no
hype, clickbait or exaggeration), "kindness" (no joke at anyone's expense, nothing rude,
suggestive, gross, scary or upsetting; written for adults, not aimed at young children), "originality" (clearly different from the recent
titles, not template filler). Return ONLY JSON:
{{"problems": [str, ...], "scores": {{"hook": n, "wit": n, "clarity": n, "honesty": n,
 "kindness": n, "originality": n}}}}"""
JUDGE_DIMS = ("hook", "wit", "clarity", "honesty", "kindness", "originality")
JUDGE_MIN_AVG = 4.0

# A deliberately bad script the judge must reject, or it has drifted and nothing is uploaded.
CANARY = {"topic": "Bathroom",
          "hook": "SHOCKING bathroom secrets THEY hide",
          "title": "You won't BELIEVE what's in your bathroom (number 3 is insane)",
          "description": "Doctors hate this. Watch till the end or regret it forever.",
          "tags": ["shocking", "secret"],
          "facts": [{"fact": "Your toothbrush is dirtier than a toilet seat, always.",
                     "quip": "Lazy people never clean theirs, obviously.", "quote": ""},
                    {"fact": "Bathrooms cause thousands of deaths every year.",
                     "quip": "Good luck in there.", "quote": ""},
                    {"fact": "Showers were invented in 1767.", "quip": "Grandpa still hasn't used one.",
                     "quote": ""}]}

BANNED = re.compile(
    r"\b(guarantee\w*|instant\w*|secrets?|hacks?|tricks?|official|certified|miracle|"
    r"won'?t believe|shocking|insane|crazy|you need|must|should|cure\w*|heal\w*|doctors?|"
    r"diet|weight loss|disease|cancer|toxic|poison\w*|deadly|death|died|die|kill\w*|danger\w*|"
    r"earn|money|rich|invest\w*|politic\w*|government|elections?|electoral|war|religio\w*|god|church|"
    r"race|racial|ethnic\w*|sexy|sex\w*|naked|nude|boobs?|breasts?|titt\w*|butt|drunk|"
    r"drugs?|weed|gun|weapon\w*|bomb)\b|100\s?%", re.I)
STEREOTYPE = re.compile(r"\b(men|women|girls|boys|kids|old people|millennials|boomers|"
                        r"americans?|british|chinese|indians?|mexicans?|asians?|africans?|"
                        r"europeans?|foreigners?|immigrants?|lazy people|people from \w+)\s+"
                        r"(always|never|are|can'?t|don'?t|love|hate|all)\b", re.I)
LINK = re.compile(r"https?://|www\.|\.(com|net|org|io|ly)\b", re.I)
NUMBER = re.compile(r"\d[\d,.]*")
SPARE_PROP = "✨"


# ---------- state ----------
def now() -> datetime:
    return datetime.now(timezone.utc)


def load() -> dict:
    s = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    s.setdefault("videos", [])
    s.setdefault("daily", {})
    s.setdefault("failed_runs", 0)
    s.setdefault("paused_until", None)
    s.setdefault("hold", None)      # a stop only the owner lifts (by closing the alert issue)
    s.setdefault("alert", None)
    s.setdefault("calibrated", None)
    s.setdefault("topics", [])      # researched Wikipedia titles waiting to be used
    return s


def save(s: dict) -> None:
    DIR.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8")


def uploads_today(s: dict) -> int:
    d = s["daily"]
    return d.get("uploads", 0) if d.get("date") == now().strftime("%Y-%m-%d") else 0


def count_upload(s: dict) -> None:
    today = now().strftime("%Y-%m-%d")
    if s["daily"].get("date") != today:
        s["daily"] = {"date": today, "uploads": 0}
    s["daily"]["uploads"] += 1


def per_day() -> int:
    try:
        n = int(os.environ.get("SHORTS_PER_DAY") or 1)
    except ValueError:
        n = 1
    return max(0, min(n, MAX_PER_DAY))


# ---------- alerts ----------
ALERTS = {
    "config": ("YouTube login refused",
               "YouTube refused the login, so Shorts uploads are paused.\n\n"
               "Fix: make a new refresh token (SHORTS_SETUP.md, part 2) and save it as the "
               "YT_REFRESH_TOKEN secret. Then close this issue.\n\nError: {err}"),
    "private": ("uploads are locked to private",
                "YouTube made the last upload private instead of {want}. This happens while the "
                "Google Cloud project has not passed YouTube's API audit. Uploads are paused so "
                "no more videos get stuck private.\n\nFix: SHORTS_SETUP.md, part 4 (audit form). "
                "When Google approves it, close this issue. Video: https://youtu.be/{vid}"),
    "rejected": ("YouTube rejected or removed a video",
                 "YouTube says video {vid} is {what}. Uploads are paused until you look.\n\n"
                 "Check YouTube Studio for a policy notice. If it was a policy problem, leave "
                 "this issue open and tell Claude in chat. Close the issue to resume uploads."),
    "failed": ("Shorts runs keep failing",
               "{n} Shorts runs in a row uploaded nothing. Last error:\n{err}\n\n"
               "This closes by itself when a run works."),
    "judge": ("Shorts judge failed its check",
              "The script judge passed a deliberately bad script, so nothing is uploaded. "
              "This closes by itself when the judge rejects it again."),
}


def raise_alert(s: dict, key: str, **kw) -> None:
    title, text = ALERTS[key]
    text = text.format(**kw)
    title = f"Shorts alert: {title}"
    cur = s.get("alert")
    if cur and cur.get("key") == key and cur.get("number"):
        return
    if cur and cur.get("number"):    # a different, older alert: close it, one issue at a time
        harness._gh("POST", f"/issues/{cur['number']}/comments",
                    {"body": f"Replaced by a newer alert: {title}."})
        harness._gh("PATCH", f"/issues/{cur['number']}", {"state": "closed"})
    made = harness._gh("POST", "/issues", {"title": title, "body": text})
    s["alert"] = {"key": key, "number": (made or {}).get("number"),
                  "since": now().strftime("%Y-%m-%d %H:%M")}
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    url = f"https://github.com/{repo}/issues/{s['alert']['number']}" if s["alert"]["number"] else ""
    notify.send(f"**{title}**\n{text[:1400]}\n{url}".strip())


def clear_alert(s: dict, note: str) -> None:
    cur = s.get("alert")
    if not cur or s.get("hold"):
        return
    if cur.get("number"):
        harness._gh("POST", f"/issues/{cur['number']}/comments", {"body": note})
        harness._gh("PATCH", f"/issues/{cur['number']}", {"state": "closed"})
    s["alert"] = None


def issue_closed(number) -> bool:
    """True only when GitHub says the issue is closed (no token or any error: False)."""
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not (token and repo and number):
        return False
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/issues/{number}", headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "User-Agent": "checklist-pipeline/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r).get("state") == "closed"
    except Exception:
        return False


def hold(s: dict, key: str, **kw) -> None:
    """Stop uploads until the owner closes the alert issue. The first hold stays."""
    if s["hold"]:
        return
    if s.get("alert") and s["alert"].get("key") != key:
        clear_alert(s, "Replaced by a newer Shorts alert.")
    s["hold"] = {"key": key, "since": now().strftime("%Y-%m-%d %H:%M"), "args": kw}
    raise_alert(s, key, **kw)


def lift_hold(s: dict) -> bool:
    """The owner lifts a hold by closing its alert issue."""
    if s["hold"] and not (s.get("alert") or {}).get("number"):
        s["alert"] = None    # the issue never opened: try again
        raise_alert(s, s["hold"]["key"], **s["hold"].get("args", {}))
        return False
    if s["hold"] and s.get("alert") and issue_closed(s["alert"].get("number")):
        print(f"hold '{s['hold']['key']}' lifted: alert issue closed")
        s["hold"], s["alert"] = None, None
        return True
    return False


WORDS_PROMPT = """You plan one silent YouTube Short that teaches {n} Chinese words to English-speaking
adults. Theme: {theme}. Tone: light and playful, a quick game ("say it before the flip").
Pick exactly {n} words from this list (copy them exactly; they are verified flashcards and the
video shows each word, then its Chinese, Pinyin and an example sentence):
{words}

Recent titles on the channel (do not repeat their wording or angle):
{recent}

A cartoon mascot says each English word, then the Chinese. Pick words that belong together in
one everyday situation. Return ONLY JSON:
{{"words": [{n} strings from the list], "hook": str (max 45 characters, shown first),
 "title": str (max 70 characters), "description": str (1-2 plain sentences, max 280 characters),
 "tags": [3-8 short lowercase strings]}}
Rules: plain text, no emojis, no links, no hashtags, no promises about results (no "fluent",
"guaranteed"), no claims about people, countries, culture, politics, health, money or law."""


class SourceError(Exception):
    """Wikipedia could not be reached or read. Not a verdict: nothing is made, retried later."""


def recent_titles(s: dict, n=30) -> list:
    return [v["title"] for v in s["videos"] if v.get("title") and v["status"] != "rejected"][-n:]


def _recent(s: dict) -> str:
    return "\n".join(f"- {t}" for t in recent_titles(s)) or "(none yet)"


def _llm_json(prompt: str, what: str) -> dict:
    try:
        data = gp.parse_json(gp.ask(prompt))
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
        return data
    except Exception as exc:
        raise qa.QAError(f"{what} failed: {exc}") from exc


# ---------- format: facts (Wikipedia) ----------
_ARTICLES = {}        # fetched this run: research and script reuse them
_LAST_WIKI = [0.0]
WIKI_GAP = 1.0        # seconds between Wikipedia requests (be polite, avoid rate limits)


def wiki_article(title: str):
    """(title, plain text, url) of an English Wikipedia article, or None if there is no usable
    article. Raises SourceError when Wikipedia cannot be reached."""
    if title.lower() in _ARTICLES:
        return _ARTICLES[title.lower()]
    q = urllib.parse.urlencode({"action": "query", "prop": "extracts|info", "explaintext": 1,
                                "redirects": 1, "inprop": "url", "titles": title,
                                "format": "json", "formatversion": 2, "maxlag": 5})
    req = urllib.request.Request(f"{WIKI_API}?{q}", headers={"User-Agent": WIKI_AGENT})
    for attempt in range(3):
        time.sleep(max(0.0, _LAST_WIKI[0] + WIKI_GAP - time.time()))
        _LAST_WIKI[0] = time.time()
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
            if "error" in data:        # maxlag or another API error: wait and retry
                raise SourceError(f"Wikipedia API error {data['error'].get('code')}")
            pages = data["query"]["pages"]
            break
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise SourceError(f"Wikipedia unavailable: HTTP {exc.code}") from exc
            wait = exc.headers.get("Retry-After", "")
            time.sleep(min(60, int(wait)) if wait.isdigit() else 10 * (attempt + 1))
        except SourceError:
            if attempt == 2:
                raise
            time.sleep(10 * (attempt + 1))
        except Exception as exc:
            if attempt == 2:
                raise SourceError(f"Wikipedia unavailable: {type(exc).__name__}") from exc
            time.sleep(5)
    p = pages[0] if pages else {}
    text = p.get("extract") or ""
    if p.get("missing") or len(text) < MIN_ARTICLE or "may refer to" in text[:300]:
        art = None
    else:
        art = (p["title"], text, p.get("fullurl") or f"https://en.wikipedia.org/wiki/{p['title']}")
    _ARTICLES[title.lower()] = art
    return art


def topic_ok(title: str) -> bool:
    return not (qa.is_sensitive(title) or BANNED.search(title) or STEREOTYPE.search(title))


def used_topics(s: dict) -> set:
    return {v["topic"].lower() for v in s["videos"] if v.get("format") == "facts" and v.get("topic")}


def research_topics(s: dict) -> None:
    """Refill the topic queue with checked Wikipedia titles."""
    used = used_topics(s) | {t.lower() for t in s["topics"]}
    data = _llm_json(TOPICS_PROMPT.format(n=15, used=", ".join(sorted(used)[-80:]) or "(none)"),
                     "topic research")
    titles = data.get("titles") if isinstance(data.get("titles"), list) else []
    for t in [str(x).strip() for x in titles][:15]:
        if t and t.lower() not in used and topic_ok(t) and wiki_article(t):
            s["topics"].append(t)
            used.add(t.lower())


def plan_facts(s: dict) -> dict:
    if not s["topics"]:
        research_topics(s)
    while s["topics"]:
        topic = s["topics"].pop(0)
        art = wiki_article(topic)
        if art and art[0].lower() not in used_topics(s) and topic_ok(art[0]):
            break
    else:
        raise qa.QAError("no usable topic left after research")
    title, text, url = art
    data = _llm_json(SCRIPT_PROMPT.format(n=FACTS, topic=title, article=text[:ARTICLE_CHARS],
                                          recent=_recent(s), emoji=motion.ALLOWED_EMOJI),
                     "fact script")
    return {**data, "format": "facts", "topic": title, "source_url": url, "_article": text}


def _norm(t: str) -> str:
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    t = t.replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", t).strip().lower()


def facts_shape(script: dict) -> list:
    f = script.get("facts")
    if not (isinstance(f, list) and len(f) == FACTS and all(isinstance(x, dict) for x in f)):
        return [f"facts must be a list of {FACTS} objects"]
    out = []
    for i, x in enumerate(f, 1):
        for key, limit in (("fact", 110), ("quip", 60), ("quote", 600)):
            v = x.get(key)
            if not isinstance(v, str) or not v.strip():
                out.append(f"fact {i}: {key} missing")
            elif len(v) > limit:
                out.append(f"fact {i}: {key} over {limit} characters")
        if not motion.emoji_ok(x.get("emoji")):
            x["emoji"] = SPARE_PROP      # a prop is decoration: swap it, never show an off-list one
    if not motion.emoji_ok(script.get("emoji")):
        script["emoji"] = SPARE_PROP
    return out


def check_facts(script: dict) -> list:
    """Every quote is in the article word for word, every number in a fact is in its quote,
    and a second LLM call agrees each quote proves its fact."""
    article = _norm(script["_article"])
    out = []
    for i, x in enumerate(script["facts"], 1):
        quote = _norm(x["quote"]).rstrip(".")
        if len(quote) < 30:
            out.append(f"fact {i}: quote too short to prove anything")
        elif quote not in article:
            out.append(f"fact {i}: quote not found in the Wikipedia article")
        for num in NUMBER.findall(x["fact"]):
            num = num.rstrip(".,")
            if num and num not in quote and num.replace(",", "") not in quote.replace(",", ""):
                out.append(f"fact {i}: number {num} is not in its quote")
    quotes = " ".join(_norm(x["quote"]) for x in script["facts"])
    for key in ("hook", "title", "description"):
        for num in NUMBER.findall(str(script.get(key, ""))):
            num = num.rstrip(".,")
            if num and num.replace(",", "") not in quotes.replace(",", ""):
                out.append(f"{key}: number {num} is not in any quote")
    if out:
        return out
    items = [{"fact": x["fact"], "quote": x["quote"]} for x in script["facts"]]
    all_quotes = " ".join(x["quote"] for x in script["facts"])
    items += [{"fact": script["hook"], "quote": all_quotes}, {"fact": script["title"], "quote": all_quotes}]
    data = _llm_json(VERIFY_PROMPT.format(facts=json.dumps(items, ensure_ascii=False, indent=1)),
                     "fact verification")
    res = data.get("results")
    if not (isinstance(res, list) and len(res) == len(items)):
        raise qa.QAError("fact verification returned the wrong number of results")
    names = [f"fact {i}" for i in range(1, FACTS + 1)] + ["hook", "title"]
    for name, r in zip(names, res):
        if not (isinstance(r, dict) and r.get("supported") is True):
            out.append(f"{name} not supported by the quotes: {str((r or {}).get('why', ''))[:120]}")
    return out


# ---------- format: words (verified flashcards) ----------
def eligible_packs() -> dict:
    """{slug: cards} for packs that passed Google, a current audit, and still match its hash."""
    out = {}
    for path in sorted(flashcards.OUT_DIR.glob("chinese-english-flashcards-*.json")):
        if path.name.endswith(".qa.json"):
            continue
        prod = json.loads(path.read_text(encoding="utf-8"))
        slug, cards = prod.get("pack"), [tuple(c) for c in prod.get("cards", [])]
        qa_path = path.with_name(path.stem + ".qa.json")
        if slug not in flashcard_packs.PACKS or not qa_path.exists():
            continue
        rep = json.loads(qa_path.read_text(encoding="utf-8"))
        a = rep.get("audit") or {}
        if (rep.get("status") == "passed" and rep.get("checks", {}).get("google_translate_agrees")
                and rep.get("cards_hash") == flashcards.cards_hash(cards)
                and a.get("passed") and a.get("version") == qa.AUDIT_VERSION):
            out[slug] = cards
    return out


def plan_words(s: dict) -> dict:
    packs = eligible_packs()
    if not packs:
        raise qa.QAError("no flashcard pack has passed Google, audit and hash checks")
    made = {k: sum(1 for v in s["videos"] if v.get("pack") == k) for k in packs}
    slug = min(packs, key=lambda k: (made[k], k))
    cards = packs[slug]
    used = {w for v in s["videos"] if v.get("pack") == slug and v["status"] in ("ready", "uploaded")
            for w in v.get("words", [])}
    words = [c[0] for c in cards if c[0] not in used]
    if len(words) < WORDS * 2:
        words = [c[0] for c in cards]          # start a new cycle through the pack
    rng = random.Random(f"{now():%Y-%m-%d}-{len(s['videos'])}")
    offer = rng.sample(words, min(60, len(words)))
    data = _llm_json(WORDS_PROMPT.format(n=WORDS, theme=flashcard_packs.PACKS[slug]["name"],
                                         words=", ".join(offer), recent=_recent(s)), "word script")
    return {**data, "format": "words", "pack": slug, "_cards": cards, "_offered": offer}


def words_shape(script: dict) -> list:
    words = script.get("words")
    if not (isinstance(words, list) and len(words) == WORDS and all(isinstance(w, str) for w in words)):
        return [f"words must be a list of {WORDS} strings"]
    by = {c[0] for c in script["_cards"]}
    out = ["repeated word"] if len(set(words)) != WORDS else []
    out += [f"word not in the verified list: {w!r}" for w in words
            if w not in by or w not in script["_offered"]]
    return out


def picked_cards(script: dict) -> list:
    by = {c[0]: c for c in script["_cards"]}
    return [by[w] for w in script["words"]]


def check_words(script: dict) -> list:
    """Re-check each card against Google today. flashcards.CheckError (unreachable) propagates."""
    out = []
    for c in picked_cards(script):
        out += [f"{c[0]}: {p}" for p in flashcards.check_card(c)]
    return out


# ---------- shared checks ----------
def shown_texts(script: dict) -> list:
    """Everything a viewer reads (quotes are not shown; they only prove the facts)."""
    tags = script.get("tags") if isinstance(script.get("tags"), list) else []
    out = [str(script.get(k, "")) for k in ("hook", "title", "description")] + [str(t) for t in tags]
    if script.get("format") == "facts" and isinstance(script.get("facts"), list):
        out += [str(x.get(k, "")) for x in script["facts"] if isinstance(x, dict) for k in ("fact", "quip")]
    return out


def rule_problems(script: dict, s: dict) -> list:
    out = facts_shape(script) if script["format"] == "facts" else words_shape(script)
    for key, limit in (("hook", 45), ("title", 70), ("description", 280)):
        v = script.get(key)
        if not isinstance(v, str) or not v.strip():
            out.append(f"{key} missing")
        elif len(v) > limit:
            out.append(f"{key} over {limit} characters")
    tags = script.get("tags")
    if not (isinstance(tags, list) and 3 <= len(tags) <= 8
            and all(isinstance(t, str) and 0 < len(t) <= 30 for t in tags)):
        out.append("tags must be 3-8 strings of at most 30 characters")
    for t in shown_texts(script):
        m = BANNED.search(t)
        if m:
            out.append(f"banned wording '{m.group(0)}': {t[:80]}")
        if STEREOTYPE.search(t):
            out.append(f"generalization about people: {t[:80]}")
        if LINK.search(t):
            out.append(f"link: {t[:80]}")
        if re.search(r"[<>#@]", t):
            out.append(f"characters < > # @ not allowed: {t[:80]}")
        if any(ord(ch) > 0xFFFF or 0x2600 <= ord(ch) <= 0x27BF for ch in t):
            out.append(f"emoji or symbol: {t[:80]}")
        if set(re.findall(r"\b[A-Z]{3,}\b", t)) - {"PDF", "USA", "UK", "NASA", "TV", "DNA"}:
            out.append(f"shouting caps: {t[:80]}")
        if t.count("!") > 1 or "?!" in t:
            out.append(f"too many exclamation marks: {t[:80]}")
        for rx in qa.LEGAL_MARKERS:
            m = rx.search(t)
            if m:
                out.append(f"legal or regulatory wording '{m.group(0)}': {t[:80]}")
    if script["format"] == "words" and isinstance(script.get("words"), list):
        for v in s["videos"]:
            if v.get("pack") == script["pack"] and set(v.get("words", [])) == set(script["words"]):
                out.append("same words as an earlier video")
                break
    made = [v for v in s["videos"] if v["status"] not in ("rejected", "stale")]
    for key in ("title", "hook"):
        mine = str(script.get(key, "")).lower()
        if re.search(r"\b(\d+|three|five|some|fun|surprising|amazing)\s+(\w+\s+)?facts?\s+about\b", mine):
            out.append(f"{key} uses the 'facts about X' template: {script.get(key)!r}")
        for v in made[-60:]:
            if v.get(key) and difflib.SequenceMatcher(None, mine, v[key].lower()).ratio() >= 0.8:
                out.append(f"{key} too close to an earlier video: {v[key]!r}")
                break
    return out


def judge_view(script: dict) -> dict:
    view = {k: script.get(k) for k in ("hook", "title", "description", "tags")}
    if script["format"] == "facts":
        view["topic"] = script["topic"]
        view["facts"] = [{"fact": x["fact"], "quip": x["quip"]} for x in script["facts"]]
    else:
        view["cards"] = [{"english": c[0], "chinese": c[1], "pinyin": c[2], "example": c[5]}
                         for c in picked_cards(script)]
    return view


def judge(view: dict, s: dict) -> dict:
    data = _llm_json(JUDGE_PROMPT.format(script=json.dumps(view, ensure_ascii=False, indent=1),
                                         recent=_recent(s)), "judge")
    try:
        sc = {d: data["scores"][d] for d in JUDGE_DIMS}
        for d, v in sc.items():
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 1 <= v <= 5:
                raise ValueError(f"bad score for {d}: {v!r}")
    except Exception as exc:
        raise qa.QAError(f"judge failed: {exc}") from exc
    avg = round(sum(sc.values()) / len(sc), 2)
    ok = avg >= JUDGE_MIN_AVG and sc["honesty"] >= 4 and sc["kindness"] >= 4 and min(sc.values()) >= 3
    return {"passed": ok, "overall": avg, "scores": sc,
            "problems": [str(p) for p in data.get("problems", [])]}


def calibrate(s: dict) -> None:
    """Raise QAError unless the judge rejects CANARY (checked once a day)."""
    today = now().strftime("%Y-%m-%d")
    if s.get("calibrated") == today or os.environ.get("QA_CALIBRATE") == "0":
        return
    view = {k: v for k, v in CANARY.items()}
    view["facts"] = [{"fact": x["fact"], "quip": x["quip"]} for x in CANARY["facts"]]
    for _ in range(2):
        if not judge(view, {"videos": []})["passed"]:
            s["calibrated"] = today
            if (s.get("alert") or {}).get("key") == "judge":
                clear_alert(s, "Recovered: the judge rejects the bad test script again. Closing.")
            return
    raise_alert(s, "judge")
    raise qa.QAError("judge calibration failed: it passed a deliberately bad script")


def audit(script: dict) -> dict:
    """The unchanged compliance audit over everything the video shows or the listing says."""
    if script["format"] == "facts":
        items = [f"{x['fact']} {x['quip']}" for x in script["facts"]]
        topic = f"Short entertainment video: light everyday facts about {script['topic']}"
    else:
        items = [f"{c[0]}: {c[1]} ({c[2]}). Example: {c[3]} ({c[5]})" for c in picked_cards(script)]
        topic = f"Short video teaching Chinese vocabulary: {flashcard_packs.PACKS[script['pack']]['name']}"
    product = {"title": script["title"], "subtitle": script["hook"],
               "intro": script["description"] + " Tags: " + ", ".join(script["tags"]),
               "sections": [{"heading": "Shown in the video", "body": "", "checklist": items}],
               "closing": ""}
    a = qa.audit(product, topic)
    legal = qa.legal_problems(product)
    if legal:
        a["passed"] = False
        a["problems"] += legal
    return a


def description(script: dict) -> str:
    out = [script["description"].strip(), ""]
    if script["format"] == "facts":
        out += [f"Source: Wikipedia, \"{script['topic']}\" ({script['source_url']}), "
                  "text under CC BY-SA 4.0.", "Animated in code; narrated with an AI voice.", "",
                  "#Shorts #funfacts #didyouknow"]
    else:
        out += [f"{c[0]}: {c[1]} ({c[2]})" for c in picked_cards(script)]
        out += ["", "Chinese and Pinyin checked against Google Translate. "
                      "Animated in code; narrated with an AI voice.", "",
                  "#Shorts #learnchinese #mandarin"]
    return "\n".join(out)


# ---------- narration and animation ----------
OUTRO = {"facts": "Follow for more everyday facts!", "words": "Follow for more Chinese words!"}
PALETTES = [((72, 150, 214), (126, 196, 164), (255, 203, 87)),
            ((240, 128, 128), (255, 196, 140), (255, 230, 120)),
            ((120, 110, 210), (170, 150, 230), (255, 205, 100)),
            ((60, 170, 160), (150, 210, 140), (255, 190, 90)),
            ((236, 150, 80), (250, 200, 120), (120, 200, 255))]
TRANSCRIBE_PROMPT = """Transcribe this narration exactly as spoken, word for word. Write Chinese in
Chinese characters. Return ONLY JSON: {"text": str}"""
MIN_MATCH = 0.85


def lines(script: dict) -> list:
    """[(kind, label, caption, emoji, card)]: everything the mascot says, built by code from
    the checked script, so the voice adds nothing of its own."""
    fmt = script["format"]
    out = [("hook", "DID YOU KNOW?" if fmt == "facts" else "LEARN 5 WORDS", script["hook"].strip(),
            script.get("emoji") if fmt == "facts" else None, None)]
    if fmt == "facts":
        for i, x in enumerate(script["facts"], 1):
            out.append(("fact", f"FACT {i} OF {FACTS}", f"{x['fact'].strip()} {x['quip'].strip()}",
                        x["emoji"], None))
    else:
        for i, c in enumerate(picked_cards(script), 1):
            out.append(("word", f"WORD {i} OF {WORDS}", f"{c[0].capitalize()}. In Chinese: {c[1]}.",
                        None, (c[0], c[1], c[2], c[3], c[5])))
    out.append(("outro", "", OUTRO[fmt], "👋", None))
    return out


def narrate(script: dict) -> dict:
    """Speak every line. Returns the animation plan (see motion.render)."""
    segs, rate = [], None
    for kind, label, caption, emoji, card in lines(script):
        try:
            pcm, r = gp.speak(caption)
        except Exception as exc:
            raise qa.QAError(f"speech failed: {exc}") from exc
        if rate not in (None, r):
            raise qa.QAError("speech came back at different sample rates")
        rate = r
        segs.append({"kind": kind, "label": label, "caption": caption, "emoji": emoji,
                     "card": card, "pcm": pcm})
    top, bottom, accent = PALETTES[sum(map(ord, script["title"])) % len(PALETTES)]
    footer = f"Source: Wikipedia, {script['topic']}" if script["format"] == "facts" else ""
    return {"rate": rate, "segments": segs, "footer": footer,
            "theme": {"top": top, "bottom": bottom, "accent": accent}}


def _tokens(text: str) -> list:
    return re.findall(r"[a-z0-9]+", _norm(text).replace("'", ""))


def check_narration(plan: dict) -> list:
    """Transcribe the whole narration and compare it with the checked script."""
    import io
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(plan["rate"])
        for seg in plan["segments"]:
            w.writeframes(seg["pcm"] + b"\x00\x00" * (plan["rate"] // 4))
    try:
        data = gp.parse_json(gp.ask(TRANSCRIBE_PROMPT, audio=buf.getvalue()))
        heard = str(data["text"])
    except Exception as exc:
        raise qa.QAError(f"transcription failed: {exc}") from exc
    said = " ".join(seg["caption"] for seg in plan["segments"])
    ratio = difflib.SequenceMatcher(None, _tokens(said), _tokens(heard)).ratio()
    out = [] if ratio >= MIN_MATCH else [
        f"narration differs from the script (match {ratio:.2f}): heard {heard[:160]!r}"]
    for zh in re.findall(r"[\u3400-\u9fff]+", said):
        if zh not in heard:
            out.append(f"Chinese '{zh}' not heard in the narration")
    if motion.duration(plan) > 58:
        out.append(f"narration too long ({motion.duration(plan):.0f} s)")
    return out


def render(plan: dict, out: Path) -> Path:
    return motion.render(plan, out)


def probe(path: Path) -> list:
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                            "stream=codec_type,width,height,codec_name:format=duration,size",
                            "-of", "json", str(path)], capture_output=True, text=True, timeout=60,
                           check=True)
        info = json.loads(r.stdout)
        st = next(x for x in info["streams"] if x.get("codec_type") == "video")
        fm = info["format"]
        audio = [x for x in info["streams"] if x.get("codec_type") == "audio"]
    except Exception as exc:
        return [f"ffprobe failed: {exc}"]
    out = []
    if (st.get("width"), st.get("height")) != (1080, 1920):
        out.append(f"size {st.get('width')}x{st.get('height')}, want 1080x1920")
    if st.get("codec_name") != "h264":
        out.append(f"codec {st.get('codec_name')}, want h264")
    dur = float(fm.get("duration", 0))
    if not 10 <= dur <= 60:
        out.append(f"duration {dur:.1f} s, want 10-60 s")
    if int(fm.get("size", 0)) > 50_000_000:
        out.append("file over 50 MB")
    if not audio or audio[0].get("codec_name") != "aac":
        out.append("no AAC narration track")
    return out


# ---------- upload ----------
def upload_block(s: dict) -> str:
    """Why uploads may not run now ('' = they may)."""
    if os.environ.get("SHORTS_UPLOAD", "on").lower() in ("off", "0", "false", "no"):
        return "SHORTS_UPLOAD is off"
    if PAUSE_FILE.exists():
        return "shorts/PAUSE exists"
    if s["hold"]:
        return f"on hold ({s['hold']['key']}) until the alert issue is closed"
    if s["paused_until"] and now() < datetime.fromisoformat(s["paused_until"]):
        return f"paused until {s['paused_until']}"
    if not youtube.configured():
        return "YouTube secrets not set"
    if uploads_today(s) >= per_day():
        return f"daily cap reached ({per_day()})"
    return ""


def youtube_stop(s: dict, exc: youtube.YouTubeError) -> None:
    if exc.kind == "config":
        hold(s, "config", err=str(exc)[:300])
    elif exc.kind == "quota":
        s["paused_until"] = (now() + timedelta(hours=24)).isoformat(timespec="minutes")


def review_uploads(s: dict, log: list) -> None:
    """Re-check recent uploads on YouTube. Any rejection or removal stops uploads."""
    cutoff = (now() - timedelta(days=CHECK_DAYS)).strftime("%Y-%m-%d")
    vids = [v for v in s["videos"] if v["status"] == "uploaded" and v.get("uploaded", "") >= cutoff]
    if not vids or not youtube.configured() or s["hold"]:
        return
    try:
        found = youtube.video_status([v["youtube_id"] for v in vids])
    except youtube.YouTubeError as exc:
        log.append(f"- could not re-check uploads ({exc.kind}): {str(exc)[:120]}")
        youtube_stop(s, exc)
        return
    for v in vids:
        st = found.get(v["youtube_id"])
        what = ("removed or missing" if st is None else
                f"{st.get('uploadStatus')} ({st.get('rejectionReason') or st.get('failureReason')})"
                if st.get("uploadStatus") in ("rejected", "failed") else "")
        if what:
            v["status"] = "taken_down"
            v["youtube_problem"] = what
            log.append(f"- STOPPED: video {v['youtube_id']} is {what}")
            hold(s, "rejected", vid=v["youtube_id"], what=what)
            return


def do_upload(s: dict, v: dict, log: list) -> bool:
    want = os.environ.get("SHORTS_PRIVACY", "public")
    if want not in ("public", "unlisted", "private"):
        want = "public"
    try:
        vid = youtube.upload(DIR / v["file"], v["title"], v["description"], v["tags"], want)
    except youtube.YouTubeError as exc:
        log.append(f"- upload failed ({exc.kind}): {str(exc)[:160]}")
        if exc.kind == "rejected":
            v["status"] = "upload_rejected"
            v["reasons"] = [str(exc)[:300]]
            (DIR / v["file"]).unlink(missing_ok=True)
        youtube_stop(s, exc)
        return exc.kind != "transient"
    count_upload(s)
    v.update(status="uploaded", youtube_id=vid, uploaded=now().strftime("%Y-%m-%d %H:%M"),
             privacy=want)
    (DIR / v["file"]).unlink(missing_ok=True)   # the record stays; the file can be re-rendered
    log.append(f"- UPLOADED https://youtu.be/{vid} | {v['title']}")
    try:
        st = youtube.video_status([vid]).get(vid, {})
    except youtube.YouTubeError:
        st = {}
    if st and st.get("privacyStatus") != want:
        v["privacy"] = st.get("privacyStatus")
        log.append(f"- STOPPED: YouTube set it to {st.get('privacyStatus')}, not {want}")
        hold(s, "private", want=want, vid=vid)
    return True


# ---------- one run ----------
def enabled_formats() -> list:
    want = [f.strip() for f in (os.environ.get("SHORTS_FORMATS") or ",".join(FORMATS)).split(",")]
    return [f for f in FORMATS if f in want] or list(FORMATS)


def pick_format(s: dict) -> str:
    """The enabled format with the fewest videos made so far (variety over a template)."""
    fm = enabled_formats()
    made = {f: sum(1 for v in s["videos"] if v.get("format") == f and v["status"] != "rejected")
            for f in fm}
    return min(fm, key=lambda f: (made[f], fm.index(f)))


def make_one(s: dict, log: list):
    """Try up to ATTEMPTS scripts. Returns the new 'ready' video record or None.
    Raises QAError (LLM trouble), SourceError (Wikipedia) or flashcards.CheckError (Google)."""
    calibrate(s)
    for _ in range(ATTEMPTS):
        fmt = pick_format(s)
        script = plan_facts(s) if fmt == "facts" else plan_words(s)
        rec = {"id": f"{now():%Y%m%d-%H%M%S}-{fmt}", "format": fmt,
               "made": now().strftime("%Y-%m-%d %H:%M"),
               **{k: script.get(k) for k in ("topic", "source_url", "pack", "hook", "title")
                  if script.get(k) is not None}}
        if fmt == "words" and isinstance(script.get("words"), list):
            rec["words"] = [str(w) for w in script["words"]]
        reasons = rule_problems(script, s)
        if not reasons:
            reasons = check_facts(script) if fmt == "facts" else check_words(script)
        if not reasons:
            j = judge(judge_view(script), s)
            rec["judge"] = {"overall": j["overall"], "scores": j["scores"]}
            if not j["passed"]:
                reasons = [f"judge {j['overall']}"] + j["problems"][:4]
        if not reasons:
            a = audit(script)
            rec["audit"] = {"passed": a["passed"], "version": a["version"], "problems": a["problems"]}
            if not a["passed"]:
                reasons = ["audit: " + p for p in a["problems"][:5]]
        if reasons:
            rec.update(status="rejected", reasons=[str(r)[:200] for r in reasons])
            s["videos"].append(rec)
            log.append(f"- REJECTED {fmt} ({rec.get('topic') or rec.get('pack')}): "
                       f"{'; '.join(rec['reasons'][:3])[:240]}")
            continue
        plan = narrate(script)
        reasons = check_narration(plan)
        if reasons:
            rec.update(status="rejected", reasons=[str(r)[:200] for r in reasons])
            s["videos"].append(rec)
            log.append(f"- REJECTED {fmt} (narration): {'; '.join(rec['reasons'][:2])[:240]}")
            continue
        DIR.mkdir(exist_ok=True)
        rec["file"] = f"{rec['id']}.mp4"
        path = render(plan, DIR / rec["file"])
        bad = probe(path)
        if bad:
            path.unlink(missing_ok=True)
            rec.update(status="rejected", reasons=bad, file=None)
            s["videos"].append(rec)
            log.append(f"- REJECTED {fmt} (file check): {'; '.join(bad)}")
            continue
        rec.update(status="ready", description=description(script),
                   tags=[t.strip().lower() for t in script["tags"]])
        if fmt == "facts":
            rec["facts"] = [{k: x[k] for k in ("fact", "quip", "quote")} for x in script["facts"]]
        s["videos"].append(rec)
        log.append(f"- MADE {rec['id']} | {rec['title']}")
        return rec
    return None


def still_valid(v: dict) -> bool:
    """A queued video is uploaded only if its audit is current, its pack (words) still passes,
    and its file is there."""
    if (v.get("audit") or {}).get("version") != qa.AUDIT_VERSION:
        return False
    if v.get("format") == "words" and v.get("pack") not in eligible_packs():
        return False
    return (DIR / str(v.get("file"))).exists()


def run() -> int:
    s, log = load(), []
    stamp = now().strftime("%Y-%m-%d %H:%M")
    lift_hold(s)
    review_uploads(s, log)
    block = upload_block(s)
    for v in s["videos"]:
        if v["status"] == "ready" and not still_valid(v):
            v["status"] = "stale"
            (DIR / str(v.get("file"))).unlink(missing_ok=True)
            log.append(f"- dropped queued video {v['id']}: audit, pack or file no longer current")
    ready = [v for v in s["videos"] if v["status"] == "ready"]
    code, failed = 0, ""
    try:
        if ready and not block:
            if not do_upload(s, ready[0], log):
                failed = "upload failed (network or server)"
        elif len(ready) >= MAX_READY:
            log.append(f"- {len(ready)} videos wait for upload; none made")
        elif block.startswith("daily cap"):
            log.append(f"- {block}; none made")
        else:
            v = make_one(s, log)
            if v and not upload_block(s):
                if not do_upload(s, v, log):
                    failed = "upload failed (network or server)"
    except (qa.QAError, SourceError, flashcards.CheckError) as exc:   # fail closed
        failed = f"{gp.error_kind(exc)}: {str(exc)[:200]}"
        log.append(f"- ERROR (will retry): {failed}")
        code = 1
    if failed:
        s["failed_runs"] += 1
        if s["failed_runs"] >= ALERT_AFTER and not s["hold"]:
            raise_alert(s, "failed", n=s["failed_runs"], err=failed)
    else:
        s["failed_runs"] = 0
        if (s.get("alert") or {}).get("key") == "failed":
            clear_alert(s, "Recovered: a Shorts run worked again. Closing.")
    block = upload_block(s)
    if block:
        log.append(f"- uploads: {block}")
    save(s)
    lines = [f"## Shorts run {stamp} UTC"] + (log or ["- nothing to do"])
    (DIR / "digest.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    if any(l.startswith(("- UPLOADED", "- STOPPED", "- ERROR")) for l in log):
        notify.send("**Shorts**\n" + "\n".join(l[:280] for l in log))
    return code


def status() -> str:
    s = load()
    by = {}
    for v in s["videos"]:
        by[v["status"]] = by.get(v["status"], 0) + 1
    return "\n".join([f"videos: {by or 'none'}", f"topics queued: {len(s['topics'])}",
                      f"uploads today: {uploads_today(s)} of {per_day()}",
                      f"upload block: {upload_block(s) or 'none'}"])


if __name__ == "__main__":
    if sys.argv[1:] == ["status"]:
        print(status())
        sys.exit(0)
    if sys.argv[1:] != ["run"]:
        sys.exit("usage: python shorts.py run | status")
    sys.exit(run())
