"""Topic research: when the queue runs low, ask the LLM for new topics in the niche.

Reads niche.txt, appends accepted topics to topics_auto.txt (topics.txt stays human-curated).
Ideas that duplicate a known topic or look sensitive (see qa.SENSITIVE) are dropped.
Best effort: any failure leaves the queue as it is.
"""
import difflib
from pathlib import Path

import generate_product as gp
import qa

NICHE = Path("niche.txt")
AUTO = Path("topics_auto.txt")
DUP = 0.8

PROMPT = """You are researching what to make next for a store of printable checklist PDFs.
Niche brief:
{niche}

Topics already made, rejected or queued (do not repeat or rephrase them):
{known}

Suggest {n} new, specific topics a buyer in this niche would search for. One short line each.
Return ONLY JSON: {{"topics": [str, ...]}}"""


def auto_topics() -> list:
    if not AUTO.exists():
        return []
    lines = [l.strip() for l in AUTO.read_text(encoding="utf-8").splitlines()]
    return [l for l in lines if l and not l.startswith("#")]


def refill(known: list, n: int) -> list:
    """Returns the topics added (also appended to topics_auto.txt)."""
    if n <= 0 or not NICHE.exists():
        return []
    try:
        data = gp.parse_json(gp.ask(PROMPT.format(
            niche=NICHE.read_text(encoding="utf-8").strip(),
            known="\n".join(f"- {t}" for t in known) or "- (none)", n=n + 4)))
        ideas = data["topics"]
        if not isinstance(ideas, list):
            raise ValueError("'topics' is not a list")
    except Exception as exc:
        print(f"  topic research failed ({exc}); queue unchanged")
        return []
    kept = []
    for t in ideas:
        t = accept(t, known + kept)
        if t:
            kept.append(t)
        if len(kept) == n:
            break
    add(kept)
    return kept


def accept(t, known: list):
    """The cleaned topic, or None if it is malformed, sensitive or a near-duplicate."""
    if not isinstance(t, str) or not 15 <= len(t.strip()) <= 140:
        return None
    t = " ".join(t.split())
    if qa.is_sensitive(t):
        return None
    if any(difflib.SequenceMatcher(None, t.lower(), k.lower()).ratio() >= DUP for k in known):
        return None
    return t


def add(topics: list) -> None:
    if topics:
        with AUTO.open("a", encoding="utf-8") as f:
            f.write("".join(t + "\n" for t in topics))
