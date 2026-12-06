"""Chinese-English flashcards (sample, not part of the weekly run yet).

Cards are a fixed, human-reviewed word list (no LLM writing). Every card is checked
against Google Translate (unofficial free endpoint, stdlib only) before the PDF is made.
A card that fails the check is reported and left out; if the check cannot run, nothing is
rendered (fail closed).

Usage:  python flashcards.py verify     # check the list, print a report
        python flashcards.py build      # verify, then write output/<slug>.pdf
        python flashcards.py audit      # compliance audit (needs GEMINI_API_KEY)
"""
import json
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable, KeepTogether, NextPageTemplate, PageBreak, Paragraph, Spacer
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet

import design

OUT_DIR = Path(__file__).parent / "output"
import flashcard_packs

DISCLAIMER = ("These cards teach everyday vocabulary only. They are general information, not "
              "legal, medical or professional advice.")


def pack_text(slug: str, n: int) -> tuple:
    """(title, subtitle, intro) for a pack with n cards."""
    p = flashcard_packs.PACKS[slug]
    title = f"Chinese-English Flashcards: {p['name']}"
    subtitle = (f"{n} fold-over flashcards for {p['blurb']}: English on the front, Chinese "
                "characters, Pinyin and an example sentence on the back.")
    intro = (p["intro"] + " Each card has the English word, the Chinese characters, Pinyin "
             "with tone marks, and one short example sentence. Print the pages, cut out the "
             "cards, fold each one along the dotted line and tape or glue it shut.")
    return title, subtitle, intro

FONT_ZH = "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"
FONT_LATIN = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_LATIN_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# ---------- Google Translate check ----------
class CheckError(Exception):
    pass


def _norm_py(s: str) -> str:
    s = unicodedata.normalize("NFC", s).lower()
    return re.sub(r"[^a-zāáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜü]", "", s)


def _bare(s: str) -> str:
    """Pinyin with tone marks removed."""
    d = unicodedata.normalize("NFD", _norm_py(s))
    return unicodedata.normalize("NFC", "".join(ch for ch in d if ch not in "\u0304\u0301\u030c\u0300"))


def _marks(s: str) -> int:
    return len(re.findall(r"[āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ]", _norm_py(s)))


def pinyin_same(card_py: str, google_py: str) -> bool:
    """Equal, or equal apart from neutral tones (one side leaves a syllable unmarked)."""
    a, b = _norm_py(card_py), _norm_py(google_py)
    if a == b:
        return True
    return _bare(a) == _bare(b) and _marks(a) != _marks(b)


# Google's English for a word is often a synonym; these are accepted as the same meaning.
SYNONYMS = {"heater": {"heating", "radiator"}, "internet": {"network", "web"},
            "garbage": {"rubbish", "trash"}, "leak": {"leakage"}}

def translate(text: str) -> tuple:
    """(english, pinyin) from Google Translate for a Chinese text."""
    url = ("https://translate.googleapis.com/translate_a/single?client=gtx&sl=zh-CN&tl=en"
           "&dt=t&dt=rm&q=" + urllib.parse.quote(text))
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                data = json.loads(r.read().decode("utf-8"))
            en = "".join(seg[0] for seg in data[0] if seg and seg[0])
            py = "".join(seg[3] for seg in data[0] if seg and len(seg) > 3 and seg[3]
                         and seg[0] is None)
            return en, py
        except Exception as exc:  # network, HTTP or parse trouble
            last = exc
            time.sleep(2 * (attempt + 1))
    raise CheckError(f"Google Translate unavailable: {last}")


def _words(s: str) -> set:
    return set(re.findall(r"[a-z]+", s.lower()))


STOP = {"a", "an", "the", "to", "of"}


