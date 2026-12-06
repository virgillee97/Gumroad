#!/usr/bin/env python3
"""Weekly batch: pick unused topics from topics.txt, generate, validate, render.

Env vars:
  PRODUCTS_PER_RUN  how many products to make per run (default 3, also the safety cap)
  DAILY_CAP         most products made per UTC day across all runs (default 10, matches the Gumroad limit of 10 new products a day)
  BACKLOG_MAX       stop making products while this many wait for the owner's review (default 100)
  SLEEP_SECONDS     pause after every LLM call (default 15, applied in gp.ask)
  QA_MIN_OVERALL    minimum judge average to publish (default 3.8)
Products must pass qa.gate(). Quality rejections are recorded in state.json["rejected"];
API/JSON errors are not, so the topic is retried next run (and parked after a few failures).
harness.py keeps the run healthy: quota/config stops with a cooldown, topic parking, second
chances for rejected topics, alerts. Exits non-zero if nothing was published and nothing was
rejected (all errors); a quota stop or a skipped run exits zero.
"""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import design
import harness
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
DAILY_CAP = int(os.environ.get("DAILY_CAP") or 10)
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
            if gp.error_kind(exc) in harness.STOP:
                raise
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
            if gp.error_kind(exc) in harness.STOP:
                raise
            print(f"  backlog audit of {name} failed ({exc}); will retry")
            lines.append(f"- AUDIT ERROR (will retry) | {name}")
            continue
        qa_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        a = report["audit"]
        lines.append(f"- AUDIT {'PASSED' if a['passed'] else 'FAILED'} | {name}"
                     + ("" if a["passed"] else f" | {'; '.join(a['problems'][:3])}"))
    return lines


def repair_outputs(limit: int = 3) -> list:
    """Self-repair: a passed, audit-passed product missing its PDF, cover or listing gets it
    rebuilt (PDF and cover without the LLM; a listing costs one call). At most `limit` fixes."""
    lines = []
    for qa_path in sorted(gp.OUT_DIR.glob("*.qa.json")) if gp.OUT_DIR.exists() else []:
        if len(lines) >= limit:
            break
        report = json.loads(qa_path.read_text(encoding="utf-8"))
        name = qa_path.name[:-len(".qa.json")]
        prod_path = gp.OUT_DIR / f"{name}.json"
        if (report.get("status") != "passed" or not (report.get("audit") or {}).get("passed")
                or not prod_path.exists()):
            continue
        pdf, fixed = gp.OUT_DIR / f"{name}.pdf", []
        product = json.loads(prod_path.read_text(encoding="utf-8"))
        if not pdf.exists():
            gp.render(product, pdf)
            fixed.append("pdf")
        if not pdf.with_name(name + ".cover.png").exists() and save_cover(pdf):
            fixed.append("cover")
        if not pdf.with_name(name + ".listing.md").exists() and save_listing(
                product, report.get("topic") or name.replace("-", " "), pdf):
            fixed.append("listing")
        if fixed:
            lines.append(f"- REPAIRED | {name} | rebuilt {', '.join(fixed)}")
    return lines


def stage(name: str, fn, health: dict, needs_llm: bool = True) -> list:
    """Run one after-work stage. A crash here is reported, never lost; quota/config stops."""
    if needs_llm and harness.cooling(health):
        return []
    try:
        return fn() or []
    except Exception as exc:
        kind = gp.error_kind(exc)
        if kind in harness.STOP:
            return [harness.halt(health, kind, exc)]
        print(f"  stage {name} failed ({exc}); will retry next run")
        return [f"- STAGE ERROR (will retry) | {name} | {str(exc)[:120]}"]


def save_rejected(product: dict, report: dict) -> None:
    """Keep the verdict of a rejected product for review (no PDF is made)."""
    d = gp.OUT_DIR / "rejected"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{gp.slugify(product['title'])}.qa.json").write_text(
        json.dumps({"product": product, **report}, indent=2), encoding="utf-8")


def main() -> None:
    health = harness.load()
    try:
        run(health)
    except SystemExit:
        raise
    except Exception as exc:  # a crash still counts towards the failed-run alert
        harness.run_failed(health, f"crash: {type(exc).__name__}: {exc}")
        raise
    finally:
        harness.save(health)


