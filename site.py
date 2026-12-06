"""Small store site and Pinterest RSS feed, served by GitHub Pages from docs/ on main.

Pinterest auto-publishes Pins from an RSS feed only on a website the account has claimed,
and every Pin link must be on that site. Gumroad pages can't be claimed, so each product
gets a landing page here with a "Buy on Gumroad" button, and the feed points at those pages.

Only published products are listed (promo.PROMO, which holds the Gumroad permalinks).
Usage: python site.py   -> docs/index.html, docs/p/<slug>.html, docs/feed.xml, images
"""
import html
import json
import shutil
from email.utils import format_datetime
from datetime import datetime, timezone
from pathlib import Path

import flashcards
import promo

ROOT = Path(__file__).parent
import os
# The site is the organization site https://easyplanner9527.github.io (repo
# easyplanner9527/easyplanner9527.github.io, matching the Gumroad store name). Build into a
# checkout of that repo: SITE_DIR=/path/to/checkout python site.py
DOCS = Path(os.environ.get("SITE_DIR") or ROOT / "docs")
BASE = os.environ.get("SITE_BASE", "https://easyplanner9527.github.io")
# Pinterest website claim: the code from the "Add HTML tag" step (public, not a secret).
VERIFY_FILE = ROOT / "pinterest_verify.txt"
STORE = f"https://{promo.STORE}"
SITE_NAME = "Easy Planner Printables"

# Pinterest titles and descriptions (same text as promo/POSTING.md)
PIN_TEXT = {
    "housing-and-moving": (
        "Chinese Vocabulary Flashcards for Renters: {n} Printable Cards",
        "Learn {n} Chinese words for renting and moving house: landlord, lease, deposit, heater "
        "and more. Each fold-over card has English on the front and Chinese characters, Pinyin "
        "with tone marks and an example sentence on the back. Printable PDF."),
    "kitchen-and-food": (
        "Chinese Food Vocabulary Flashcards: {n} Printable Kitchen Words",
        "Learn {n} Chinese words for the kitchen and the table: rice, tea, chopsticks, bowl, "
        "breakfast and more. Each fold-over card has English on the front and Chinese characters, "
        "Pinyin with tone marks and an example sentence on the back. Printable PDF."),
}

CSS = """body{font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;margin:0;color:#26312E;background:#FAFAF7}
header{background:#2F5D50;color:#fff;padding:28px 20px}header a{color:#fff;text-decoration:none}
main{max-width:860px;margin:0 auto;padding:20px}h1{margin:0;font-size:26px}
.card{background:#fff;border-radius:14px;box-shadow:0 2px 10px rgba(0,0,0,.08);margin:18px 0;overflow:hidden}
.card img{width:100%;display:block}.card div{padding:16px 18px}
.btn{display:inline-block;background:#F2A541;color:#fff;font-weight:700;padding:14px 22px;border-radius:30px;text-decoration:none;margin-top:8px}
small{color:#5B6B66}footer{color:#5B6B66;font-size:13px;text-align:center;padding:30px}"""


def verify_tag() -> str:
    code = VERIFY_FILE.read_text().strip() if VERIFY_FILE.exists() else ""
    return f'\n<meta name="p:domain_verify" content="{html.escape(code)}">' if code else ""


