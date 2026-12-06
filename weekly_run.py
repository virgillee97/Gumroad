#!/usr/bin/env python3
"""Weekly batch: pick unused topics from topics.txt, generate, validate, render.

Env vars:
  PRODUCTS_PER_RUN  how many products to make per run (default 3, also the safety cap)
  DAILY_CAP         most products made per UTC day across all runs (default 50)
  BACKLOG_MAX       stop making products while this many wait for the owner's review (default 100)
  SLEEP_SECONDS     pause after every LLM call (default 15, applied in gp.ask)
  QA_MIN_OVERALL    minimum judge average to publish (default 3.8)
Products must pass qa.gate(). Quality rejections are recorded in state.json["rejected"];
API/JSON errors are not, so the topic is retried next run.
Exits non-zero if nothing was published and nothing was rejected (all errors).
"""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import design
import generate_product as gp
import listing
import lessons
import notify
import qa
import research

TOPICS = Path("topics.txt")
STATE = Path("state.json")
DIGEST = Path("digest.md")
PER_RUN = int(os.environ.get("PRODUCTS_PER_RUN") or 3)
DAILY_CAP = int(os.environ.get("DAILY_CAP") or 50)
BACKLOG_MAX = int(os.environ.get("BACKLOG_MAX") or 100)
DAILY = Path("daily.json")
PENDING = Path("pending_review.md")
MAX_ATTEMPTS = 3
QUEUE_TARGET = 10  # refill the topic queue up to this many unused topics


def load_topics() -> list:
    if not TOPICS.exists():
        sys.exit("topics.txt not found")
    lines = [l.strip() for l in TOPICS.read_text(encoding="utf-8").splitlines()]
    human = [l for l in lines if l and not l.startswith("#")]
    return human + [t for t in research.auto_topics() if t not in human]


def load_state() -> dict:
    if STATE.exists():
        state = json.loads(STATE.read_text(encoding="utf-8"))
    else:
        state = {}
    state.setdefault("done", [])
    state.setdefault("rejected", [])  # old state files only had "done"
    return state


def made_today(stamp: str) -> int:
    if DAILY.exists():
        d = json.loads(DAILY.read_text(encoding="utf-8"))
        if d.get("date") == stamp:
            return int(d.get("count", 0))
    return 0


def count_made(stamp: str, n: int) -> None:
    DAILY.write_text(json.dumps({"date": stamp, "count": made_today(stamp) + n}), encoding="utf-8")


def pipeline_verdict(report: dict, pdf: Path) -> str:
    """Pipeline-side verdict only. The owner's chat task still does the independent review and
    the official-source checks; nothing is Ready until then."""
    why = []
    if report.get("overall", 0) < 4.0:
        why.append(f"score {report.get('overall')} < 4.0")
    if not (report.get("audit") or {}).get("passed"):
        why.append("audit not passed")
    if report.get("sensitive"):
        why.append("sensitive topic")
    for ext, label in ((".cover.png", "cover"), (".listing.md", "listing")):
        if not pdf.with_name(pdf.stem + ext).exists():
            why.append(f"no {label}")
    return "pipeline-ready" if not why else "HOLD: " + ", ".join(why)


def unreviewed() -> list:
    """Made by the pipeline (has `made`), passed, and not yet marked `reviewed` by the chat task."""
    out = []
    for q in sorted(gp.OUT_DIR.glob("*.qa.json")) if gp.OUT_DIR.exists() else []:
        r = json.loads(q.read_text(encoding="utf-8"))
        if r.get("status") == "passed" and r.get("made") and not r.get("reviewed"):
            out.append((q.name[:-len(".qa.json")], r))
    return out


def write_pending() -> int:
    rows = unreviewed()
    body = ["# Waiting for review", "",
            "Made by the pipeline, not yet reviewed in chat. Say \"run the weekly task\" to review.", ""]
    for name, r in rows:
        pdf = gp.OUT_DIR / f"{name}.pdf"
        body.append(f"- {name} | {r.get('overall')} | {pipeline_verdict(r, pdf)}")
    PENDING.write_text("\n".join(body) + "\n", encoding="utf-8")
    return len(rows)


