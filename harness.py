#!/usr/bin/env python3
"""Self-healing layer for the hourly product run. Stdlib only.

weekly_run.py does the work (topic -> product -> QA -> audit -> PDF, cover, listing). This
module keeps it running without the owner, and asks for help only when it cannot fix things:

- Quota (HTTP 429 after one retry): the run stops at once and later runs skip until a cooldown
  ends (1h, 2h, 4h, then 6h while it keeps happening).
- Config (the Gemini key or model is refused): same stop, 6h cooldown, and an alert.
- A topic that errors in PARK_AFTER runs is parked (skipped and listed), so one bad topic cannot
  block the queue. Topics with past errors go after fresh ones.
- A rejected topic gets one second chance: when the queue runs low the LLM proposes one narrower
  topic that avoids the rejection reasons. Never for harm risks, never twice. The new product
  faces the same QA gate and compliance audit; nothing is loosened.
- Alerts: after ALERT_AFTER failed runs in a row, a config error, a long quota stop, an empty
  topic queue or a full review backlog, one GitHub issue "Pipeline alert: ..." is opened
  (needs GITHUB_TOKEN) and Discord is told. It is closed when a run works again.

State lives in health.json, committed by the workflow. A manual "Run workflow" (FORCE_RUN) ignores
the pause. To retry a parked topic, delete it from "parked" (and "topic_errors").
`python harness.py` prints a short status.
"""
import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import generate_product as gp
import notify
import research

HEALTH = Path("health.json")
PARK_AFTER = 3          # errored runs before a topic is parked
ALERT_AFTER = 3         # failed runs in a row before an alert
QUOTA_ALERT_AFTER = 4   # quota stops in a row before an alert
COOLDOWN_HOURS = [1, 2, 4, 6]
CONFIG_COOLDOWN_HOURS = 6
STOP = ("quota", "config")  # error kinds that end the run at once
SALVAGE_PER_REFILL = 2


class Halt(Exception):
    """Raised to end a run on a quota or config error. `kind` is read by gp.error_kind."""
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def now() -> datetime:
    return datetime.now(timezone.utc)


def load() -> dict:
    h = json.loads(HEALTH.read_text(encoding="utf-8")) if HEALTH.exists() else {}
    for key, empty in (("topic_errors", {}), ("parked", {}), ("rejections", {}),
                       ("salvage_of", {}), ("llm_calls", {})):
        h.setdefault(key, empty)
    h.setdefault("failed_runs", 0)
    h.setdefault("quota_stops", 0)
    h.setdefault("cooldown_until", None)
    h.setdefault("alert", None)
    return h


def save(h: dict) -> None:
    today = now().strftime("%Y-%m-%d")
    calls = h["llm_calls"]
    if calls.get("date") != today:
        calls.clear()
        calls.update({"date": today, "count": 0})
    calls["count"] += gp.CALLS
    gp.CALLS = 0
    HEALTH.write_text(json.dumps(h, indent=2, sort_keys=True), encoding="utf-8")


# ---------- cooldown ----------
def cooling(h: dict) -> bool:
    until = h.get("cooldown_until")
    return bool(until) and now() < datetime.fromisoformat(until)


def halt(h: dict, kind: str, exc: BaseException) -> str:
    """Record a quota or config stop. Returns a digest line."""
    if kind == "quota":
        h["quota_stops"] += 1
        hours = COOLDOWN_HOURS[min(h["quota_stops"], len(COOLDOWN_HOURS)) - 1]
    else:
        hours = CONFIG_COOLDOWN_HOURS
    until = now() + timedelta(hours=hours)
    h["cooldown_until"] = until.isoformat(timespec="minutes")
    h["cooldown_reason"] = f"{kind}: {str(exc)[:160]}"
    if kind == "config":
        raise_alert(h, "config", CONFIG_HELP + f"\n\nError: {str(exc)[:300]}")
    elif h["quota_stops"] >= QUOTA_ALERT_AFTER:
        raise_alert(h, "quota", QUOTA_HELP.format(n=h["quota_stops"]))
    return f"- STOPPED ({kind}) | paused until {until:%Y-%m-%d %H:%M} UTC | {str(exc)[:120]}"


