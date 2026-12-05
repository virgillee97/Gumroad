#!/usr/bin/env python3
"""Turn a checked product into the pieces of a Notion template, word for word.

  python notion_template.py output/<name>.json    prints the JSON the weekly task pastes into
                                                  the Notion connector (no retyping of text)

The weekly task (GUMROAD_TASK.md, "Notion versions") builds the page with the Notion connector:
intro, a how-to callout, a "checklist" database (Task, Done, Section, No., Notes) grouped by
section and sorted by No., one database per tracker, the closing and the disclaimer.
Notion select options cannot contain commas, so section names lose theirs.
"""
import json
import sys
from pathlib import Path

import generate_product as gp

COLORS = ["orange", "blue", "purple", "green", "yellow", "red", "pink", "brown"]


def option(heading: str) -> str:
    return heading.replace(", and ", " and ").replace(",", "").strip()


def plain_column(name: str) -> str:
    return name.replace('"', "'").strip()


def build(product: dict) -> dict:
    sections = [option(s["heading"]) for s in product["sections"]]
    rows, n = [], 0
    for s, sec in zip(product["sections"], sections):
        for item in s["checklist"]:
            n += 1
            rows.append({"properties": {"Task": item, "Section": sec, "No.": n, "Done": "__NO__"}})
    opts = ", ".join(f"'{o}':{COLORS[i % len(COLORS)]}" for i, o in enumerate(sections))
    trackers = []
    for t in product.get("trackers", []):
        cols = [plain_column(c) for c in t["columns"]]
        rest = ", ".join(f'"{c}" RICH_TEXT' for c in cols[1:])
        trackers.append({"title": t["heading"],
                         "schema": f'CREATE TABLE ("{cols[0]}" TITLE' + (f", {rest}" if rest else "")
                                   + ")"})
    return {
        "page_title": f"{product['title']} (Notion Template)",
        "intro": product["intro"],
        "checklist_schema": ('CREATE TABLE ("Task" TITLE, "Done" CHECKBOX, '
                             f'"Section" SELECT({opts}), "No." NUMBER, "Notes" RICH_TEXT)'),
        "view": 'SORT BY "No." ASC; GROUP BY "Section"; SHOW "Done", "Task", "Notes"; '
                'HIDE "No.", "Section"; WRAP CELLS true',
        "rows": rows,
        "trackers": trackers,
        "closing": product["closing"],
        "disclaimer": gp.DISCLAIMER,
        "counts": {"tasks": n, "sections": len(sections), "trackers": len(trackers)},
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python notion_template.py output/<name>.json")
    print(json.dumps(build(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))),
                     indent=1, ensure_ascii=False))