def meaning_ok(card_en: str, google_en: str, whole: bool = False) -> bool:
    g = _words(google_en)
    g |= {w.rstrip("s") for w in g}
    if whole:   # sentences: at least half of the content words appear in Google's English
        want = _words(card_en) - STOP
        return len(want & g) >= max(2, len(want) // 2)
    want = _words(card_en) - STOP
    if want & (g | SYNONYMS.get(card_en, set()) & g):
        return True
    return "".join(sorted(card_en.replace(" ", ""))) != "" and \
        card_en.replace(" ", "") in re.sub(r"[^a-z]", "", google_en.lower())


def check_card(card: tuple) -> list:
    """Problems found for one card (empty list = passed)."""
    en, zh, py, ex_zh, ex_py, ex_en, _ = card
    problems = []
    g_en, g_py = translate(zh)
    if not pinyin_same(py, g_py):
        problems.append(f"pinyin differs: card '{py}' vs google '{g_py}'")
    if not meaning_ok(en, g_en) and not (SYNONYMS.get(en, set()) & _words(g_en)):
        problems.append(f"meaning differs: card '{en}' vs google '{g_en}'")
    time.sleep(0.4)
    g_sen_en, g_sen_py = translate(ex_zh)
    if not pinyin_same(ex_py, g_sen_py):
        problems.append(f"sentence pinyin differs: card '{ex_py}' vs google '{g_sen_py}'")
    if not meaning_ok(ex_en, g_sen_en, whole=True):
        problems.append(f"sentence meaning differs: card '{ex_en}' vs google '{g_sen_en}'")
    time.sleep(0.4)
    return problems


# RULE (owner, 2026-12-06): keep only cards Google Translate agrees with. A card Google
# disagrees with is never accepted by hand; it is regenerated: the first ALTERNATES variant
# Google agrees with replaces it, then RESERVE cards fill any gap.
MIN_CARDS = 100   # owner's rule (2026-12-06): every theme has at least 100 cards


def pack_problems(cards) -> list:
    """Reasons a checked pack may not be built: too few cards or repeated words."""
    out = []
    if len(cards) < MIN_CARDS:
        out.append(f"only {len(cards)} cards agree with Google; at least {MIN_CARDS} needed")
    for i, field in ((0, "English"), (1, "Chinese")):
        seen, dups = set(), set()
        for c in cards:
            key = c[i].strip().lower()
            (dups if key in seen else seen).add(key)
        if dups:
            out.append(f"repeated {field} words: {', '.join(sorted(dups))}")
    return out


def verify(slug: str) -> tuple:
    """(passed cards, {english: problems}). Raises CheckError if the check cannot run."""
    pack = flashcard_packs.PACKS[slug]
    ok, bad = [], {}
    spare = list(pack["reserve"])

    def try_card(card):
        problems = check_card(card)
        if problems:
            bad[card[0]] = problems
        return not problems

    for card in pack["cards"]:
        if try_card(card):
            ok.append(card)
            continue
        for alt in pack["alternates"].get(card[0], []):
            if try_card(alt):
                ok.append(alt)
                print(f"- {card[0]}: Google disagreed, regenerated as '{alt[0]}'")
                break
    while len(ok) < len(pack["cards"]) and spare:   # fill gaps with spare cards that pass
        card = spare.pop(0)
        if try_card(card):
            ok.append(card)
            print(f"- spare card '{card[0]}' added")
    return ok, bad


# ---------- PDF ----------
def register_fonts() -> None:
    for name, path, kw in (("ZH", FONT_ZH, {"subfontIndex": 0}), ("Latin", FONT_LATIN, {}),
                           ("Latin-Bold", FONT_LATIN_BOLD, {})):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, path, **kw))


CARD_W = design.CONTENT_W / 2
CARD_H = 2.2 * inch


