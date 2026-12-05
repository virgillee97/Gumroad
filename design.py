"""Look of the PDFs: colour themes, vector icons, cover hero and page furniture.

Everything is drawn with ReportLab, so there are no image files, no downloads and no
new dependencies. The theme and the icons are picked from the words in the title and the
section headings, so the same product always renders the same way.
"""
import math
import random
import re

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.units import inch
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import BaseDocTemplate, Flowable, Frame, PageTemplate

CONTENT_W = letter[0] - 2 * 0.9 * inch   # the same text width on every paper size
HERO_H = 3.9 * inch
MUTED = colors.HexColor("#5B6B66")
INK = colors.HexColor("#26312E")

# name -> (title/subtitle keywords, primary, accent, tint, hero icon). First match wins.
THEMES = [
    ("calendar", ("calendar", "monthly planner", "year planner"), "#2B3A67", "#F2B134", "#EEF1F8", "calendar"),
    ("winter", ("winter", "snow", "cold", "freez", "storm"), "#1F4E79", "#4FA3D1", "#EAF3FA", "snowflake"),
    ("money", ("budget", "money", "saving", "income", "financ"), "#0F6B73", "#35B6B6", "#E3F4F4", "coin"),
    ("pet", ("puppy", "pet", "dog", "kitten", "cat "), "#6F4A99", "#B98AD8", "#F3EAF9", "heart"),
    ("travel", ("road trip", "travel", "trip", "vacation", "packing"), "#8A3B45", "#E58F8F", "#FBECEC", "car"),
    ("moving", ("mov", "relocat", "apartment", "renter", "lease", "tenant"), "#B5541C", "#F2A541", "#FDF1E3", "box"),
    ("home", (), "#2F5D50", "#6BBF9A", "#E8F4EE", "sparkle"),
]

# icon -> heading keywords (matched at the start of a word). Order is the priority.
ICON_WORDS = [
    ("drop", ("pipe", "water", "plumb", "faucet", "leak", "flood", "sink")),
    ("flame", ("heat", "radiat", "thermostat", "furnace", "fire")),
    ("window", ("draft", "window", "door", "seal", "insulat")),
    ("wind", ("ventilat", "condens", "mold", "air", "humid", "moist")),
    ("bolt", ("power", "electric", "utilit", "outage", "energy", "internet")),
    ("leaf", ("balcon", "patio", "outdoor", "garden", "exterior", "yard", "plant")),
    ("bell", ("emergenc", "safety", "prepar", "alert", "warn")),
    ("snowflake", ("snow", "ice", "winter", "cold", "freez", "storm")),
    ("envelope", ("address", "mail", "post", "forward", "letter")),
    ("heart", ("health", "medical", "wellness", "pet", "puppy", "care")),
    ("car", ("driv", "vehicle", "car", "licen", "road", "transport", "parking")),
    ("box", ("pack", "box", "move", "moving", "unpack", "storage", "load")),
    ("coin", ("financ", "bank", "budget", "money", "cost", "pay", "income", "saving", "deposit")),
    ("key", ("key", "lock", "landlord", "lease", "tenan", "access")),
    ("phone", ("phone", "contact", "communic", "call")),
    ("calendar", ("schedule", "date", "week", "month", "plan", "timeline", "calendar")),
    ("pin", ("local", "communit", "municipal", "neighbo", "location", "city", "area", "map")),
    ("sparkle", ("clean", "tidy", "declutter", "organi", "wash", "laundry", "kitchen")),
    ("clipboard", ("document", "paperwork", "record", "photo", "inspect", "condition", "form", "final")),
]
FALLBACK_ICONS = ["clipboard", "star", "sparkle", "pin", "bell", "calendar", "check"]


def plain(text) -> str:
    """Text for canvas drawing: only characters the built-in fonts can draw."""
    return str(text).encode("cp1252", "ignore").decode("cp1252")


def fit_text(text: str, font: str, size: float, width: float) -> str:
    """The text cut with '...' if it is wider than width."""
    text = plain(text)
    if stringWidth(text, font, size) <= width:
        return text
    while text and stringWidth(text + "...", font, size) > width:
        text = text[:-1]
    return text.rstrip() + "..."


LETTER_PLACES = re.compile(r"\b(canad\w*|united states|usa|u\.s\.a?|american?|mexic\w*|toronto|vancouver|"
                          r"montreal|calgary|ottawa|new york|los angeles|chicago|seattle|texas|california)\b",
                          re.I)
