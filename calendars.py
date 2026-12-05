#!/usr/bin/env python3
"""Printable calendars, made entirely by code (no LLM writing, no holidays, so no claims).

  python calendars.py 2027        make next year's calendars in output/ (skips ones that exist)

Each calendar gets the same files as other products: .pdf, .json, .qa.json (kind "calendar",
dates checked by code; the weekly run's audit backlog adds the compliance audit), .listing.md
and a store cover. Weeks start on Sunday on US Letter and on Monday on A4.
"""
import calendar
import json
import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas

import design

OUT_DIR = Path("output")
STYLES = {
    # style: (title, subtitle, paper word in the title)
    "wall": ("{year} Monthly Wall Calendar",
             "One big month per page, room to write, weeks start on Sunday", ""),
    "planner": ("{year} Monthly Planner (A4)",
                "Month pages with goals and notes, weeks start on Monday", "A4"),
}


def make_product(year: int, style: str) -> dict:
    title, subtitle, _ = STYLES[style]
    title = title.format(year=year)
    paper = design.paper_for(title)[1]
    monday = paper == "A4"
    return {
        "type": "calendar", "style": style, "year": year,
        "week_start": "monday" if monday else "sunday",
        "title": title, "subtitle": subtitle,
        "intro": (f"A clean printable calendar for {year}: a year-at-a-glance page, then one page "
                  f"for every month with space to write. No holidays are printed, so it works "
                  f"wherever you live. Print the months you need on {paper} paper."),
        "closing": "Print a new month whenever you need one.",
        "sections": [],
    }


def weeks(year: int, month: int, monday: bool) -> list:
    return calendar.Calendar(firstweekday=0 if monday else 6).monthdayscalendar(year, month)


def day_names(monday: bool) -> list:
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    return names if monday else names[-1:] + names[:-1]


class _Page:
    def __init__(self):
        self.page = 0


def render(p: dict, path: Path) -> None:
    th = design.Theme(p["title"], p["subtitle"], p["intro"])
    W, H, M = th.W, th.H, th.margin
    monday = p["week_start"] == "monday"
    c = canvas.Canvas(str(path), pagesize=th.page)
    c.setTitle(p["title"])
    c.setAuthor("")
    pg = _Page()

    # page 1: hero and the year at a glance
    pg.page = 1
    design.draw_hero(c, p["title"], p["subtitle"], th, "PRINTABLE CALENDAR")
    top = H - design.HERO_H - 0.45 * inch
    c.setFillColor(th.primary)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(M, top, f"{p['year']} at a glance")
    cols, gap = 3, 14
    cw = (W - 2 * M - gap * (cols - 1)) / cols
    ch = (top - 1.05 * inch - 12 - gap * 3) / 4
    for m in range(1, 13):
        r, k = divmod(m - 1, cols)
        x = M + k * (cw + gap)
        y = top - 12 - (r + 1) * ch - r * gap
        _mini_month(c, th, p["year"], m, monday, x, y, cw, ch)
    design.footer(c, pg, p["title"], th)
    c.showPage()

    for m in range(1, 13):
        pg.page = m + 1
        _month_page(c, th, p, m, monday, pg)
        c.showPage()
    c.save()


def _mini_month(c, th, year, month, monday, x, y, w, h):
    c.setFillColor(th.tint)
    c.roundRect(x, y, w, h, 8, stroke=0, fill=1)
    c.setFillColor(th.primary)
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(x + 8, y + h - 14, calendar.month_name[month])
    cell_w = (w - 12) / 7
    c.setFont("Helvetica-Bold", 6)
    c.setFillColor(th.accent)
    for i, d in enumerate(day_names(monday)):
        c.drawCentredString(x + 6 + cell_w * (i + 0.5), y + h - 25, d[:2])
    c.setFont("Helvetica", 6.5)
    c.setFillColor(design.INK)
    row_h = (h - 32) / 6
    for r, week in enumerate(weeks(year, month, monday)):
        for i, d in enumerate(week):
            if d:
                c.drawCentredString(x + 6 + cell_w * (i + 0.5), y + h - 35 - r * row_h, str(d))


