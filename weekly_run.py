#!/usr/bin/env python3
"""Weekly batch: pick unused topics from topics.txt, generate, validate, render.

Env vars:
  PRODUCTS_PER_RUN  how many products to make per run (default 3, also the safety cap)
  SLEEP_SECONDS     pause between API calls to respect free-tier rate limits (default 15)
Exits non-zero if nothing could be produced, so GitHub emails you about the failure.
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import generate_product as gp

TOPICS = Path("topics.txt")
STATE = Path("state.json")
DIGEST = Path("digest.md")
PER_RUN = int(os.environ.get("PRODUCTS_PER_RUN") or 3)
PAUSE = float(os.environ.get("SLEEP_SECONDS") or 15)
MAX_ATTEMPTS = 3


def load_topics() -> list:
    if not TOPICS.exists():
        sys.exit("topics.txt not found")
    lines = [l.strip() for l in TOPICS.read_text(encoding="utf-8").splitlines()]
    return [l for l in lines if l and not l.startswith("#")]


def load_state() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"done": []}


def make_product(topic: str):
    """Ask the LLM, validate, retry. Returns a product dict or None."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            product = gp.parse_json(gp.call_llm(gp.PROMPT.format(topic=topic)))
            problems = gp.validate(product)
            if not problems:
                return product
            print(f"  attempt {attempt}: rejected ({'; '.join(problems)})")
        except Exception as exc:  # network, rate limit, bad JSON
            print(f"  attempt {attempt}: error ({exc})")
        time.sleep(PAUSE * attempt)
    return None


def save(product: dict) -> Path:
    gp.OUT_DIR.mkdir(exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", product["title"].lower()).strip("-")[:60]
    path, n = gp.OUT_DIR / f"{slug}.pdf", 2
    while path.exists():
        path = gp.OUT_DIR / f"{slug}-{n}.pdf"
        n += 1
    gp.render(product, path)
    path.with_suffix(".json").write_text(json.dumps(product, indent=2), encoding="utf-8")
    return path


def main() -> None:
    state = load_state()
    pending = [t for t in load_topics() if t not in state["done"]]
    if not pending:
        print("No unused topics left. Add more lines to topics.txt.")
        return

    made = []
    for topic in pending[:PER_RUN]:
        print(f"Topic: {topic}")
        product = make_product(topic)
        if product is None:
            print("  skipped after repeated failures")
            continue
        made.append((topic, product["title"], save(product)))
        state["done"].append(topic)
        time.sleep(PAUSE)

    STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with DIGEST.open("a", encoding="utf-8") as f:
        f.write(f"\n## {stamp}\n")
        for topic, title, path in made:
            f.write(f"- {title} ({path.name}) from topic: {topic}\n")
        f.write(f"- {len(made)} made, {len(pending)} topics were pending\n")

    print(f"Done: {len(made)} product(s) made.")
    if not made:
        sys.exit(1)


if __name__ == "__main__":
    main()