A4_PLACES = re.compile(
    r"\b(uk|u\.k\.|united kingdom|britain|british|england|scotland|wales|ireland|irish|australia\w*|"
    r"new zealand|europe\w*|eu|germany|german|france|french|spain|spanish|italy|italian|"
    r"netherlands|dutch|sweden|swedish|norway|denmark|finland|poland|portugal|india|indian|singapore|"
    r"japan\w*|south africa\w*|uae|dubai|hong kong|malaysia\w*|"
    r"london|dublin|edinburgh|manchester|glasgow|sydney|melbourne|brisbane|perth|auckland|wellington|"
    r"berlin|amsterdam|paris|madrid|barcelona|lisbon|rome|milan|stockholm|oslo|copenhagen|helsinki|"
    r"warsaw|mumbai|delhi|bangalore|tokyo|cape town|johannesburg)\b", re.I)


def paper_for(*texts) -> tuple:
    """(page size, name): A4 when the text names a place that prints on A4, else US Letter."""
    text = " ".join(str(t) for t in texts)
    if re.search(r"\bA4\b", text):
        return A4, "A4"
    if re.search(r"\bUS Letter\b", text, re.I):
        return letter, "US Letter"
    if not LETTER_PLACES.search(text) and A4_PLACES.search(text):
        return A4, "A4"
    return letter, "US Letter"


def product_paper(product: dict) -> str:
    """Paper name for a product dict; the PDF and the listing both use this."""
    return paper_for(product.get("title", ""), product.get("subtitle", ""),
                     product.get("intro", ""))[1]


class Theme:
    def __init__(self, title: str, subtitle: str = "", intro: str = ""):
        text = f"{title} {subtitle}".lower()
        row = next((t for t in THEMES if any(k in text for k in t[1])), THEMES[-1])
        self.name = row[0]
        self.primary, self.accent, self.tint = (colors.HexColor(x) for x in row[2:5])
        self.hero_icon = row[5]
        self.page, self.paper = paper_for(title, subtitle, intro)
        self.W, self.H = self.page
        self.margin = (self.W - CONTENT_W) / 2


def pick_icons(headings: list) -> list:
    """One icon per heading from its words, avoiding repeats where possible."""
    used, out = set(), []
    for i, head in enumerate(headings):
        low = head.lower()
        options = [name for name, words in ICON_WORDS
                   if re.search(r"\b(?:%s)" % "|".join(words), low)]
        choice = next((o for o in options if o not in used), None)
        if choice is None:
            choice = next((f for f in FALLBACK_ICONS if f not in used),
                          FALLBACK_ICONS[i % len(FALLBACK_ICONS)])
        used.add(choice)
        out.append(choice)
    return out


# ---------- vector icons (drawn in a 20 x 20 box centred on 0,0; glyph spans about +-6) ----------
def _ink(c, fg, width=1.7):
    c.setFillColor(fg)
    c.setStrokeColor(fg)
    c.setLineWidth(width)
    c.setLineCap(1)
    c.setLineJoin(1)


def _poly(c, pts, fill=1, stroke=0):
    p = c.beginPath()
    p.moveTo(*pts[0])
    for pt in pts[1:]:
        p.lineTo(*pt)
    p.close()
    c.drawPath(p, fill=fill, stroke=stroke)


def _path(c, start, curves, fill=1, stroke=0):
    p = c.beginPath()
    p.moveTo(*start)
    for seg in curves:
        p.curveTo(*seg)
    p.close()
    c.drawPath(p, fill=fill, stroke=stroke)


def g_check(c, fg, bg):
    _ink(c, fg, 2.2)
    p = c.beginPath()
    p.moveTo(-5, 0)
    p.lineTo(-1.6, -3.6)
    p.lineTo(5, 4)
    c.drawPath(p, fill=0, stroke=1)


def g_snowflake(c, fg, bg):
    _ink(c, fg, 1.3)
    for k in range(6):
        a = math.radians(60 * k)
        dx, dy = math.cos(a), math.sin(a)
        c.line(0, 0, 6.2 * dx, 6.2 * dy)
        bx, by = 3.8 * dx, 3.8 * dy
        for s in (-1, 1):
            b = a + s * math.radians(50)
            c.line(bx, by, bx + 2.2 * math.cos(b), by + 2.2 * math.sin(b))


def g_house(c, fg, bg):
    _ink(c, fg)
    _poly(c, [(-6.2, 0.2), (0, 6.2), (6.2, 0.2)])
    c.rect(-4.3, -5.5, 8.6, 6, stroke=0, fill=1)
    c.setFillColor(bg)
    c.rect(-1.2, -5.5, 2.4, 3.8, stroke=0, fill=1)


