#!/usr/bin/env python3
"""Post a message to a Discord channel through an incoming webhook. Stdlib only.

The webhook URL is a secret: it comes only from the DISCORD_WEBHOOK_URL environment variable
(a GitHub Actions secret) and is never printed or committed. No URL means nothing is sent.
Sending never raises, so a Discord outage cannot break the weekly run.

  python notify.py issue    # forward a GitHub issue (ISSUE_TITLE, ISSUE_BODY, ISSUE_URL env)
  python notify.py text "message"   # post one plain message (used when a workflow breaks)
"""
import json
import os
import sys
import urllib.request

LIMIT = 1900  # Discord allows 2000 characters per message


def send(text: str) -> bool:
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not url:
        print("DISCORD_WEBHOOK_URL not set; Discord message skipped")
        return False
    body = {"content": text[:LIMIT], "allowed_mentions": {"parse": []}}  # never ping anyone
    req = urllib.request.Request(
        url, json.dumps(body).encode(),
        {"Content-Type": "application/json", "User-Agent": "checklist-pipeline/1.0"})
    try:
        urllib.request.urlopen(req, timeout=20).read()
        return True
    except Exception as exc:  # do not print the URL or the exception text (may contain it)
        print(f"Discord post failed ({type(exc).__name__})")
        return False


def run_report(date: str, lines: list) -> str:
    """Message for one workflow run, from the digest lines it just wrote."""
    return f"**Weekly run {date}**\n" + "\n".join(l[:280] for l in lines)


def issue_report(title: str, body: str, url: str) -> str:
    tail = f"\n{url}"
    return f"**{title}**\n" + (body or "")[:LIMIT - len(title) - len(tail) - 10] + tail


if __name__ == "__main__":
    if sys.argv[1:] == ["issue"]:
        ok = send(issue_report(os.environ.get("ISSUE_TITLE", ""), os.environ.get("ISSUE_BODY", ""),
                               os.environ.get("ISSUE_URL", "")))
        sys.exit(0 if ok else 1)
    if len(sys.argv) == 3 and sys.argv[1] == "text":
        sys.exit(0 if send(sys.argv[2]) else 1)
    sys.exit("usage: python notify.py issue | text MESSAGE")