# ---------- topics ----------
def order(pending: list, h: dict) -> list:
    """Drop parked topics; fresh topics first, then those with past errors (fewest first)."""
    errs = h["topic_errors"]
    return sorted((t for t in pending if t not in h["parked"]), key=lambda t: errs.get(t, 0))


def topic_error(h: dict, topic: str, reason: str) -> bool:
    """Count one errored run for a topic. Returns True if the topic is now parked."""
    n = h["topic_errors"].get(topic, 0) + 1
    h["topic_errors"][topic] = n
    if n >= PARK_AFTER:
        h["parked"][topic] = {"date": now().strftime("%Y-%m-%d"), "reason": reason[:200]}
        return True
    return False


def topic_done(h: dict, topic: str) -> None:
    h["topic_errors"].pop(topic, None)


def note_rejection(h: dict, topic: str, reasons: list) -> None:
    harm = any("harm risk" in str(r).lower() for r in reasons)
    second = topic in h["salvage_of"]
    h["rejections"][topic] = {"reasons": [str(r)[:240] for r in reasons[:5]],
                              "salvage": "skip" if harm or second else "pending"}


SALVAGE_PROMPT = """A store of printable checklist PDFs is giving a rejected topic a second chance.
Rejected topic: {topic}
Why the reviewers rejected it:
{reasons}
Niche brief:
{niche}

Write ONE new topic for the same kind of buyer that a general-information checklist can cover
well without any of the problems above: keep the same country or city, narrow it to practical
tasks (packing, cleaning, organising, planning, records), and drop anything that depends on laws,
regulations, deadlines, fees, amounts or professional legal, medical, financial, tax or
insurance advice. Keep a leading 'tracker:' if the rejected topic had one.
Return ONLY JSON: {{"topic": str}}"""


def salvage(h: dict, known: list, n: int = SALVAGE_PER_REFILL) -> list:
    """Turn up to n pending rejections into new topics (appended to topics_auto.txt).
    Best effort: a content error marks that rejection done; quota/config errors propagate."""
    niche = research.NICHE.read_text(encoding="utf-8").strip() if research.NICHE.exists() else ""
    added = []
    for topic, rec in list(h["rejections"].items()):
        if len(added) >= n:
            break
        if rec.get("salvage") != "pending":
            continue
        rec["salvage"] = "done"
        try:
            data = gp.parse_json(gp.ask(SALVAGE_PROMPT.format(
                topic=topic, reasons="\n".join(f"- {r}" for r in rec["reasons"]) or "- (none)",
                niche=niche or "(none)")))
            new = research.accept(data.get("topic"), known + added)
        except Exception as exc:
            if gp.error_kind(exc) in STOP:
                rec["salvage"] = "pending"
                raise
            print(f"  salvage of '{topic}' failed ({exc})")
            continue
        if new:
            added.append(new)
            h["salvage_of"][new] = topic
            rec["new_topic"] = new
    research.add(added)
    return added


# ---------- run outcome and alerts ----------
CONFIG_HELP = """The Gemini API refused the key or the model, so the hourly run is paused.

Fix (phone):
1. Open github.com/{repo} > Settings > Secrets and variables > Actions.
2. Under Secrets, tap GEMINI_API_KEY > Update, paste a working key from aistudio.google.com/apikey, tap Update secret.
3. Under Variables, if GEMINI_MODEL is set, check that the model name is right (or delete it to use the default).
4. Actions tab > Hourly product run > Run workflow, to try again now.
This issue closes itself after the next run that works."""

QUOTA_HELP = """The Gemini free quota was hit {n} times in a row, so runs pause up to 6 hours at a time.
This usually fixes itself after the daily quota reset. If it lasts more than a day, lower the
daily cap: Settings > Secrets and variables > Actions > Variables > DAILY_CAP (for example 20).
This issue closes itself after the next run that works."""

FAILED_HELP = """{n} hourly runs in a row made no product. Last error:
{last}

The pipeline keeps retrying and parks topics that keep failing. If this lasts, ask Claude in
chat to "check the hourly run" (it can read the run logs). This issue closes itself after the
next run that works."""