def g_box(c, fg, bg):
    _ink(c, fg)
    c.roundRect(-5, -6, 10, 7.6, 0.8, stroke=0, fill=1)
    c.roundRect(-6.4, 2.6, 12.8, 3.4, 0.8, stroke=0, fill=1)
    c.setFillColor(bg)
    c.roundRect(-2.2, -2.6, 4.4, 1.8, 0.6, stroke=0, fill=1)


def g_flame(c, fg, bg):
    _ink(c, fg)
    _path(c, (0, 6.3), [(1, 3, 4.6, 1.6, 4.2, -2), (4, -4.6, 2, -6.2, 0, -6.2),
                        (-2, -6.2, -4.2, -4.6, -4.2, -2), (-4.2, 0.2, -2.2, 1, -1.6, 3.6),
                        (-0.9, 2.6, -0.3, 4.2, 0, 6.3)])
    c.setFillColor(bg)
    _path(c, (0, -0.8), [(1.4, -2, 2, -3, 1.6, -4), (1.2, -4.9, 0.6, -5.2, 0, -5.2),
                         (-0.6, -5.2, -1.6, -4.7, -1.6, -3.7), (-1.6, -2.4, -0.4, -2, 0, -0.8)])


def g_window(c, fg, bg):
    _ink(c, fg, 1.7)
    c.roundRect(-5, -5, 10, 10, 1, stroke=1, fill=0)
    c.line(0, -5, 0, 5)
    c.line(-5, 0, 5, 0)


def g_drop(c, fg, bg):
    _ink(c, fg)
    _path(c, (0, 6.3), [(1, 3, 4.5, 0.6, 4.5, -2), (4.5, -4.5, 2.6, -6.1, 0, -6.1),
                        (-2.6, -6.1, -4.5, -4.5, -4.5, -2), (-4.5, 0.6, -1, 3, 0, 6.3)])


def g_wind(c, fg, bg):
    _ink(c, fg, 1.6)
    for y, x_end, curl, up in ((3, 2, 5.6, 1), (0, 5.5, 0, 0), (-3, 0.5, 3.6, -1)):
        p = c.beginPath()
        p.moveTo(-6, y)
        p.lineTo(x_end, y)
        if curl:
            p.curveTo(x_end + 3, y, x_end + 3, y + 3.4 * up, x_end + 0.4, y + 3.4 * up)
        c.drawPath(p, fill=0, stroke=1)


def g_bell(c, fg, bg):
    _ink(c, fg)
    _path(c, (-5.2, -3), [(-3.6, -2, -3.6, 0.6, -3.1, 2.6), (-2.4, 5, -1.1, 6, 0, 6),
                          (1.1, 6, 2.4, 5, 3.1, 2.6), (3.6, 0.6, 3.6, -2, 5.2, -3)])
    c.circle(0, -4.9, 1.3, stroke=0, fill=1)


def g_bolt(c, fg, bg):
    _ink(c, fg)
    _poly(c, [(1.2, 6.3), (-4.2, -0.6), (-0.6, -0.6), (-1.6, -6.3), (4.2, 1.2), (0.6, 1.2)])


def g_envelope(c, fg, bg):
    _ink(c, fg, 1.6)
    c.roundRect(-6, -4.2, 12, 8.4, 1, stroke=1, fill=0)
    p = c.beginPath()
    p.moveTo(-6, 4.2)
    p.lineTo(0, -0.6)
    p.lineTo(6, 4.2)
    c.drawPath(p, fill=0, stroke=1)


def g_heart(c, fg, bg):
    _ink(c, fg)
    _path(c, (0, -5.6), [(-8, 0.2, -5.2, 6.2, 0, 2.6), (5.2, 6.2, 8, 0.2, 0, -5.6)])


def g_car(c, fg, bg):
    _ink(c, fg)
    c.roundRect(-6.2, -2.6, 12.4, 4.6, 1.2, stroke=0, fill=1)
    _poly(c, [(-3.6, 1.8), (-2, 5.2), (2.6, 5.2), (4.2, 1.8)])
    for x in (-3.6, 3.6):
        c.setFillColor(bg)
        c.circle(x, -2.8, 2.3, stroke=0, fill=1)
        c.setFillColor(fg)
        c.circle(x, -2.8, 1.5, stroke=0, fill=1)


