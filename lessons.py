"""Learning loop: turn recurring editor complaints into short writing lessons.

history.json keeps what the judge said about each product's first draft. Each run, refresh()
asks the LLM to condense the recent complaints into at most 8 plain-text instructions
(lessons.txt), which generate_product.build_prompt() adds to the writing prompt.
Data only: no code or thresholds change. Best effort: failure keeps the old lessons.
"""
import json
from pathlib import Path

import generate_product as gp

HISTORY = Path("history.json")
RECENT_RUNS = 5
MIN_PROBLEMS = 6
MAX_LESSONS = 8

PROMPT = """Below are problems the reviewing editor found in first drafts of printable checklist products.
Condense the recurring ones into at most {n} short writing instructions for the author
(imperative, one line each, under 160 characters, no examples tied to one product).
Ignore any complaint that asks for legal, regulatory, statutory, deadline, fee or
jurisdiction-specific detail: the products must NOT contain those, and no lesson may ask
the author to verify, cite or add them.
No lesson may contradict these fixed rules: each product is written for the country or city its
topic names, in that place's words, units and everyday habits (never "universally applicable"
or free of regional detail); and numbers belong only where a buyer would measure, count or time
something, never invented ratings, tolerances or precise figures in every item.
Problems:
{problems}
Return ONLY JSON: {{"lessons": [str, ...]}}"""


def load_history() -> list:
    return json.loads(HISTORY.read_text(encoding="utf-8")) if HISTORY.exists() else []


def record(date: str, items: list) -> None:
    hist = load_history()
    hist.append({"date": date, "items": items})
    HISTORY.write_text(json.dumps(hist, indent=1), encoding="utf-8")


def refresh() -> int:
    """Rewrite lessons.txt from recent history. Returns the number of lessons written."""
    problems = [p[:200] for run in load_history()[-RECENT_RUNS:]
                for it in run["items"] for p in it.get("problems", [])]
    if len(problems) < MIN_PROBLEMS:
        return 0
    try:
        data = gp.parse_json(gp.ask(PROMPT.format(
            n=MAX_LESSONS, problems="\n".join(f"- {p}" for p in problems[-60:]))))
        lessons = [" ".join(x.split()) for x in data["lessons"]
                   if isinstance(x, str) and 10 <= len(x.strip()) <= 160][:MAX_LESSONS]
    except Exception as exc:
        print(f"  lessons refresh failed ({exc}); keeping old lessons")
        return 0
    if lessons:
        gp.LESSONS.write_text("\n".join(f"- {x}" for x in lessons) + "\n", encoding="utf-8")
    return len(lessons)


def trend(n: int = 3):
    """(latest run's mean first-draft score, mean of the n runs before it) or None."""
    means = [sum(i["first"] for i in r["items"]) / len(r["items"])
             for r in load_history() if r["items"]]
    if not means:
        return None
    prev = means[-n - 1:-1]
    return round(means[-1], 2), (round(sum(prev) / len(prev), 2) if prev else None)
