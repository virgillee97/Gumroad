"""Promo assets for published flashcard packs: Pinterest pins and short vertical videos.

Run in a Claude session (needs pdftoppm and ffmpeg, like the cover step needs pdftoppm);
not part of the weekly run. Frames are drawn with ReportLab, so no new Python dependency.
The videos are silent with on-screen text: add music from the app's own library when posting.

Usage: python promo.py <slug> [<slug> ...]   -> promo/<slug>.pin.png, promo/<slug>.short.mp4
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas

import design
import flashcards

OUT = Path(__file__).parent / "promo"
STORE = "easyplanner9527.gumroad.com"

# slug -> (hook line, five English words shown in the video, Gumroad permalink)
PROMO = {
    "housing-and-moving": ("5 Chinese words every renter needs",
                           ["landlord", "deposit", "lease", "heater", "neighbor"], "aqjwt"),
    "kitchen-and-food": ("5 Chinese words for your kitchen",
                         ["chopsticks", "tea", "rice", "breakfast", "hungry"], "fismh"),
}


def _load(slug):
    d = json.loads((flashcards.OUT_DIR / f"chinese-english-flashcards-{slug}.json").read_text(encoding="utf-8"))
    cards = [tuple(c) for c in d["cards"]]
    title, subtitle, intro = flashcards.pack_text(slug, len(cards))
    return cards, title, design.Theme(title, subtitle, intro)


def _fit(text, font, size, width, floor=12):
    while pdfmetrics.stringWidth(text, font, size) > width and size > floor:
        size -= 1
    return size


def _wrap_centered(c, text, font, size, cx, y, width, lead=1.15):
    for line in simpleSplit(text, font, size, width):
        c.drawCentredString(cx, y, line)
        y -= size * lead
    return y


def _bg(c, th, W, H):
    c.setFillColor(th.primary)
    c.rect(0, 0, W, H, stroke=0, fill=1)
    c.saveState()
    c.setFillColor(colors.white)
    c.setFillAlpha(0.07)
    for cx, cy, r in ((W * 0.95, H * 0.92, W * 0.42), (W * 0.02, H * 0.08, W * 0.3)):
        c.circle(cx, cy, r, stroke=0, fill=1)
    c.restoreState()
    c.setFillColor(th.accent)
    c.rect(0, 0, W, H * 0.012, stroke=0, fill=1)


def _side(c, x, y, w, h, th, card, back, scale=1.0):
    """One upright side of a card. Front: icon and English. Back: hanzi, pinyin, sentence."""
    en, zh, py, ex_zh, ex_py, ex_en, icon = card
    c.saveState()
    c.setFillColor(colors.black)
    c.setFillAlpha(0.14)
    c.roundRect(x + 8 * scale, y - 8 * scale, w, h, 18 * scale, stroke=0, fill=1)
    c.restoreState()
    c.setFillColor(colors.white)
    c.roundRect(x, y, w, h, 18 * scale, stroke=0, fill=1)
    cx = x + w / 2
    if not back:
        design.draw_icon(c, icon, cx, y + h * 0.66, 34 * scale, th.accent, badge=th.tint)
        c.setFillColor(design.INK)
        s = _fit(en, "Latin-Bold", 64 * scale, w - 40 * scale)
        c.setFont("Latin-Bold", s)
        c.drawCentredString(cx, y + h * 0.26, en)
    else:
        c.setFillColor(th.primary)
        c.setFont("ZH", 92 * scale)
        c.drawCentredString(cx, y + h * 0.56, zh)
        c.setFillColor(design.INK)
        c.setFont("Latin-Bold", 40 * scale)
        c.drawCentredString(cx, y + h * 0.38, py)
        c.setFillColor(design.MUTED)
        c.setFont("ZH", _fit(ex_zh, "ZH", 26 * scale, w - 40 * scale))
        c.drawCentredString(cx, y + h * 0.22, ex_zh)
        c.setFont("Latin", _fit(ex_en, "Latin", 22 * scale, w - 40 * scale))
        c.drawCentredString(cx, y + h * 0.11, ex_en)


def _render_png(draw, W, H, out: Path, pages=1):
    """Draw pages into a PDF and convert to PNG(s) at 72 dpi (1 point = 1 pixel)."""
    exe = shutil.which("pdftoppm")
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "f.pdf"
        c = canvas.Canvas(str(pdf), pagesize=(W, H))
        draw(c)
        c.save()
        subprocess.run([exe, "-png", "-r", "72", str(pdf), str(out)], check=True,
                       capture_output=True, timeout=300)


def make_pin(slug):
    """1000 x 1500 Pinterest pin: hook, two cards (front and back), call to action."""
    cards, title, th = _load(slug)
    hook, words, _ = PROMO[slug]
    W, H = 1000, 1500
    sample = [c for c in cards if c[0] in words][:2]

    def draw(c):
        _bg(c, th, W, H)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 30)
        c.drawCentredString(W / 2, H - 110, "PRINTABLE FLASHCARDS")
        c.setFont("Helvetica-Bold", 74)
        _wrap_centered(c, f"{len(cards)} Chinese words: {flashcards.flashcard_packs.PACKS[slug]['name']}",
                       "Helvetica-Bold", 74, W / 2, H - 220, W - 140)
        y = H - 410
        for card in sample:
            _side(c, 70, y - 260, 410, 260, th, card, back=False, scale=0.8)
            _side(c, 520, y - 260, 410, 260, th, card, back=True, scale=0.8)
            y -= 320
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 38)
        c.drawCentredString(W / 2, 250, "English  |  Chinese  |  Pinyin with tones")
        c.setFont("Helvetica", 34)
        c.drawCentredString(W / 2, 190, "Print, cut, fold, learn")
        c.setFillColor(th.accent)
        c.roundRect(W / 2 - 300, 70, 600, 80, 40, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 34)
        c.drawCentredString(W / 2, 98, "Get the PDF on Gumroad")
        c.showPage()

    OUT.mkdir(exist_ok=True)
    base = OUT / f"{slug}.pin"
    _render_png(draw, W, H, base)
    Path(f"{base}-1.png").rename(f"{base}.png")
    return Path(f"{base}.png")


def make_short(slug):
    """About 20 s, 1080 x 1920, silent: hook, then each word front -> back, then end card."""
    cards, title, th = _load(slug)
    hook, words, _ = PROMO[slug]
    picked = [next(c for c in cards if c[0] == w) for w in words]
    W, H = 1080, 1920
    scenes = []          # (draw function, seconds)

    def hook_page(c):
        _bg(c, th, W, H)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 96)
        _wrap_centered(c, hook, "Helvetica-Bold", 96, W / 2, H * 0.62, W - 160)
        c.setFont("Helvetica", 44)
        c.drawCentredString(W / 2, H * 0.3, "Say it before you flip")
    scenes.append((hook_page, 2.5))

    for i, card in enumerate(picked, 1):
        for back, secs in ((False, 1.6), (True, 2.2)):
            def page(c, card=card, back=back, i=i):
                _bg(c, th, W, H)
                c.setFillColor(colors.white)
                c.setFont("Helvetica-Bold", 44)
                c.drawCentredString(W / 2, H - 260, f"{i} / {len(picked)}")
                _side(c, 90, H / 2 - 330, W - 180, 660, th, card, back=back, scale=1.6)
                c.setFillColor(colors.white)
                c.setFont("Helvetica", 40)
                c.drawCentredString(W / 2, 330, "Chinese" if back else "English")
            scenes.append((page, secs))

    def end_page(c):
        _bg(c, th, W, H)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 84)
        y = _wrap_centered(c, f"{len(cards)} printable flashcards", "Helvetica-Bold", 84, W / 2, H * 0.64, W - 160)
        c.setFont("Helvetica", 48)
        c.drawCentredString(W / 2, y - 40, flashcards.flashcard_packs.PACKS[slug]["name"])
        c.setFillColor(th.accent)
        c.roundRect(W / 2 - 330, H * 0.3, 660, 110, 55, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 50)
        c.drawCentredString(W / 2, H * 0.3 + 38, "Link in bio")
    scenes.append((end_page, 3.0))

    OUT.mkdir(exist_ok=True)
    out = OUT / f"{slug}.short.mp4"
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "s"

        def draw_all(c):
            for fn, _ in scenes:
                fn(c)
                c.showPage()
        _render_png(draw_all, W, H, base)
        frames = sorted(Path(tmp).glob("s-*.png"), key=lambda p: int(p.stem.split("-")[-1]))
        lst = Path(tmp) / "list.txt"
        lines = []
        for f, (_, secs) in zip(frames, scenes):
            lines += [f"file '{f}'", f"duration {secs}"]
        lines.append(f"file '{frames[-1]}'")   # concat demuxer needs the last file twice
        lst.write_text("\n".join(lines))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                        "-i", str(lst), "-vf", "fps=30,format=yuv420p", "-c:v", "libx264",
                        "-preset", "medium", "-crf", "23", "-movflags", "+faststart", str(out)],
                       check=True, timeout=600)
    return out


if __name__ == "__main__":
    flashcards.register_fonts()
    for slug in sys.argv[1:] or list(PROMO):
        print(make_pin(slug), make_short(slug))