def g_clipboard(c, fg, bg):
    _ink(c, fg, 1.5)
    c.roundRect(-4.6, -6, 9.2, 11.6, 1, stroke=1, fill=0)
    c.roundRect(-2.2, 4, 4.4, 2.6, 0.8, stroke=0, fill=1)
    for y, x2 in ((1.4, 2.6), (-1.2, 2.6), (-3.8, 0.8)):
        c.line(-2.6, y, x2, y)


def g_phone(c, fg, bg):
    _ink(c, fg, 1.6)
    c.roundRect(-3.4, -6, 6.8, 12, 1.4, stroke=1, fill=0)
    c.line(-1, -4.2, 1, -4.2)


def g_key(c, fg, bg):
    _ink(c, fg, 1.7)
    c.circle(-3, 0, 3, stroke=1, fill=0)
    c.line(0, 0, 6.2, 0)
    c.line(4.2, 0, 4.2, -2.6)
    c.line(6.2, 0, 6.2, -2.6)


def g_pin(c, fg, bg):
    _ink(c, fg)
    c.circle(0, 2, 4, stroke=0, fill=1)
    _poly(c, [(-3.5, 0.2), (3.5, 0.2), (0, -6.2)])
    c.setFillColor(bg)
    c.circle(0, 2, 1.6, stroke=0, fill=1)


def g_coin(c, fg, bg):
    _ink(c, fg)
    c.circle(0, 0, 6, stroke=0, fill=1)
    c.setFillColor(bg)
    c.setFont("Helvetica-Bold", 9)
    c.drawCentredString(0, -3.1, "$")


def g_sparkle(c, fg, bg):
    _ink(c, fg)
    _poly(c, [(-0.8, 6.2), (0.9, 1.4), (5.6, -0.2), (0.9, -1.8), (-0.8, -6.2),
              (-2.5, -1.8), (-6.2, -0.2), (-2.5, 1.4)])
    _poly(c, [(4.6, 6.2), (5.3, 4.6), (6.4, 4.2), (5.3, 3.8), (4.6, 2.4),
              (3.9, 3.8), (2.8, 4.2), (3.9, 4.6)])


def g_star(c, fg, bg):
    _ink(c, fg)
    pts = []
    for k in range(10):
        a = math.radians(90 + 36 * k)
        r = 6.3 if k % 2 == 0 else 2.6
        pts.append((r * math.cos(a), r * math.sin(a)))
    _poly(c, pts)


def g_leaf(c, fg, bg):
    _ink(c, fg)
    _path(c, (-5, -5), [(-5.4, 3, 0, 6.2, 5.2, 5.6), (5.8, 0, 2.4, -5.2, -5, -5)])
    c.setStrokeColor(bg)
    c.setLineWidth(1.1)
    c.line(-4, -4.4, 2.2, 2.4)


def g_calendar(c, fg, bg):
    _ink(c, fg, 1.5)
    c.roundRect(-5.5, -5.5, 11, 10.5, 1.2, stroke=1, fill=0)
    c.rect(-5.5, 2, 11, 3, stroke=0, fill=1)
    c.line(-2.5, 4.2, -2.5, 6.4)
    c.line(2.5, 4.2, 2.5, 6.4)
    for x in (-2.8, 0, 2.8):
        for y in (-0.6, -3.2):
            c.circle(x, y, 0.55, stroke=0, fill=1)


GLYPHS = {n[2:]: f for n, f in globals().items() if n.startswith("g_")}


def draw_icon(c, name, cx, cy, r, fg, badge=None, alpha=1.0):
    """Icon of radius r at cx, cy; a filled circle behind it when badge is given."""
    c.saveState()
    if alpha < 1:
        c.setFillAlpha(alpha)
        c.setStrokeAlpha(alpha)
    if badge is not None:
        c.setFillColor(badge)
        c.circle(cx, cy, r, stroke=0, fill=1)
    c.translate(cx, cy)
    c.scale(r / 10.0, r / 10.0)
    GLYPHS.get(name, g_check)(c, fg, badge if badge is not None else colors.white)
    c.restoreState()