def make_product(topic: str):
    """Ask the LLM, validate, retry. Returns a product dict or None."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            product = gp.parse_json(gp.ask(gp.build_prompt(topic)))
            problems = gp.validate(product, need_trackers=gp.is_tracker(topic))
            if not problems:
                return product
            print(f"  attempt {attempt}: rejected ({'; '.join(problems)})")
        except Exception as exc:  # network, rate limit, bad JSON
            print(f"  attempt {attempt}: error ({exc})")
    return None


def save(product: dict, report: dict) -> Path:
    gp.OUT_DIR.mkdir(exist_ok=True)
    slug = gp.slugify(product["title"])
    path, n = gp.OUT_DIR / f"{slug}.pdf", 2
    while path.exists():
        path = gp.OUT_DIR / f"{slug}-{n}.pdf"
        n += 1
    gp.render(product, path)
    path.with_suffix(".json").write_text(json.dumps(product, indent=2), encoding="utf-8")
    path.with_suffix(".qa.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return path


def save_listing(product: dict, topic: str, path: Path) -> bool:
    """Best effort: a listing failure must not block an already-approved product."""
    try:
        text = listing.to_markdown(listing.make_listing(product, topic))
    except Exception as exc:
        print(f"  listing failed ({exc}); PDF kept, write the listing by hand")
        return False
    path.with_suffix(".listing.md").write_text(text, encoding="utf-8")
    return True


def save_cover(path: Path) -> bool:
    """Best effort: <name>.cover.png, a landscape store cover with two real pages of the PDF
    (design.make_cover). If that fails, page 1 of the PDF instead. Needs poppler's pdftoppm."""
    try:
        design.make_cover(path, path.with_name(path.stem + ".cover.png"))
        return True
    except Exception as exc:
        print(f"  store cover failed ({exc}); using page 1")
    exe = shutil.which("pdftoppm")
    if not exe:
        print("  no pdftoppm; cover skipped")
        return False
    try:
        subprocess.run([exe, "-png", "-r", "80", "-f", "1", "-l", "1", "-singlefile",
                        str(path), str(path.with_suffix(".cover"))],
                       check=True, capture_output=True, timeout=60)
        return True
    except Exception as exc:
        print(f"  cover failed ({exc})")
        return False


def ensure_calendars(now=None) -> list:
    """From October, make next year's calendars (code only, no LLM) if they are missing.
    The audit backlog then audits them like any other product."""
    import calendars
    if os.environ.get("MAKE_CALENDARS", "1") == "0":
        return []
    now = now or datetime.now(timezone.utc)
    year = now.year + 1 if now.month >= 10 else now.year if now.month == 1 else None
    if not year:
        return []
    try:
        made = calendars.make_all(year, gp.OUT_DIR, cover=save_cover)
    except Exception as exc:
        print(f"  calendars failed ({exc}); will retry")
        return [f"- CALENDAR ERROR (will retry) | {str(exc)[:120]}"]
    return [f"- CALENDAR MADE | {p.name} (audit follows)" for p in made]


def audit_backlog(limit: int = 5) -> list:
    """Audit passed products made before the audit existed (verdict only, no rewrite).

    A product whose text was edited by hand (`manual_edit` in its .qa.json) is first scored
    again by the judge, since its old score described the old text. If it no longer passes
    the quality gate it becomes rejected and is not audited."""
    lines = []
    for qa_path in sorted(gp.OUT_DIR.glob("*.qa.json")):
        if len(lines) >= limit:
            break
        report = json.loads(qa_path.read_text(encoding="utf-8"))
        name = qa_path.name[:-len(".qa.json")]
        prod_path = gp.OUT_DIR / f"{name}.json"
        old = report.get("audit")  # re-run only missing audits and passes of an older version
        if (report.get("status") != "passed" or not prod_path.exists()
                or (old and (not old["passed"] or old.get("version") == qa.AUDIT_VERSION))):
            continue
        edit = report.get("manual_edit")
        try:
            product = json.loads(prod_path.read_text(encoding="utf-8"))
            topic = name.replace("-", " ")
            if edit and not edit.get("rejudged"):
                ev = qa.evaluate(product, topic)
                report.update({k: ev[k] for k in ("passed", "overall", "scores",
                                                  "rule_problems", "judge_problems")})
                edit["rejudged"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                if not ev["passed"]:
                    report["status"] = "rejected"
                    qa_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
                    top = (ev["rule_problems"] + ev["judge_problems"])[:3]
                    lines.append(f"- RESCORE FAILED {ev['overall']} | {name} | {'; '.join(top)}")
                    continue
            report["audit"] = {**qa.audit(product, topic), "revised": False}
        except Exception as exc:
            print(f"  backlog audit of {name} failed ({exc}); will retry")
            lines.append(f"- AUDIT ERROR (will retry) | {name}")
            continue
        qa_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        a = report["audit"]
        lines.append(f"- AUDIT {'PASSED' if a['passed'] else 'FAILED'} | {name}"
                     + ("" if a["passed"] else f" | {'; '.join(a['problems'][:3])}"))
    return lines


def save_rejected(product: dict, report: dict) -> None:
    """Keep the verdict of a rejected product for review (no PDF is made)."""
    d = gp.OUT_DIR / "rejected"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{gp.slugify(product['title'])}.qa.json").write_text(
        json.dumps({"product": product, **report}, indent=2), encoding="utf-8")