class CardGrid(Flowable):
    """Up to eight fold-over cards: front half on top, back half upside down below the fold."""
    def __init__(self, cards, theme):
        super().__init__()
        self.cards, self.th = cards, theme
        self.width, self.height = design.CONTENT_W, CARD_H * 4

    def draw(self):
        c, th = self.canv, self.th
        for i, card in enumerate(self.cards):
            col, row = i % 2, i // 2
            x, y = col * CARD_W, self.height - (row + 1) * CARD_H
            self._card(c, card, x, y, th)

    def _card(self, c, card, x, y, th):
        en, zh, py, ex_zh, ex_py, ex_en, icon = card
        w, h = CARD_W - 6, CARD_H - 6
        x, y = x + 3, y + 3
        half = h / 2
        c.saveState()
        c.setStrokeColor(th.primary)
        c.setLineWidth(0.8)
        c.setFillColor(colors.white)
        c.roundRect(x, y, w, h, 8, stroke=1, fill=1)
        # front (top half)
        c.setFillColor(th.tint)
        c.roundRect(x + 4, y + half + 2, w - 8, half - 6, 6, stroke=0, fill=1)
        design.draw_icon(c, icon, x + 26, y + half + half / 2, 15, th.accent, badge=colors.white)
        c.setFillColor(design.INK)
        size = 20
        while pdfmetrics.stringWidth(en, "Latin-Bold", size) > w - 70 and size > 10:
            size -= 1
        c.setFont("Latin-Bold", size)
        c.drawCentredString(x + 46 + (w - 54) / 2, y + half + half / 2 - 6, en)
        # fold line
        c.setDash(2, 3)
        c.setStrokeColor(design.MUTED)
        c.line(x, y + half, x + w, y + half)
        c.setDash()
        # back (bottom half, upside down so it reads upright once folded)
        c.translate(x + w / 2, y + half / 2 + 4)
        c.rotate(180)
        c.setFillColor(th.primary)
        c.setFont("ZH", 28 if len(zh) <= 3 else 22)
        c.drawCentredString(0, 14, zh)
        c.setFillColor(design.INK)
        c.setFont("Latin-Bold", 12)
        c.drawCentredString(0, 0, py)
        c.setFillColor(design.MUTED)
        c.setFont("ZH", 8.5)
        c.drawCentredString(0, -12, ex_zh)
        c.setFont("Latin", 7.5)
        c.drawCentredString(0, -22, ex_py)
        c.drawCentredString(0, -31, ex_en)
        c.restoreState()


def render(cards: list, path: Path, slug: str) -> None:
    register_fonts()
    TITLE, SUBTITLE, INTRO = pack_text(slug, len(cards))
    th = design.Theme(TITLE, SUBTITLE, INTRO)
    base = getSampleStyleSheet()
    intro = ParagraphStyle("In", parent=base["Normal"], fontSize=11.5, leading=17,
                           textColor=design.INK, spaceAfter=12)
    h2 = ParagraphStyle("H2", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=14,
                        textColor=th.primary, spaceBefore=14, spaceAfter=8)
    item = ParagraphStyle("I", parent=base["Normal"], fontSize=11, leading=15, textColor=design.INK)
    small = ParagraphStyle("D", parent=item, fontSize=8, leading=11, textColor=design.MUTED,
                           spaceBefore=14)
    doc = design.make_doc(path, TITLE, th, SUBTITLE, "PRINTABLE FLASHCARDS")
    story = [NextPageTemplate("later"), Paragraph(INTRO, intro), Spacer(1, 4),
             design.Pills([(str(len(cards)), "flashcards"), ("2", "languages"),
                           ("PDF", f"{th.paper}, print and cut")], th),
             KeepTogether([Paragraph("How to use it", h2),
                           design.Steps([("clipboard", "Print and cut", f"Print on {th.paper} paper, then cut along the solid lines."),
                                         ("check", "Fold", "Fold each card on the dotted line so the English is outside."),
                                         ("star", "Practise", "Say the word, flip, check the Chinese and Pinyin.")], th)]),
             Paragraph(DISCLAIMER, small)]
    for k in range(0, len(cards), 8):
        story += [PageBreak(), CardGrid(cards[k:k + 8], th)]
    doc.build(story)


