#!/usr/bin/env python3
"""Turn product JSON into a styled printable PDF.

The JSON can come from Claude in a chat window (free, manual), or from an LLM
API call (automated). Rendering, validation, and file naming are the same.

Usage:
  pip install reportlab
  python generate_product.py --sample                 # no API key needed
  python generate_product.py --json product.json      # JSON written by Claude
  python generate_product.py --topic "weekly meal prep planner for new parents"
      (needs GEMINI_API_KEY; model is GEMINI_MODEL, default gemini-3.5-flash-lite)
"""
import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (KeepTogether, NextPageTemplate, PageBreak, Paragraph,
                                Spacer, Table, TableStyle)

import design

OUT_DIR = Path("output")
ACCENT = colors.HexColor("#2F5D50")
MUTED = colors.HexColor("#5B6B66")

PROMPT = """You are writing a printable digital product (a practical guide with checklists).
Topic: {topic}
Return ONLY JSON with this exact shape:
{{"title": str, "subtitle": str, "intro": str,
 "sections": [{{"heading": str, "body": str, "checklist": [str, ...]}}, ...],
 "closing": str}}
Rules: 5-7 sections, 5-8 checklist items each, specific and actionable, no filler,
no emojis, plain text only.
If the topic names a country, city or region, write for that place: name it in the title, use
its spelling, everyday words and units (for example flat or apartment, postcode or ZIP code,
metric or imperial) and never mix in another country's terms.
Content rules, strictly: never cite or describe laws, regulations, deadlines, fees or amounts;
where the topic touches them, write a task to check the official sources instead. No legal,
medical, financial, tax or insurance advice. Nothing that could hurt anyone or violate human
rights: no unsafe instructions, no tracking or surveillance of people, no discrimination or
stereotyping, no coercion. Every item is a concrete task, not advice."""

TRACKER_PROMPT = PROMPT.replace(
    "(a practical guide with checklists)", "(a checklist plus fill-in tracker pages)").replace(
    ' "closing": str}}', ' "trackers": [{{"heading": str, "columns": [str, ...], "rows": int}}, ...],\n'
    ' "closing": str}}').replace(
    "Rules: 5-7 sections, 5-8 checklist items each,",
    "Rules: 3-5 sections, 4-6 checklist items each; 2-3 trackers: blank tables the buyer fills in "
    "by hand, each with 3-6 short column labels (1-3 words, for example Date, Item, Done, Notes) "
    "and 10-20 rows; never pre-fill amounts or numbers. Checklists:")
TRACKER_PREFIX = "tracker:"


def is_tracker(topic: str) -> bool:
    return str(topic).strip().lower().startswith(TRACKER_PREFIX)


def bare_topic(topic: str) -> str:
    return str(topic).strip()[len(TRACKER_PREFIX):].strip() if is_tracker(topic) else str(topic)


DISCLAIMER = ("General information only, not legal, financial or medical advice. Rules, "
              "deadlines and fees differ by place and change over time; confirm details "
              "with official sources.")
LESSONS = Path("lessons.txt")


def build_prompt(topic: str) -> str:
    """PROMPT plus the current lessons (written weekly by lessons.py), if any."""
    template = TRACKER_PROMPT if is_tracker(topic) else PROMPT
    prompt = template.format(topic=bare_topic(topic))
    lessons = LESSONS.read_text(encoding="utf-8").strip() if LESSONS.exists() else ""
    if lessons:
        prompt += "\nLessons from past editor reviews (follow them):\n" + lessons
    return prompt


SAMPLE = {
    "title": "The Weekly Reset Checklist",
    "subtitle": "A one-page-per-area routine for a calmer home",
    "intro": "Small, repeatable resets beat big weekend cleanups. Work through one "
             "section a day, or batch them on a single afternoon.",
    "sections": [
        {"heading": "Kitchen", "body": "Start here because it sets the tone for the week.",
         "checklist": ["Clear and wipe counters", "Empty the fridge of expired items",
                       "Run the dishwasher before bed", "Plan three dinners"]},
        {"heading": "Living Space", "body": "Aim for surfaces that are clear, not perfect.",
         "checklist": ["Return stray items to their homes", "Dust visible surfaces",
                       "Vacuum high-traffic areas", "Fluff cushions and fold throws"]},
        {"heading": "Planning", "body": "Ten minutes now saves an hour of scrambling later.",
         "checklist": ["Review the calendar", "Pick top three priorities",
                       "Prep tomorrow's bag or outfit"]},
    ],
    "closing": "Progress beats perfection. Repeat weekly and adjust the list to fit your home.",
}