def main() -> None:
    state = load_state()
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    budget = min(PER_RUN, DAILY_CAP - made_today(stamp), BACKLOG_MAX - len(unreviewed()))
    if budget <= 0:
        print(f"Skipped: daily cap ({made_today(stamp)}/{DAILY_CAP}) or review backlog "
              f"({len(unreviewed())}/{BACKLOG_MAX}) reached.")
        return
    skip = set(state["done"]) | set(state["rejected"])
    pending = [t for t in load_topics() if t not in skip]
    if len(pending) < budget:  # queue is low: research new topics (best effort)
        added = research.refill(sorted(skip | set(pending)), QUEUE_TARGET - len(pending))
        if added:
            print(f"Researched {len(added)} new topic(s)")
            pending = [t for t in load_topics() if t not in skip]
    if not pending:
        print("No unused topics left. Add more lines to topics.txt.")
        return

    if os.environ.get("QA_CALIBRATE", "1") != "0":
        try:
            qa.calibrate()
        except Exception as exc:  # fail closed: a drifted or unreachable judge publishes nothing
            print(f"  judge check failed, nothing published: {exc}")
            err = f"- ERROR (will retry) | {str(exc)[:150]}"
            with DIGEST.open("a", encoding="utf-8") as f:
                f.write(f"\n## {stamp}\n{err}\n")
            notify.send(notify.run_report(stamp, [err]))
            sys.exit(1)

    lines, published, rejected, errors, items = [], 0, 0, 0, []
    for topic in pending[:budget]:
        print(f"Topic: {topic}")
        try:
            product = make_product(topic)
            if product is None:
                raise qa.QAError("generation failed after repeated attempts")
            product, report = qa.gate(product, topic)  # QAError = fail closed
            if report["status"] == "passed":  # compliance audit: laws, deadlines, fees, advice
                product, report["audit"] = qa.audit_gate(product, topic)
                if not report["audit"]["passed"]:
                    report["status"] = "rejected"
                    report["judge_problems"] = report["audit"]["problems"] + report["judge_problems"]
        except Exception as exc:  # judge outage, bad JSON, anything unexpected
            print(f"  ERROR, nothing published, will retry next run: {exc}")
            errors += 1
            lines.append(f"- ERROR (will retry) | {topic} | {str(exc)[:120]}")
            continue
        score = report["overall"]
        first = report.get("first_pass", report)
        items.append({"topic": topic, "status": report["status"], "first": first["overall"],
                      "final": score, "problems": (first["rule_problems"]
                                                   + first["judge_problems"])[:6]})
        if report["status"] == "passed":
            report["made"] = stamp
            path = save(product, report)
            state["done"].append(topic)
            published += 1
            count_made(stamp, 1)
            note = "" if save_listing(product, topic, path) else " | NO LISTING"
            note += "" if save_cover(path) else " | NO COVER"
            verdict = pipeline_verdict(report, path)
            lines.append(f"- PASSED {score} | {product['title']} ({path.name}) | {topic}{note}"
                         f" | {verdict}")
        else:
            save_rejected(product, report)
            state["rejected"].append(topic)
            rejected += 1
            top = (report["rule_problems"] + report["judge_problems"])[:3]
            lines.append(f"- REJECTED {score} | {'; '.join(top) or 'scores below threshold'}"
                         f" | {topic}")
        STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")

    lines += ensure_calendars()
    lines += audit_backlog()
    waiting = write_pending()  # after the backlog, so re-audited products show their new verdict
    if items:
        lessons.record(stamp, items)
        n = lessons.refresh()
        tr = lessons.trend()
        lines.append(f"- first-draft score this run {tr[0]}, previous runs {tr[1]}; "
                     f"{n} lessons refreshed" if tr else "- no scores recorded")
    with DIGEST.open("a", encoding="utf-8") as f:
        f.write(f"\n## {stamp}\n" + "\n".join(lines) + "\n")
        summary = (f"- {published} products ready, {rejected} rejected, {errors} errors, "
                   f"{len(pending)} topics were pending, "
                   f"{made_today(stamp)}/{DAILY_CAP} made today, {waiting} waiting for review")
        f.write(summary + "\n")

    notify.send(notify.run_report(stamp, lines + [summary]))
    print(f"Done: {published} published, {rejected} rejected, {errors} errors.")
    if not published and not rejected:
        sys.exit(1)


if __name__ == "__main__":
    main()