# ---------- QA record and compliance audit ----------
def cards_hash(cards) -> str:
    import hashlib
    return hashlib.sha256(json.dumps([list(c) for c in cards], ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def pack_topic(slug: str) -> str:
    return f"Chinese-English flashcards: {flashcard_packs.PACKS[slug]['name']}"


def write_qa(slug: str, cards: list) -> Path:
    """The pack's .qa.json, like a calendar's: made by code from a word list, so the quality
    check is Google Translate agreement instead of a judge score. A previous audit is kept
    only if the cards are exactly the same; otherwise the pack must be audited again."""
    import qa
    path = OUT_DIR / f"chinese-english-flashcards-{slug}.qa.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    h = cards_hash(cards)
    report = {"status": "passed", "kind": "flashcards", "passed": True, "overall": None,
              "sensitive": qa.is_sensitive(pack_topic(slug)),
              "checks": {"google_translate_agrees": True, "cards": len(cards)},
              "cards_hash": h,
              "note": "Word list checked card by card against Google Translate (meaning and "
                      "Pinyin); disagreed cards were regenerated, never accepted by hand. "
                      "Compliance audit: qa.audit, run by .github/workflows/audit-flashcards.yml."}
    if old.get("audit") and old.get("cards_hash") == h:
        report["audit"] = old["audit"]
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def card_legal_problems(cards) -> list:
    """qa.LEGAL_MARKERS over every English text on every card (stricter than products)."""
    import qa
    out = []
    for c in cards:
        for t in (c[0], c[5]):
            for rx in qa.LEGAL_MARKERS:
                m = rx.search(t)
                if m:
                    out.append(f"legal or regulatory claim '{m.group(0)}': {t}")
    return out


def audit_packs() -> int:
    """Run the unchanged compliance audit (qa.audit) on every pack that lacks a current one.
    Verdict only: a failed pack is fixed by changing its cards, then audited again.
    Needs GEMINI_API_KEY. Returns the number of audit errors (0 = all ran)."""
    import qa
    errors = 0
    for prod_path in sorted(OUT_DIR.glob("chinese-english-flashcards-*.json")):
        if prod_path.name.endswith(".qa.json"):
            continue
        product = json.loads(prod_path.read_text(encoding="utf-8"))
        slug, cards = product["pack"], [tuple(c) for c in product["cards"]]
        qa_path = OUT_DIR / f"chinese-english-flashcards-{slug}.qa.json"
        report = json.loads(qa_path.read_text(encoding="utf-8")) if qa_path.exists() else {}
        if report.get("cards_hash") != cards_hash(cards):
            write_qa(slug, cards)
            report = json.loads(qa_path.read_text(encoding="utf-8"))
        old = report.get("audit")
        if old and old.get("version") == qa.AUDIT_VERSION:
            print(f"[{slug}] audit already {'PASSED' if old['passed'] else 'FAILED'}, skipped")
            continue
        try:
            a = qa.audit(product, pack_topic(slug))
        except Exception as exc:     # fail closed: no audit block is written
            print(f"[{slug}] AUDIT ERROR (will retry): {exc}")
            errors += 1
            continue
        legal = card_legal_problems(cards)
        if legal:
            a["passed"] = False
            a["problems"] += legal
        report["audit"] = {**a, "revised": False, "date": time.strftime("%Y-%m-%d")}
        qa_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[{slug}] AUDIT {'PASSED' if a['passed'] else 'FAILED'}"
              + ("" if a["passed"] else " | " + "; ".join(a["problems"][:5])))
    return errors


COVER_W, COVER_H = 1280, 720


def make_cover(cards: list, slug: str, out: Path) -> None:
    """Landscape 1280x720 store cover: title, facts and two real cards."""
    import shutil
    import subprocess
    import tempfile
    from reportlab.pdfgen import canvas
    register_fonts()
    title, subtitle, intro = pack_text(slug, len(cards))
    th = design.Theme(title, subtitle, intro)
    exe = shutil.which("pdftoppm")
    if not exe:
        raise RuntimeError("pdftoppm not found")
    with tempfile.TemporaryDirectory() as tmp:
        sheet = Path(tmp) / "cover.pdf"
        c = canvas.Canvas(str(sheet), pagesize=(COVER_W, COVER_H))
        design._cover_background(c, th, title)
        x, w = 72, 560
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 17)
        c.drawString(x, 640, "PRINTABLE FLASHCARDS")
        size = 56
        while size > 28:
            lines = simpleSplit(design.plain(title), "Helvetica-Bold", size, w)
            if len(lines) <= 4:
                break
            size -= 4
        y = 640 - 38 - size * 0.8
        c.setFont("Helvetica-Bold", size)
        for line in lines:
            c.drawString(x, y, line)
            y -= size * 1.12
        y = 150
        for text in (f"Print it ({th.paper} PDF)", "Pinyin with tone marks", f"{len(cards)} fold-over cards")[:3]:
            design.draw_icon(c, "check", x + 17, y + 9, 17, th.primary, badge=colors.white)
            c.setFillColor(colors.white)
            c.setFont("Helvetica-Bold", 22)
            c.drawString(x + 46, y + 1, text)
            y += 44
        # one card shown as two upright sides: front on top, back below
        en, zh, py, ex_zh, ex_py, ex_en, icon = cards[0]
        pw, ph = 470, 190
        px, py0 = 740, 440
        for label, top in (("FRONT", py0 + 100), ("BACK", py0 - 130)):
            c.saveState()
            c.setFillColor(colors.black)
            c.setFillAlpha(0.12)
            c.roundRect(px + 6, top - ph - 6, pw, ph, 14, stroke=0, fill=1)
            c.restoreState()
            c.setFillColor(colors.white)
            c.roundRect(px, top - ph, pw, ph, 14, stroke=0, fill=1)
            c.setFillColor(th.accent)
            c.setFont("Helvetica-Bold", 14)
            c.drawString(px + 20, top - 30, label)
        design.draw_icon(c, icon, px + 60, py0 + 100 - ph / 2, 30, th.accent, badge=th.tint)
        c.setFillColor(design.INK)
        c.setFont("Latin-Bold", 46)
        c.drawCentredString(px + pw / 2 + 30, py0 + 100 - ph / 2 - 14, en)
        bt = py0 - 130
        c.setFillColor(th.primary)
        c.setFont("ZH", 56)
        c.drawCentredString(px + pw / 2, bt - 78, zh)
        c.setFillColor(design.INK)
        c.setFont("Latin-Bold", 24)
        c.drawCentredString(px + pw / 2, bt - 112, py)
        c.setFillColor(design.MUTED)
        c.setFont("ZH", 16)
        c.drawCentredString(px + pw / 2, bt - 142, ex_zh)
        c.setFont("Latin", 13)
        c.drawCentredString(px + pw / 2, bt - 162, ex_en)
        c.showPage()
        c.save()
        base = str(out.with_suffix("")) if out.suffix == ".png" else str(out)
        subprocess.run([exe, "-png", "-r", "72", "-f", "1", "-l", "1", "-singlefile",
                        str(sheet), base], check=True, capture_output=True, timeout=120)