def run(health: dict) -> None:
    if os.environ.get("FORCE_RUN") == "true" and harness.cooling(health):
        print("Manual run: ignoring the pause")  # e.g. the owner just fixed the key
        health["cooldown_until"] = None
    if harness.cooling(health):
        print(f"Skipped: paused until {health['cooldown_until']} "
              f"({health.get('cooldown_reason', '')}).")
        return
    state = load_state()
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    budget = min(PER_RUN, DAILY_CAP - made_today(stamp), BACKLOG_MAX - len(unreviewed()))
    if budget <= 0:
        print(f"Skipped: daily cap ({made_today(stamp)}/{DAILY_CAP}) or review backlog "
              f"({len(unreviewed())}/{BACKLOG_MAX}) reached.")
        if len(unreviewed()) >= BACKLOG_MAX:
            harness.raise_alert(health, "backlog", harness.BACKLOG_HELP.format(n=len(unreviewed())))
        # The caps limit new products only: re-scores, re-audits and repairs still run.
        lines = stage("repair", repair_outputs, health) + stage("audit backlog", audit_backlog, health)
        if lines:
            write_pending()
            _write_digest(stamp, lines + ["- daily cap or review backlog reached: no new products",
                                          harness.summary(health)])
        return
    skip = set(state["done"]) | set(state["rejected"])
    pending = harness.order([t for t in load_topics() if t not in skip], health)
    early = []  # digest lines from before the product loop
    if len(pending) < budget:  # queue is low: second chances first, then new research
        known = sorted(skip | set(pending) | set(health["parked"]))
        try:
            added = harness.salvage(health, known)
        except Exception as exc:
            added, kind = [], gp.error_kind(exc)
            early.append(harness.halt(health, kind, exc) if kind in harness.STOP
                         else f"- STAGE ERROR (will retry) | second chances | {str(exc)[:120]}")
        if added:
            print(f"Second chance for {len(added)} rejected topic(s)")
            early += [f"- SECOND CHANCE | {t} (was: {health['salvage_of'][t]})" for t in added]
        need = QUEUE_TARGET - len(pending) - len(added)
        if need > 0 and not harness.cooling(health):
            added += research.refill(known + added, need)
        if added:
            print(f"Queued {len(added)} new topic(s)")
            pending = harness.order([t for t in load_topics() if t not in skip], health)
    if harness.cooling(health):
        _write_digest(stamp, early)
        return
    if not pending:
        print("No unused topics left. Add more lines to topics.txt.")
        harness.raise_alert(health, "queue", harness.QUEUE_HELP)
        return

    if os.environ.get("QA_CALIBRATE", "1") != "0":
        try:
            qa.calibrate()
        except Exception as exc:  # fail closed: a drifted or unreachable judge publishes nothing
            kind = gp.error_kind(exc)
            if kind in harness.STOP:
                _write_digest(stamp, early + [harness.halt(health, kind, exc)])
                return
            print(f"  judge check failed, nothing published: {exc}")
            err = f"- ERROR (will retry) | {str(exc)[:150]}"
            _write_digest(stamp, early + [err])
            harness.run_failed(health, err)
            sys.exit(1)

    lines, published, rejected, errors, items = early, 0, 0, 0, []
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
            kind = gp.error_kind(exc)
            if kind in harness.STOP:  # quota or bad key: stop now, later runs wait
                lines.append(harness.halt(health, kind, exc))
                break
            print(f"  ERROR, nothing published, will retry next run: {exc}")
            errors += 1
            if harness.topic_error(health, topic, f"{kind}: {exc}"):
                lines.append(f"- PARKED after {harness.PARK_AFTER} errored runs | {topic} | "
                             f"{str(exc)[:120]}")
            else:
                lines.append(f"- ERROR (will retry) | {topic} | {str(exc)[:120]}")
            continue
        harness.topic_done(health, topic)
        score = report["overall"]
        first = report.get("first_pass", report)
        items.append({"topic": topic, "status": report["status"], "first": first["overall"],
                      "final": score, "problems": (first["rule_problems"]
                                                   + first["judge_problems"])[:6]})
        if report["status"] == "passed":
            report["made"] = stamp
            report["topic"] = topic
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
            harness.note_rejection(health, topic, report["rule_problems"] + report["judge_problems"])
            top = (report["rule_problems"] + report["judge_problems"])[:3]
            lines.append(f"- REJECTED {score} | {'; '.join(top) or 'scores below threshold'}"
                         f" | {topic}")
        STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")

    lines += stage("calendars", ensure_calendars, health, needs_llm=False)
    lines += stage("repair", repair_outputs, health)
    lines += stage("audit backlog", audit_backlog, health)
    if items:
        lessons.record(stamp, items)
        lines += stage("lessons", lambda: _lessons_line(), health)
    waiting = write_pending()  # after the backlog, so re-audited products show their new verdict
    if published or rejected:
        harness.run_ok(health)
    elif not harness.cooling(health):
        harness.run_failed(health, lines[-1] if lines else "no product made")
    summary = (f"- {published} products ready, {rejected} rejected, {errors} errors, "
               f"{len(pending)} topics were pending, "
               f"{made_today(stamp)}/{DAILY_CAP} made today, {waiting} waiting for review")
    _write_digest(stamp, lines + [summary, harness.summary(health)])
    print(f"Done: {published} published, {rejected} rejected, {errors} errors.")
    if not published and not rejected and not harness.cooling(health):
        sys.exit(1)


def _lessons_line() -> list:
    n = lessons.refresh()
    tr = lessons.trend()
    return [f"- first-draft score this run {tr[0]}, previous runs {tr[1]}; "
            f"{n} lessons refreshed" if tr else "- no scores recorded"]


def _write_digest(stamp: str, lines: list) -> None:
    if not lines:
        return
    with DIGEST.open("a", encoding="utf-8") as f:
        f.write(f"\n## {stamp}\n" + "\n".join(lines) + "\n")
    notify.send(notify.run_report(stamp, lines))


if __name__ == "__main__":
    main()