def _month_page(c, th, p, month, monday, pg):
    W, H, M = th.W, th.H, th.margin
    band = 1.15 * inch
    c.setFillColor(th.primary)
    c.rect(0, H - band, W, band, stroke=0, fill=1)
    c.setFillColor(th.accent)
    c.rect(0, H - band - 4, W, 4, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 34)
    c.drawString(M, H - band + 0.38 * inch, calendar.month_name[month])
    c.setFont("Helvetica", 16)
    c.drawRightString(W - M - 0.75 * inch, H - band + 0.42 * inch, str(p["year"]))
    design.draw_icon(c, "calendar", W - M - 0.28 * inch, H - band / 2, 18, th.primary,
                     badge=colors.white)

    planner = p["style"] == "planner"
    grid_top = H - band - 0.5 * inch
    grid_bottom = (4.0 if planner else 2.15) * inch
    rows = weeks(p["year"], month, monday)
    cw = (W - 2 * M) / 7
    c.setFont("Helvetica-Bold", 9)
    names = day_names(monday)
    for i, d in enumerate(names):
        c.setFillColor(th.primary)
        c.drawCentredString(M + cw * (i + 0.5), grid_top + 8, d.upper())
    rh = (grid_top - grid_bottom) / len(rows)
    for r, week in enumerate(rows):
        for i, d in enumerate(week):
            x, y = M + i * cw, grid_top - (r + 1) * rh
            weekend = names[i] in ("Sat", "Sun")
            c.setFillColor(th.tint if weekend else colors.white)
            c.setStrokeColor(colors.HexColor("#D5DDE0"))
            c.setLineWidth(0.6)
            c.rect(x, y, cw, rh, stroke=1, fill=1)
            if d:
                c.setFillColor(th.primary)
                c.setFont("Helvetica-Bold", 11)
                c.drawString(x + 5, y + rh - 14, str(d))

    if planner:
        box_top = grid_bottom - 0.3 * inch
        half = (W - 2 * M - 14) / 2
        _lined_box(c, th, M, 1.0 * inch, half, box_top - 1.0 * inch, "Goals this month", ticks=True)
        _lined_box(c, th, M + half + 14, 1.0 * inch, half, box_top - 1.0 * inch, "Notes")
    else:
        _lined_box(c, th, M, 0.95 * inch, W - 2 * M, grid_bottom - 0.25 * inch - 0.95 * inch, "Notes")
    design.footer(c, pg, p["title"], th)


def _lined_box(c, th, x, y, w, h, label, ticks=False):
    c.setFillColor(th.tint)
    c.roundRect(x, y, w, h, 10, stroke=0, fill=1)
    c.setFillColor(th.primary)
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(x + 12, y + h - 18, label)
    c.setStrokeColor(colors.HexColor("#C9D3D6"))
    c.setLineWidth(0.6)
    line_y = y + h - 40
    while line_y > y + 10:
        left = x + 12
        if ticks:
            c.setStrokeColor(th.primary)
            c.setFillColor(colors.white)
            c.roundRect(left, line_y + 2, 9, 9, 2, stroke=1, fill=1)
            c.setStrokeColor(colors.HexColor("#C9D3D6"))
            left += 16
        c.line(left, line_y, x + w - 12, line_y)
        line_y -= 20


def listing_md(p: dict) -> str:
    paper = design.product_paper(p)
    start = p["week_start"].capitalize()
    extra = ("Each month has a goals list with tick boxes and a notes area."
             if p["style"] == "planner" else "Each month has big day boxes and a notes area.")
    tags = ["printable calendar", f"{p['year']} calendar", "monthly calendar", "printable pdf",
            "planner" if p["style"] == "planner" else "wall calendar", "minimalist"]
    return (f"# {p['title']}\n\n**Short description:** {p['subtitle']}. 13 pages, printable "
            f"{paper} PDF.\n\n"
            f"A simple printable calendar for {p['year']}. Page 1 shows the whole year; then there "
            f"is one page for every month. {extra} Weeks start on {start}. No holidays are "
            f"printed, so it works wherever you live.\n\n- 13 pages: year at a glance plus 12 "
            f"months\n- {paper} paper, print at home or at a print shop\n- Print only the months "
            f"you need\n\n**Tags:** {', '.join(tags)}\n")


def check_dates(p: dict) -> bool:
    """Every month has the right number of days and the first day falls on the right weekday."""
    monday = p["week_start"] == "monday"
    for m in range(1, 13):
        days = [d for w in weeks(p["year"], m, monday) for d in w if d]
        if days != list(range(1, calendar.monthrange(p["year"], m)[1] + 1)):
            return False
        first_col = next(i for i, d in enumerate(weeks(p["year"], m, monday)[0]) if d)
        expected = calendar.weekday(p["year"], m, 1)  # Monday = 0
        if first_col != (expected if monday else (expected + 1) % 7):
            return False
    return True


def make_all(year: int, out_dir: Path = OUT_DIR, cover=None) -> list:
    """Make every calendar style for the year that is not in out_dir yet. Returns the paths."""
    import generate_product as gp
    out_dir.mkdir(exist_ok=True)
    made = []
    for style in STYLES:
        p = make_product(year, style)
        path = out_dir / f"{gp.slugify(p['title'])}.pdf"
        if path.exists():
            continue
        render(p, path)
        path.with_suffix(".json").write_text(json.dumps(p, indent=2), encoding="utf-8")
        report = {"status": "passed" if check_dates(p) else "rejected", "kind": "calendar",
                  "passed": check_dates(p), "overall": None, "sensitive": False,
                  "checks": {"dates_match_python_calendar": check_dates(p)},
                  "note": "Made by code with no written advice or holidays; the compliance "
                          "audit is added by the weekly run's audit backlog."}
        path.with_suffix(".qa.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        path.with_suffix(".listing.md").write_text(listing_md(p), encoding="utf-8")
        if cover:
            cover(path)
        made.append(path)
    return made


if __name__ == "__main__":
    import weekly_run
    yr = int(sys.argv[1]) if len(sys.argv) > 1 else None
    if not yr:
        sys.exit("usage: python calendars.py YEAR")
    for made_path in make_all(yr, cover=weekly_run.save_cover):
        print(f"Wrote {made_path}")