def main() -> int:
    args = sys.argv[1:]
    mode = args[0] if args else "verify"
    if mode == "audit":
        return 1 if audit_packs() else 0
    slugs = args[1:] or list(flashcard_packs.PACKS)
    code = 0
    for slug in slugs:
        try:
            ok, bad = verify(slug)
        except CheckError as exc:
            print(f"CHECK FAILED, nothing built: {exc}")
            return 1
        total = len(flashcard_packs.PACKS[slug]["cards"])
        print(f"[{slug}] {len(ok)} of {total} cards agree with Google Translate")
        for name, problems in bad.items():
            print(f"  - dropped/regenerated {name}: " + "; ".join(problems))
        problems = pack_problems(ok)
        if mode == "build" and problems:
            print(f"[{slug}] NOT BUILT: " + "; ".join(problems))
            code = 1
            continue
        if mode == "build":
            OUT_DIR.mkdir(exist_ok=True)
            path = OUT_DIR / f"chinese-english-flashcards-{slug}.pdf"
            render(ok, path, slug)
            make_cover(ok, slug, path.with_suffix(".cover.png"))
            path.with_suffix(".json").write_text(json.dumps(
                {"type": "flashcards", "pack": slug, "cards": [list(x) for x in ok],
                 "checked_with": "google-translate", "built": time.strftime("%Y-%m-%d")},
                ensure_ascii=False, indent=1), encoding="utf-8")
            write_qa(slug, ok)
            print("wrote", path)
    return code


if __name__ == "__main__":
    sys.exit(main())