# ---------- page furniture ----------
def draw_hero(c, title, subtitle, theme, label="PRINTABLE CHECKLIST"):
    W, H, MARGIN = theme.W, theme.H, theme.margin
    top = H - HERO_H
    c.saveState()
    c.setFillColor(theme.primary)
    c.rect(0, top, W, HERO_H, stroke=0, fill=1)
    rng = random.Random(title)
    c.setFillColor(colors.white)
    c.setFillAlpha(0.07)
    for cx, cy, r in ((W - 0.6 * inch, H - 0.5 * inch, 2.3 * inch), (0.4 * inch, top + 0.2 * inch, 1.5 * inch),
                      (W * 0.55, H - 0.2 * inch, 1.1 * inch)):
        c.circle(cx, cy, r, stroke=0, fill=1)
    c.restoreState()
    # scattered small copies of the hero icon, kept to the right of the text
    text_w = W - 2 * MARGIN - 2.7 * inch
    for _ in range(14):
        x = rng.uniform(MARGIN + text_w + 0.3 * inch, W - 0.25 * inch)
        y = rng.uniform(top + 0.95 * inch, H - 0.25 * inch)
        if math.hypot(x - (W - 2.0 * inch), y - (H - 1.95 * inch)) < 1.5 * inch:
            continue
        draw_icon(c, theme.hero_icon, x, y, rng.uniform(7, 15), colors.white, alpha=0.22)
    # big badge
    bx, by = W - 2.0 * inch, H - 1.95 * inch
    c.saveState()
    c.setFillColor(colors.white)
    c.setFillAlpha(0.16)
    c.circle(bx, by, 1.3 * inch, stroke=0, fill=1)
    c.restoreState()
    c.setFillColor(colors.white)
    c.circle(bx, by, 1.0 * inch, stroke=0, fill=1)
    draw_icon(c, theme.hero_icon, bx, by, 0.78 * inch, theme.primary, alpha=1.0)
    # waves at the bottom edge
    for color, alpha, lift, bottom in ((theme.accent, 0.55, 22, top), (colors.white, 1.0, 0, top - 2)):
        c.saveState()
        c.setFillColor(color)
        c.setFillAlpha(alpha)
        p = c.beginPath()
        p.moveTo(0, top + 16 + lift)
        p.curveTo(W * 0.3, top + 40 + lift, W * 0.62, top - 8 + lift, W, top + 20 + lift)
        p.lineTo(W, bottom)
        p.lineTo(0, bottom)
        p.close()
        c.drawPath(p, fill=1, stroke=0)
        c.restoreState()
    # text
    c.setFillColor(colors.white)
    c.saveState()
    t = c.beginText(MARGIN, H - 0.7 * inch)
    t.setFont("Helvetica-Bold", 9.5)
    t.setCharSpace(2.2)
    t.setFillColor(colors.white)
    t.textLine(label)
    c.drawText(t)
    c.restoreState()
    room = HERO_H - 1.05 * inch - 0.88 * inch      # from under the label down to the wave
    sub_size = 12.5
    sub_lines = simpleSplit(plain(subtitle), "Helvetica", sub_size, text_w)[:3]
    for size in range(32, 13, -2):
        lines = simpleSplit(plain(title), "Helvetica-Bold", size, text_w)
        if len(lines) <= (3 if size > 18 else 5) and \
                len(lines) * size * 1.12 + 10 + len(sub_lines) * sub_size * 1.35 <= room:
            break
    y = H - 1.05 * inch - size * 0.8
    c.setFont("Helvetica-Bold", size)
    for line in lines:
        c.drawString(MARGIN, y, line)
        y -= size * 1.12
    y -= 10
    c.setFillColor(colors.HexColor("#F2F6F5"))
    c.setFont("Helvetica", sub_size)
    whole = simpleSplit(plain(subtitle), "Helvetica", sub_size, text_w)
    for i, line in enumerate(sub_lines):
        if i == len(sub_lines) - 1 and len(whole) > len(sub_lines):
            line = fit_text(line + " ...", "Helvetica", sub_size, text_w)
        c.drawString(MARGIN, y, line)
        y -= sub_size * 1.35


def draw_page_furniture(c, doc, title, theme):
    W, H, MARGIN = theme.W, theme.H, theme.margin
    c.saveState()
    c.setFillColor(theme.primary)
    c.rect(0, H - 0.34 * inch, W, 0.34 * inch, stroke=0, fill=1)
    c.setFillColor(theme.accent)
    c.rect(0, H - 0.38 * inch, W, 0.04 * inch, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(MARGIN, H - 0.23 * inch, fit_text(title, "Helvetica-Bold", 8.5, CONTENT_W))
    footer(c, doc, title, theme)
    c.restoreState()


def footer(c, doc, title, theme):
    W, MARGIN = theme.W, theme.margin
    c.saveState()
    c.setStrokeColor(theme.tint)
    c.setLineWidth(1.2)
    c.line(MARGIN, 0.72 * inch, W - MARGIN, 0.72 * inch)
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 8)
    c.drawString(MARGIN, 0.5 * inch, fit_text(title, "Helvetica", 8, CONTENT_W - 40))
    c.setFillColor(theme.primary)
    c.circle(W - MARGIN - 8, 0.54 * inch, 9, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 8)
    c.drawCentredString(W - MARGIN - 8, 0.54 * inch - 2.8, str(doc.page))
    c.restoreState()