def page(title, body, desc=""):
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(desc)}">{verify_tag()}
<style>{CSS}</style></head>
<body><header><a href="{BASE}/"><h1>{SITE_NAME}</h1></a><small style="color:#E8F4EE">Printable flashcards, planners and checklists</small></header>
<main>{body}</main>
<footer>General information only, not legal, medical or professional advice.<br>Checkout is on Gumroad.</footer>
</body></html>
"""


def products():
    out = []
    for slug, (hook, _words, permalink) in promo.PROMO.items():
        d = json.loads((flashcards.OUT_DIR / f"chinese-english-flashcards-{slug}.json").read_text(encoding="utf-8"))
        qa = json.loads((flashcards.OUT_DIR / f"chinese-english-flashcards-{slug}.qa.json").read_text(encoding="utf-8"))
        if not (qa.get("audit") or {}).get("passed"):
            continue                       # never promote anything that has not passed the audit
        title, subtitle, _ = flashcards.pack_text(slug, len(d["cards"]))
        n = len(d["cards"])
        pin_title, pin_desc = (x.format(n=n) for x in PIN_TEXT[slug])
        out.append({"slug": slug, "title": title, "subtitle": subtitle, "pin_title": pin_title,
                    "pin_desc": pin_desc, "buy": f"{STORE}/l/{permalink}", "built": d.get("built", ""),
                    # Pinterest copies a pin when it first reads it, so a new card count needs a
                    # new feed item: the image name and guid carry the count.
                    "pin": f"{slug}-{n}.pin.png", "guid": f"{slug}-{n}cards"})
    return out


def build():
    items = products()
    (DOCS / "p").mkdir(parents=True, exist_ok=True)
    (DOCS / "img").mkdir(exist_ok=True)
    (DOCS / ".nojekyll").write_text("")
    cards = []
    for p in items:
        s = p["slug"]
        shutil.copy(flashcards.OUT_DIR / f"chinese-english-flashcards-{s}.cover.png", DOCS / "img" / f"{s}.cover.png")
        shutil.copy(promo.OUT / f"{s}.pin.png", DOCS / "img" / p["pin"])
        body = (f'<div class="card"><img src="{BASE}/img/{s}.cover.png" alt="{html.escape(p["title"])}">'
                f'<div><h2>{html.escape(p["title"])}</h2><p>{html.escape(p["pin_desc"])}</p>'
                f'<a class="btn" href="{p["buy"]}">Buy on Gumroad</a></div></div>'
                f'<div class="card"><img src="{BASE}/img/{p['pin']}" alt="Sample cards"></div>')
        (DOCS / "p" / f"{s}.html").write_text(page(p["title"], body, p["pin_desc"]), encoding="utf-8")
        cards.append(f'<div class="card"><a href="{BASE}/p/{s}.html"><img src="{BASE}/img/{s}.cover.png" '
                     f'alt="{html.escape(p["title"])}"></a><div><h2>{html.escape(p["title"])}</h2>'
                     f'<p>{html.escape(p["subtitle"])}</p><a class="btn" href="{BASE}/p/{s}.html">See the cards</a></div></div>')
    (DOCS / "index.html").write_text(page(SITE_NAME, "".join(cards) or "<p>Coming soon.</p>",
                                          "Printable Chinese-English flashcards"), encoding="utf-8")
    now = datetime.now(timezone.utc)
    dates = [datetime.strptime(p["built"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
             for p in items if p["built"]]
    newest = max(dates) if dates else now      # stable, so rebuilding changes nothing
    rss = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel>',
           f"<title>{SITE_NAME}</title><link>{BASE}/</link>",
           "<description>Printable flashcards, planners and checklists</description>",
           f"<lastBuildDate>{format_datetime(newest)}</lastBuildDate>"]
    for p in items:            # oldest first is what Pinterest publishes first; order is stable
        s = p["slug"]
        img = f"{BASE}/img/{p['pin']}"
        size = (DOCS / "img" / p["pin"]).stat().st_size
        when = datetime.strptime(p["built"], "%Y-%m-%d").replace(tzinfo=timezone.utc) if p["built"] else now
        rss += ["<item>", f"<title>{html.escape(p['pin_title'])}</title>",
                f"<link>{BASE}/p/{s}.html?cards={p['guid'].split('-')[-1][:-5]}</link>", f'<guid isPermaLink="false">{p['guid']}</guid>',
                f"<description>{html.escape(p['pin_desc'])}</description>",
                f"<pubDate>{format_datetime(when)}</pubDate>",
                f'<enclosure url="{img}" length="{size}" type="image/png"/>',
                f'<media:content url="{img}" medium="image" type="image/png"/>', "</item>"]
    rss.append("</channel></rss>")
    (DOCS / "feed.xml").write_text("\n".join(rss) + "\n", encoding="utf-8")
    return items


RAW = f"{BASE}/img"
BOARD = "Learn Chinese Printables"
CSV_FIELDS = ["Title", "Media URL", "Pinterest board", "Thumbnail", "Description", "Link",
              "Publish date", "Keywords"]
KEYWORDS = "learn chinese, mandarin, chinese flashcards, printable flashcards, pinyin"


def write_csv(items, start=None, every_days=1):
    """Pinterest bulk-upload CSV (no claimed website needed): one row per pin, each with its
    own publish date, so one upload schedules them all. Images come from the live site, so
    publish the site first. Links go straight to the Gumroad pages."""
    import csv
    from datetime import timedelta
    start = start or (datetime.now(timezone.utc) + timedelta(days=1)).replace(
        hour=17, minute=0, second=0, microsecond=0)
    path = DOCS / "pins.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        w.writeheader()
        for i, p in enumerate(items):
            w.writerow({"Title": p["pin_title"][:100], "Media URL": f"{RAW}/{p['pin']}",
                        "Pinterest board": BOARD, "Thumbnail": "", "Description": p["pin_desc"][:500],
                        "Link": p["buy"],
                        "Publish date": (start + timedelta(days=i * every_days)).strftime("%Y-%m-%dT%H:%M:%S"),
                        "Keywords": KEYWORDS})
    return path


if __name__ == "__main__":
    items = build()
    print("wrote", write_csv(items))
    for p in items:
        print("listed", p["slug"])
    print("wrote", DOCS / "feed.xml")