# ---------- LLM step: every call goes through ask(); swap call_llm to change provider ----------
CALLS = 0  # LLM calls made by this process (harness.py records the daily total)
RETRY_WAIT = {"quota": 60, "transient": 20}  # seconds before the one retry of a call


def error_kind(exc: BaseException) -> str:
    """Sort an LLM or pipeline error so the harness knows what to do with it:
    quota (HTTP 429: wait), config (key or model refused: the owner must act),
    transient (network or server error: try again) or content (bad JSON, failed validation,
    anything else: the topic's own problem). Follows the exception's cause chain."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if getattr(exc, "kind", None) in ("quota", "config", "transient", "content"):
            return exc.kind
        if isinstance(exc, urllib.error.HTTPError):
            detail = str(getattr(exc, "detail", "")).lower()
            if exc.code == 429:
                return "quota"
            if exc.code in (401, 403, 404) or (exc.code == 400 and "api key" in detail):
                return "config"
            if exc.code >= 500:
                return "transient"
        elif isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError)):
            return "transient"
        exc = exc.__cause__ or exc.__context__
    return "content"


def ask(prompt: str, audio: bytes = None) -> str:
    """Single entry point for all LLM calls. Sleeps SLEEP_SECONDS after each call.
    A rate-limit or network error is retried once after a pause; anything else is raised.
    audio: optional WAV bytes sent with the prompt (used to transcribe narration)."""
    return _call(lambda: call_llm(prompt) if audio is None else call_llm(prompt, audio=audio))


def speak(text: str) -> tuple:
    """Text to speech through the same provider: (16-bit mono PCM bytes, sample rate).
    Same retry and pause rules as ask()."""
    return _call(lambda: call_tts(text))


def _call(fn):
    global CALLS
    pause = float(os.environ.get("SLEEP_SECONDS") or 15)
    for attempt in (1, 2):
        CALLS += 1
        try:
            return fn()
        except Exception as exc:
            kind = error_kind(exc)
            if attempt == 2 or kind not in RETRY_WAIT:
                raise
            print(f"  LLM {kind} error, retrying once")
            time.sleep(RETRY_WAIT[kind] if pause > 0 else 0)
        finally:
            time.sleep(pause)


def _gemini(model: str, body: dict) -> dict:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        err = RuntimeError("GEMINI_API_KEY is not set (or use --json / --sample instead)")
        err.kind = "config"  # the harness pauses and alerts the owner
        raise err
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    req = urllib.request.Request(
        url, json.dumps(body).encode(),
        {"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:  # keep the reason (never contains the key)
        try:
            exc.detail = exc.read()[:400].decode("utf-8", "replace")
        except Exception:
            exc.detail = ""
        raise


def call_llm(prompt: str, audio: bytes = None) -> str:
    model = os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite"
    parts = [{"text": prompt}]
    if audio is not None:
        parts.append({"inlineData": {"mimeType": "audio/wav",
                                     "data": base64.b64encode(audio).decode("ascii")}})
    data = _gemini(model, {"contents": [{"parts": parts}],
                           "generationConfig": {"responseMimeType": "application/json"}})
    parts = data["candidates"][0]["content"]["parts"]  # KeyError if blocked/empty
    text = "".join(x.get("text", "") for x in parts if not x.get("thought"))
    if not text.strip():
        raise ValueError("empty LLM response")
    return text


TTS_STYLE = "Say this in a warm, upbeat, playful voice, like a friend sharing fun trivia: "


def call_tts(text: str) -> tuple:
    model = os.environ.get("TTS_MODEL") or "gemini-2.5-flash-preview-tts"
    voice = os.environ.get("TTS_VOICE") or "Puck"
    data = _gemini(model, {"contents": [{"parts": [{"text": TTS_STYLE + text}]}],
                           "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                               "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}})
    part = data["candidates"][0]["content"]["parts"][0]["inlineData"]  # KeyError if blocked
    m = re.search(r"rate=(\d+)", part.get("mimeType", ""))
    pcm = base64.b64decode(part["data"])
    if len(pcm) < 4800:
        raise ValueError("empty speech response")
    return pcm, int(m.group(1)) if m else 24000


def parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    return json.loads(text)


# ---------- Validation (cheap automatic gate before rendering) ----------
def validate(p: dict, need_trackers: bool = False) -> list:
    if not isinstance(p, dict):
        return ["response is not a JSON object"]
    problems = validate_trackers(p.get("trackers"), need_trackers)
    return problems + _validate_sections(p)


def validate_trackers(trackers, needed: bool) -> list:
    if trackers is None:
        return ["missing 'trackers'"] if needed else []
    if not isinstance(trackers, list) or not 1 <= len(trackers) <= 4:
        return ["'trackers' must be a list of 1-4 tables"]
    out = []
    for i, t in enumerate(trackers, 1):
        if not isinstance(t, dict) or not isinstance(t.get("heading"), str) or not t["heading"].strip():
            out.append(f"tracker {i} missing heading")
            continue
        cols = t.get("columns")
        if not isinstance(cols, list) or not 2 <= len(cols) <= 6 or not all(
                isinstance(c, str) and c.strip() and len(c) <= 28 for c in cols):
            out.append(f"tracker {i} needs 2-6 short column labels")
        if not isinstance(t.get("rows"), int) or not 5 <= t["rows"] <= 30:
            out.append(f"tracker {i} needs 5-30 rows")
    return out


def _validate_sections(p: dict) -> list:
    problems = []
    for k in ("title", "subtitle", "intro", "sections", "closing"):
        if not p.get(k):
            problems.append(f"missing '{k}'")
    secs = p.get("sections") or []
    if not isinstance(secs, list) or not all(isinstance(s, dict) for s in secs):
        return problems + ["'sections' must be a list of objects"]
    if len(secs) < 3:
        problems.append("fewer than 3 sections")
    for i, s in enumerate(secs, 1):
        if not s.get("heading") or not s.get("body"):
            problems.append(f"section {i} missing heading/body")
        items = s.get("checklist") or []
        if not isinstance(items, list) or len(items) < 3:
            problems.append(f"section {i} has fewer than 3 checklist items")
        elif not all(isinstance(t, str) and t.strip() for t in items):
            problems.append(f"section {i} has empty or non-text checklist items")
    return problems


def slugify(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(title).lower()).strip("-")[:60].strip("-") or "product"


# ---------- Rendering ----------
def clean(text: str) -> str:
    """Escape for ReportLab and drop characters the built-in fonts can't draw."""
    text = str(text).encode("cp1252", "ignore").decode("cp1252")
    return escape(text)