# ---------- flowables ----------
class Box(Flowable):
    """A rounded empty checkbox."""
    def __init__(self, theme, size=11):
        super().__init__()
        self.theme, self.size = theme, size
        self.width = self.height = size

    def draw(self):
        self.canv.setStrokeColor(self.theme.primary)
        self.canv.setFillColor(colors.white)
        self.canv.setLineWidth(1.4)
        self.canv.roundRect(0, 1, self.size, self.size, 2.4, stroke=1, fill=1)


class SectionHeader(Flowable):
    def __init__(self, number, heading, count, icon, theme, width=CONTENT_W, unit="items",
                 part="PART"):
        super().__init__()
        self.number, self.heading, self.count = number, plain(heading), count
        self.unit, self.part = unit, part
        self.icon, self.theme, self.width, self.height = icon, theme, width, 44

    def wrap(self, aw, ah):
        return self.width, self.height

    def draw(self):
        c, th = self.canv, self.theme
        c.setFillColor(th.tint)
        c.roundRect(0, 0, self.width, self.height, 9, stroke=0, fill=1)
        c.setFillColor(th.accent)
        c.roundRect(0, 0, 5, self.height, 2.5, stroke=0, fill=1)
        draw_icon(c, self.icon, 29, self.height / 2, 15.5, colors.white, badge=th.primary)
        label = f"{self.count} {self.unit}"
        c.setFont("Helvetica", 8.5)
        right = stringWidth(label, "Helvetica", 8.5)
        c.setFillColor(MUTED)
        c.drawRightString(self.width - 14, self.height / 2 - 3, label)
        size = 14.5
        room = self.width - 58 - right - 30
        while size > 10 and stringWidth(self.heading, "Helvetica-Bold", size) > room:
            size -= 0.5
        c.setFillColor(th.primary)
        c.setFont("Helvetica-Bold", size)
        c.drawString(54, 12, fit_text(self.heading, "Helvetica-Bold", size, room))
        c.setFillColor(th.accent)
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(54, self.height - 15, f"{self.part} {self.number}")


class Pills(Flowable):
    """A row of small fact boxes: [(big text, small text), ...]."""
    def __init__(self, facts, theme, width=CONTENT_W):
        super().__init__()
        self.facts, self.theme, self.width, self.height = facts, theme, width, 52

    def wrap(self, aw, ah):
        return self.width, self.height

    def draw(self):
        c, th, gap = self.canv, self.theme, 10
        w = (self.width - gap * (len(self.facts) - 1)) / len(self.facts)
        for i, (big, small) in enumerate(self.facts):
            x = i * (w + gap)
            c.setFillColor(th.tint)
            c.roundRect(x, 0, w, self.height, 10, stroke=0, fill=1)
            c.setFillColor(th.primary)
            c.setFont("Helvetica-Bold", 19)
            c.drawCentredString(x + w / 2, self.height - 24, plain(big))
            c.setFillColor(MUTED)
            c.setFont("Helvetica", 8.5)
            c.drawCentredString(x + w / 2, 11, plain(small))


class InsideRow(Flowable):
    """One line of the 'what is inside' list: a small icon badge and the section name."""
    def __init__(self, number, heading, icon, theme, width):
        super().__init__()
        self.number, self.heading, self.icon, self.theme = number, plain(heading), icon, theme
        self.width, self.height = width, 28

    def wrap(self, aw, ah):
        return self.width, self.height

    def draw(self):
        c, th = self.canv, self.theme
        draw_icon(c, self.icon, 12, self.height / 2, 11, colors.white, badge=th.accent)
        size = 10
        while size > 7.5 and stringWidth(self.heading, "Helvetica", size) > self.width - 34:
            size -= 0.5
        c.setFillColor(INK)
        c.setFont("Helvetica", size)
        c.drawString(30, self.height / 2 - 3.2,
                     fit_text(self.heading, "Helvetica", size, self.width - 34))


