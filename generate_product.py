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
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (Flowable, KeepTogether, Paragraph,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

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
Content rules, strictly: never cite or describe laws, regulations, deadlines, fees or amounts;
where the topic touches them, write a task to check the official sources instead. No legal,
medical, financial, tax or insurance advice. Nothing that could hurt anyone or violate human
rights: no unsafe instructions, no tracking or surveillance of people, no discrimination or
stereotyping, no coercion. Every item is a concrete task, not advice."""

DISCLAIMER = ("General information only, not legal, financial or medical advice. Rules, "
              "deadlines and fees differ by place and change over time; confirm details "
              "with official sources.")
LESSONS = Path("lessons.txt")


def build_prompt(topic: str) -> str:
    """PROMPT plus the current lessons (written weekly by lessons.py), if any."""
    prompt = PROMPT.format(topic=topic)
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
def ask(prompt: str) -> str:
    """Single entry point for all LLM calls. Sleeps SLEEP_SECONDS after each call."""
    try:
        return call_llm(prompt)
    finally:
        time.sleep(float(os.environ.get("SLEEP_SECONDS") or 15))


def call_llm(prompt: str) -> str:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        sys.exit("Set GEMINI_API_KEY, or use --json / --sample instead.")
    model = os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"}}
    req = urllib.request.Request(
        url, json.dumps(body).encode(),
        {"Content-Type": "application/json", "x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.load(resp)
    parts = data["candidates"][0]["content"]["parts"]  # KeyError if blocked/empty
    text = "".join(x.get("text", "") for x in parts if not x.get("thought"))
    if not text.strip():
        raise ValueError("empty LLM response")
    return text


def parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    return json.loads(text)


# ---------- Validation (cheap automatic gate before rendering) ----------
def validate(p: dict) -> list:
    if not isinstance(p, dict):
        return ["response is not a JSON object"]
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


class Box(Flowable):
    """A small empty checkbox."""
    def __init__(self, size=10):
        super().__init__()
        self.size = size
        self.width = self.height = size

    def draw(self):
        self.canv.setStrokeColor(ACCENT)
        self.canv.setLineWidth(1)
        self.canv.rect(0, 1, self.size, self.size, stroke=1, fill=0)


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(MUTED)
    canvas.drawCentredString(letter[0] / 2, 0.5 * inch, f"Page {doc.page}")
    canvas.restoreState()


def render(p: dict, path: Path) -> None:
    base = getSampleStyleSheet()
    title = ParagraphStyle("T", parent=base["Title"], fontName="Helvetica-Bold",
                           fontSize=28, leading=32, textColor=ACCENT, alignment=0)
    sub = ParagraphStyle("S", parent=base["Normal"], fontSize=13, leading=17,
                         textColor=MUTED, spaceAfter=14)
    h = ParagraphStyle("H", parent=base["Heading2"], fontName="Helvetica-Bold",
                       fontSize=16, textColor=ACCENT, spaceBefore=14, spaceAfter=4)
    body = ParagraphStyle("B", parent=base["Normal"], fontSize=11, leading=15,
                          spaceAfter=6)
    item = ParagraphStyle("I", parent=body, spaceAfter=0)

    doc = SimpleDocTemplate(str(path), pagesize=letter, leftMargin=inch,
                            rightMargin=inch, topMargin=inch, bottomMargin=inch,
                            title=p["title"], author="")
    story = [Paragraph(clean(p["title"]), title),
             Paragraph(clean(p["subtitle"]), sub),
             Paragraph(clean(p["intro"]), body), Spacer(1, 6)]

    for s in p["sections"]:
        block = [Paragraph(clean(s["heading"]), h), Paragraph(clean(s["body"]), body)]
        rows = [[Box(), Paragraph(clean(t), item)] for t in s["checklist"]]
        table = Table(rows, colWidths=[0.3 * inch, 5.7 * inch])
        table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("TOPPADDING", (0, 0), (-1, -1), 4),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        block.append(table)
        story.append(KeepTogether(block))

    small = ParagraphStyle("D", parent=body, fontSize=8.5, leading=11, textColor=MUTED,
                           spaceBefore=10)
    story += [Spacer(1, 14), Paragraph(clean(p["closing"]), body),
              Paragraph(clean(DISCLAIMER), small)]
    doc.build(story, onFirstPage=footer, onLaterPages=footer)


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
