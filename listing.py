"""Store listing text (title, description, tags) for a product that passed the QA gate.

Facts (section and item counts, page-independent) are computed locally and handed to the
LLM, so the copy cannot invent numbers. Failure here never blocks publishing the PDF.
"""
import json

import design
import generate_product as gp

PROMPT = """Write a store listing (Gumroad / Lemon Squeezy style) for a printable checklist PDF.
Topic: {topic}
Product title: {title}
Subtitle: {subtitle}
Section headings: {headings}
Facts you may state: {sections} sections, {items} checklist items, printable PDF, {paper} paper size{extra}.
Rules: describe only what is in the product. Do not invent numbers, guarantees, reviews,
earnings or outcomes. No emojis, no hype words like ultimate or life-changing.
Return ONLY JSON: {{"title": str (max 70 chars), "short_description": str (max 160 chars),
 "description": str (80-200 words, plain text, may use line breaks and "- " bullets),
 "tags": [str, ...] (5-10 lowercase tags)}}"""


def make_listing(product: dict, topic: str) -> dict:
    secs = product["sections"]
    prompt = PROMPT.format(
        topic=topic, title=product["title"], subtitle=product["subtitle"],
        headings="; ".join(s["heading"] for s in secs), sections=len(secs),
        items=sum(len(s["checklist"]) for s in secs), paper=design.product_paper(product),
        extra=(f", {len(product['trackers'])} fill-in tracker pages" if product.get("trackers") else ""))
    data = gp.parse_json(gp.ask(prompt))
    for k in ("title", "short_description", "description"):
        if not isinstance(data.get(k), str) or not data[k].strip():
            raise ValueError(f"listing missing '{k}'")
    tags = data.get("tags")
    if not isinstance(tags, list) or not 3 <= len(tags) <= 15 or \
            not all(isinstance(t, str) and t.strip() for t in tags):
        raise ValueError("listing 'tags' must be a list of 3-15 strings")
    return data


def to_markdown(listing: dict) -> str:
    return (f"# {listing['title']}\n\n**Short description:** {listing['short_description']}\n\n"
            f"{listing['description']}\n\n**Tags:** {', '.join(listing['tags'])}\n")