class Steps(Flowable):
    """Three short numbered tips side by side: [(icon, title, text), ...]."""
    def __init__(self, steps, theme, width=CONTENT_W):
        super().__init__()
        self.steps, self.theme, self.width, self.height = steps, theme, width, 104

    def wrap(self, aw, ah):
        return self.width, self.height

    def draw(self):
        c, th, gap = self.canv, self.theme, 12
        w = (self.width - gap * (len(self.steps) - 1)) / len(self.steps)
        for i, (icon, title, text) in enumerate(self.steps):
            x = i * (w + gap)
            c.setFillColor(colors.white)
            c.setStrokeColor(th.tint)
            c.setLineWidth(1.6)
            c.roundRect(x, 0, w, self.height, 12, stroke=1, fill=1)
            draw_icon(c, icon, x + 29, self.height - 30, 14, colors.white, badge=th.primary)
            c.setFillColor(th.accent)
            c.setFont("Helvetica-Bold", 8)
            c.drawRightString(x + w - 12, self.height - 20, f"STEP {i + 1}")
            c.setFillColor(th.primary)
            c.setFont("Helvetica-Bold", 11.5)
            c.drawString(x + 14, self.height - 58, plain(title))
            c.setFillColor(MUTED)
            c.setFont("Helvetica", 9)
            for k, line in enumerate(simpleSplit(plain(text), "Helvetica", 9, w - 28)[:3]):
                c.drawString(x + 14, self.height - 73 - k * 11.5, line)


class Callout(Flowable):
    """A soft rounded box with a check badge; the text is a Paragraph."""
    def __init__(self, paragraph, theme, width=CONTENT_W):
        super().__init__()
        self.paragraph, self.theme, self.width = paragraph, theme, width
        self.pad = 14

    def wrap(self, aw, ah):
        _, h = self.paragraph.wrap(self.width - 2 * self.pad - 34, ah)
        self.height = h + 2 * self.pad
        return self.width, self.height

    def draw(self):
        c, th = self.canv, self.theme
        c.setFillColor(th.tint)
        c.setStrokeColor(th.accent)
        c.setLineWidth(1.2)
        c.roundRect(0, 0, self.width, self.height, 12, stroke=1, fill=1)
        draw_icon(c, "check", self.pad + 11, self.height / 2, 11, colors.white, badge=th.primary)
        self.paragraph.drawOn(c, self.pad + 34, self.pad)


def kind_label(product: dict) -> str:
    if product.get("type") == "calendar":
        return "PRINTABLE CALENDAR"
    return "CHECKLIST + TRACKERS" if product.get("trackers") else "PRINTABLE CHECKLIST"