def render(p: dict, path: Path) -> None:
    if p.get("type") == "calendar":
        import calendars
        return calendars.render(p, path)
    th = design.Theme(p["title"], p.get("subtitle", ""), p.get("intro", ""))
    icons = design.pick_icons([str(sec["heading"]) for sec in p["sections"]])
    base = getSampleStyleSheet()
    intro = ParagraphStyle("In", parent=base["Normal"], fontSize=11.5, leading=17,
                           textColor=design.INK, spaceAfter=12)
    h2 = ParagraphStyle("H2", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=14,
                        textColor=th.primary, spaceBefore=14, spaceAfter=8)
    body = ParagraphStyle("B", parent=base["Normal"], fontName="Helvetica-Oblique", fontSize=10.5,
                          leading=14, textColor=design.MUTED, spaceBefore=6, spaceAfter=4,
                          leftIndent=4)
    item = ParagraphStyle("I", parent=base["Normal"], fontSize=11, leading=14.5,
                          textColor=design.INK)
    close = ParagraphStyle("C", parent=item, fontSize=11, leading=15.5)
    small = ParagraphStyle("D", parent=item, fontSize=8, leading=11, textColor=design.MUTED,
                           spaceBefore=14)

    doc = design.make_doc(path, p["title"], th, p.get("subtitle", ""), design.kind_label(p))
    n_items = sum(len(sec["checklist"]) for sec in p["sections"])
    trackers = p.get("trackers") or []
    t_icons = ["calendar" if any(w in " ".join(t["columns"]).lower() for w in ("date", "day", "week", "month"))
               else "clipboard" for t in trackers]
    half = design.CONTENT_W / 2
    entries = [(sec["heading"], icons[i]) for i, sec in enumerate(p["sections"])]
    entries += [(f"Tracker: {t['heading']}", t_icons[i]) for i, t in enumerate(trackers)]
    inside = [[design.InsideRow(i + 1, head, icon, th, half - 10)
               for i, (head, icon) in enumerate(entries[k:k + 2], start=k)]
              for k in range(0, len(entries), 2)]
    for row in inside:
        row += [""] * (2 - len(row))
    inside_table = Table(inside, colWidths=[half, half])
    inside_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                      ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                      ("TOPPADDING", (0, 0), (-1, -1), 1),
                                      ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    story = [NextPageTemplate("later"),
             Paragraph(clean(p["intro"]), intro), Spacer(1, 4),
             design.Pills([(str(n_items), "checklist items"),
                           (str(len(trackers)), "fill-in tracker pages") if trackers
                           else (str(len(p["sections"])), "sections"),
                           ("PDF", f"{th.paper}, print and tick")], th),
             Paragraph("What is inside", h2), inside_table,
             KeepTogether([
                 Paragraph("How to use it", h2),
                 design.Steps([("clipboard", "Print it", f"Use {th.paper} paper, at home or at a print shop."),
                               ("check", "Tick as you go", "Tick each box when the task is done."),
                               ("star", "Make it yours", "Skip what does not apply and add your own notes.")], th)])]

    for i, sec in enumerate(p["sections"]):
        rows = [[design.Box(th), Paragraph(clean(t), item)] for t in sec["checklist"]]
        table = Table(rows, colWidths=[0.36 * inch, design.CONTENT_W - 0.36 * inch])
        table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, th.tint]),
                                   ("LEFTPADDING", (0, 0), (0, -1), 9),
                                   ("TOPPADDING", (0, 0), (-1, -1), 4),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        story.append(KeepTogether([
            design.SectionHeader(i + 1, sec["heading"], len(sec["checklist"]), icons[i], th),
            Paragraph(clean(sec["body"]), body), table, Spacer(1, 8)]))

    head = ParagraphStyle("TH", parent=item, fontName="Helvetica-Bold", fontSize=9.5,
                          leading=12, textColor=colors.white)
    for i, t in enumerate(trackers):
        cols = [str(c) for c in t["columns"]]
        narrow = ("date", "day", "done", "qty", "amount", "cost", "time", "no.", "#", "price")
        weights = [1 if c.lower().strip() in narrow or len(c) <= 5 else 2 for c in cols]
        widths = [design.CONTENT_W * w / sum(weights) for w in weights]
        data = [[Paragraph(clean(c), head) for c in cols]] + [[""] * len(cols)] * t["rows"]
        table = Table(data, colWidths=widths, rowHeights=[24] + [22] * t["rows"], repeatRows=1)
        table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), th.primary),
                                   ("VALIGN", (0, 0), (-1, 0), "MIDDLE"),
                                   ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, th.tint]),
                                   ("LINEBELOW", (0, 1), (-1, -1), 0.5, colors.HexColor("#C9D3D6")),
                                   ("LINEAFTER", (0, 0), (-2, -1), 0.5, colors.HexColor("#C9D3D6")),
                                   ("BOX", (0, 0), (-1, -1), 0.8, th.primary)]))
        story += [PageBreak(),
                  design.SectionHeader(i + 1, t["heading"], t["rows"], t_icons[i], th,
                                       unit="rows", part="TRACKER"),
                  Spacer(1, 10), table]
    story += [Spacer(1, 6), design.Callout(Paragraph(clean(p["closing"]), close), th),
              Paragraph(clean(DISCLAIMER), small)]
    doc.build(story)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--sample", action="store_true", help="render the built-in sample")
    g.add_argument("--json", help="path to a product JSON file")
    g.add_argument("--topic", help="generate the JSON with an LLM API, then render")
    args = ap.parse_args()

    if args.sample:
        product = SAMPLE
    elif args.json:
        product = json.loads(Path(args.json).read_text(encoding="utf-8"))
    else:
        product = parse_json(ask(build_prompt(args.topic)))

    problems = validate(product)
    if problems:
        sys.exit("Rejected by validation: " + "; ".join(problems))

    OUT_DIR.mkdir(exist_ok=True)
    slug = slugify(product["title"])
    out = OUT_DIR / f"{slug}.pdf"
    render(product, out)
    (OUT_DIR / f"{slug}.json").write_text(json.dumps(product, indent=2), encoding="utf-8")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