QUEUE_HELP = """No unused topics are left and topic research found none, so no products are being made.
Ask Claude in chat to add topics, or widen niche.txt."""

BACKLOG_HELP = """{n} products are waiting for review, so the hourly run is paused (BACKLOG_MAX).
Say "run the weekly task" in chat to review them."""


def run_ok(h: dict) -> None:
    """A run published or rejected something: the pipeline works. If the same run was then
    stopped (quota or config), the pause and its alert stay."""
    h["failed_runs"] = 0
    if cooling(h):
        return
    h["quota_stops"] = 0
    h["cooldown_until"] = None
    h.pop("cooldown_reason", None)
    h.pop("last_error", None)
    clear_alert(h)


def run_failed(h: dict, last_error: str) -> None:
    h["failed_runs"] += 1
    h["last_error"] = last_error[:300]
    if h["failed_runs"] >= ALERT_AFTER:
        raise_alert(h, "failed", FAILED_HELP.format(n=h["failed_runs"], last=last_error[:300]))


def raise_alert(h: dict, key: str, text: str) -> None:
    """Open one alert issue (or comment on the open one if the reason changed)."""
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    text = text.replace("{repo}", repo or "<your repo>")
    title = f"Pipeline alert: {ALERT_TITLES.get(key, key)}"
    cur = h.get("alert")
    if cur and cur.get("key") == key and (cur.get("number") or not os.environ.get("GITHUB_TOKEN")):
        return  # already raised (an issue that failed to open is tried again)
    if cur and cur.get("number"):
        _gh("POST", f"/issues/{cur['number']}/comments", {"body": f"**{title}**\n\n{text}"})
        h["alert"] = {**cur, "key": key}
    else:
        made = _gh("POST", "/issues", {"title": title, "body": text})
        h["alert"] = {"key": key, "number": (made or {}).get("number"),
                      "since": now().strftime("%Y-%m-%d %H:%M")}
    url = f"https://github.com/{repo}/issues/{h['alert']['number']}" if h["alert"].get(
        "number") and repo else ""
    notify.send(f"**{title}**\n{text[:1500]}\n{url}".strip())


def clear_alert(h: dict) -> None:
    cur = h.get("alert")
    if not cur:
        return
    if cur.get("number"):
        _gh("POST", f"/issues/{cur['number']}/comments",
            {"body": "Recovered: the hourly run made or reviewed products again. Closing."})
        _gh("PATCH", f"/issues/{cur['number']}", {"state": "closed"})
    notify.send(f"**Pipeline recovered** ({ALERT_TITLES.get(cur.get('key'), cur.get('key'))})")
    h["alert"] = None


ALERT_TITLES = {"config": "Gemini key or model refused", "quota": "Gemini quota keeps running out",
                "failed": "runs keep failing", "queue": "no topics left",
                "backlog": "review backlog full"}


def _gh(method: str, path: str, body: dict):
    """GitHub REST call with the workflow's token. Never raises; None on any failure."""
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        print(f"no GITHUB_TOKEN; GitHub {method} {path} skipped")
        return None
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}{path}", json.dumps(body).encode(), method=method,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "User-Agent": "checklist-pipeline/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.load(resp)
    except Exception as exc:  # never print the token
        print(f"GitHub {method} {path} failed ({type(exc).__name__})")
        return None


def summary(h: dict) -> str:
    bits = [f"{h['llm_calls'].get('count', 0) + gp.CALLS} LLM calls today"]
    if h["parked"]:
        bits.append(f"{len(h['parked'])} topics parked")
    pend = sum(1 for r in h["rejections"].values() if r.get("salvage") == "pending")
    if pend:
        bits.append(f"{pend} rejected topics queued for a second chance")
    if cooling(h):
        bits.append(f"paused until {h['cooldown_until']} ({h.get('cooldown_reason', '')[:60]})")
    if h.get("alert"):
        bits.append(f"alert open: {ALERT_TITLES.get(h['alert']['key'], h['alert']['key'])}")
    return "- health: " + ", ".join(bits)


if __name__ == "__main__":
    h = load()
    print(summary(h))
    for t, p in h["parked"].items():
        print(f"  parked since {p['date']}: {t} ({p['reason'][:100]})")