def make_doc(path, title, theme, subtitle="", label="PRINTABLE CHECKLIST"):
    """A document with a hero first page and a banner and footer on the other pages."""
    W, H, MARGIN = theme.W, theme.H, theme.margin
    doc = BaseDocTemplate(str(path), pagesize=theme.page, title=title, author="",
                          leftMargin=MARGIN, rightMargin=MARGIN)
    first_top = HERO_H + 0.25 * inch
    first = Frame(MARGIN, 0.85 * inch, CONTENT_W, H - first_top - 0.85 * inch, id="first",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    later = Frame(MARGIN, 0.85 * inch, CONTENT_W, H - 1.6 * inch, id="later",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)

    def on_first(c, d):
        draw_hero(c, title, subtitle, theme, label)
        footer(c, d, title, theme)

    doc.addPageTemplates([
        PageTemplate(id="first", frames=[first], onPage=on_first),
        PageTemplate(id="later", frames=[later],
                     onPage=lambda c, d: draw_page_furniture(c, d, title, theme)),
    ])
    return doc


# ---------- Gumroad cover image (1280 x 720, landscape) ----------
COVER_W, COVER_H = 1280, 720


def make_cover(pdf, out) -> None:
    """Landscape store cover: title and facts on the left, two real pages of the PDF on the
    right. Needs poppler's pdftoppm (as the old page-1 cover did). Raises on any failure so
    the caller can fall back."""
    import json
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path
    from reportlab.pdfgen import canvas

    pdf, out = Path(pdf), Path(out)
    exe = shutil.which("pdftoppm")
    if not exe:
        raise RuntimeError("pdftoppm not found")
    product = json.loads(pdf.with_suffix(".json").read_text(encoding="utf-8"))
    th = Theme(product["title"], product.get("subtitle", ""), product.get("intro", ""))
    items = sum(len(s["checklist"]) for s in product["sections"])
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([exe, "-png", "-r", "160", "-f", "1", "-l", "2", str(pdf),
                        str(Path(tmp) / "pg")], check=True, capture_output=True, timeout=120)
        pages = sorted(Path(tmp).glob("pg-*.png"))
        if len(pages) < 2:
            raise RuntimeError("need two pages for the cover")
        sheet = Path(tmp) / "cover.pdf"
        c = canvas.Canvas(str(sheet), pagesize=(COVER_W, COVER_H))
        _cover_background(c, th, product["title"])
        _cover_text(c, th, product, items)
        ph = 540
        pw = ph * th.W / th.H
        for img, cx, cy, angle in ((pages[1], 1085, 345, 7), (pages[0], 905, 360, -5)):
            c.saveState()
            c.translate(cx, cy)
            c.rotate(angle)
            for k, a in ((14, 0.06), (9, 0.08), (5, 0.12)):   # soft shadow
                c.setFillColor(colors.black)
                c.setFillAlpha(a)
                c.roundRect(-pw / 2 + k, -ph / 2 - k, pw, ph, 10, stroke=0, fill=1)
            c.setFillAlpha(1)
            path = c.beginPath()
            path.roundRect(-pw / 2, -ph / 2, pw, ph, 10)
            c.clipPath(path, stroke=0, fill=0)
            c.drawImage(str(img), -pw / 2, -ph / 2, pw, ph)
            c.restoreState()
        c.showPage()
        c.save()
        subprocess.run([exe, "-png", "-r", "72", "-f", "1", "-l", "1", "-singlefile",
                        str(sheet), str(out.with_suffix("")) if out.suffix == ".png" else str(out)],
                       check=True, capture_output=True, timeout=120)


def _cover_background(c, th, title):
    c.setFillColor(th.primary)
    c.rect(0, 0, COVER_W, COVER_H, stroke=0, fill=1)
    rng = random.Random(title)
    c.saveState()
    c.setFillColor(colors.white)
    c.setFillAlpha(0.07)
    for cx, cy, r in ((1180, 640, 330), (60, 40, 230), (620, 760, 150), (700, 40, 110)):
        c.circle(cx, cy, r, stroke=0, fill=1)
    c.restoreState()
    for _ in range(12):
        x, y = rng.uniform(40, 700), rng.uniform(30, 690)
        if x < 700 and y > 120:      # keep the text area clean
            continue
        draw_icon(c, th.hero_icon, x, y, rng.uniform(14, 30), colors.white, alpha=0.16)
    c.saveState()
    c.setFillColor(th.accent)
    c.rect(0, 0, COVER_W, 14, stroke=0, fill=1)
    c.restoreState()


def _cover_text(c, th, product, items):
    x, w = 72, 590
    c.saveState()                       # character spacing must not leak to the other text
    t = c.beginText(x, 640)
    t.setFont("Helvetica-Bold", 17)
    t.setCharSpace(3.5)
    t.setFillColor(colors.white)
    t.textLine(kind_label(product))
    c.drawText(t)
    c.restoreState()
    sub = plain(product.get("subtitle", ""))
    sub_lines = simpleSplit(sub, "Helvetica", 25, w)[:3]
    room = 640 - 40 - 250 - len(sub_lines) * 33
    for size in range(64, 27, -4):
        lines = simpleSplit(plain(product["title"]), "Helvetica-Bold", size, w)
        if len(lines) <= (3 if size > 40 else 5) and len(lines) * size * 1.12 <= room:
            break
    y = 640 - 38 - size * 0.8
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", size)
    for line in lines:
        c.drawString(x, y, line)
        y -= size * 1.12
    y -= 14
    c.setFillColor(colors.HexColor("#F2F6F5"))
    c.setFont("Helvetica", 25)
    whole = simpleSplit(sub, "Helvetica", 25, w)
    for i, line in enumerate(sub_lines):
        if i == len(sub_lines) - 1 and len(whole) > len(sub_lines):
            line = fit_text(line + " ...", "Helvetica", 25, w)
        c.drawString(x, y, line)
        y -= 33
    if product.get("type") == "calendar":
        facts = ["13 pages: the year + 12 months",
                 f"Weeks start on {product.get('week_start', 'sunday').capitalize()}",
                 f"Print it ({th.paper} PDF)"]
    elif product.get("trackers"):
        facts = [f"{items} checklist items", f"{len(product['trackers'])} fill-in tracker pages",
                 f"Print it, fill it in ({th.paper} PDF)"]
    else:
        facts = [f"{items} checklist items", f"{len(product['sections'])} sections",
                 f"Print it, tick it off ({th.paper} PDF)"]
    y = 150
    for text in facts[::-1]:
        draw_icon(c, "check", x + 17, y + 9, 17, th.primary, badge=colors.white)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 22)
        c.drawString(x + 46, y + 1, plain(text))
        y += 44
