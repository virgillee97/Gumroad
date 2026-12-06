"""YouTube Data API v3 uploader. Stdlib only.

Credentials come only from environment variables (GitHub Actions secrets), never from files:
YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN. Nothing here prints a token or a secret.
Any error is raised as YouTubeError with a kind the caller acts on:
  config    - login refused (bad or revoked refresh token, wrong client): stop and alert
  quota     - daily API quota or upload limit reached: stop until tomorrow
  rejected  - YouTube refused this video's metadata (400): do not retry this video
  transient - network or 5xx: try again next run
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = ("https://www.googleapis.com/upload/youtube/v3/videos"
              "?uploadType=resumable&part=snippet,status")
API = "https://www.googleapis.com/youtube/v3"
EDUCATION = "27"   # YouTube category id


def SYNTHETIC() -> bool:
    """YouTube's "altered or synthetic content" label is meant for realistic content. A cartoon
    with an AI narrator is not realistic, so it is off unless SHORTS_SYNTHETIC=true."""
    return os.environ.get("SHORTS_SYNTHETIC", "false").lower() in ("1", "true", "yes")


class YouTubeError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def configured() -> bool:
    return all(os.environ.get(k) for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"))


def _kind(exc: urllib.error.HTTPError, detail: str) -> str:
    if exc.code in (401,) or "invalid_grant" in detail or "invalid_client" in detail:
        return "config"
    if exc.code == 403 and any(r in detail for r in ("quotaExceeded", "uploadLimitExceeded",
                                                     "rateLimitExceeded", "dailyLimitExceeded")):
        return "quota"
    if exc.code == 403:
        return "config"     # forbidden: scope, channel or project problem the owner must fix
    if exc.code == 400:
        return "rejected"
    if exc.code == 429:
        return "quota"
    return "transient"


def _call(req: urllib.request.Request, timeout=60):
    """Returns (response headers, parsed JSON or None)."""
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.headers, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read()[:500].decode("utf-8", "replace")
        except Exception:
            detail = ""
        raise YouTubeError(_kind(exc, detail), f"HTTP {exc.code}: {detail[:300]}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise YouTubeError("transient", f"network: {type(exc).__name__}") from None


def access_token() -> str:
    body = urllib.parse.urlencode({
        "client_id": os.environ["YT_CLIENT_ID"], "client_secret": os.environ["YT_CLIENT_SECRET"],
        "refresh_token": os.environ["YT_REFRESH_TOKEN"], "grant_type": "refresh_token"}).encode()
    _, data = _call(urllib.request.Request(TOKEN_URL, body, method="POST"))
    if not data or "access_token" not in data:
        raise YouTubeError("config", "no access token returned")
    return data["access_token"]


def upload(path: Path, title: str, description: str, tags: list, privacy: str) -> str:
    """Upload one video. Returns the YouTube video id."""
    token = access_token()
    meta = {"snippet": {"title": title, "description": description, "tags": tags,
                        "categoryId": EDUCATION, "defaultLanguage": "en"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False,
                       "containsSyntheticMedia": SYNTHETIC(), "embeddable": True,
                       "license": "youtube"}}
    data = Path(path).read_bytes()
    init = urllib.request.Request(UPLOAD_URL, json.dumps(meta).encode(), method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(len(data))})
    headers, _ = _call(init)
    location = headers.get("Location")
    if not location:
        raise YouTubeError("transient", "upload session has no Location header")
    put = urllib.request.Request(location, data, method="PUT", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "video/mp4"})
    _, body = _call(put, timeout=600)
    if not body or not body.get("id"):
        raise YouTubeError("transient", "upload finished without a video id")
    return body["id"]


def video_status(video_ids: list) -> dict:
    """{id: status dict} for videos that still exist (a removed video is missing)."""
    token = access_token()
    q = urllib.parse.urlencode({"part": "status", "id": ",".join(video_ids)})
    _, data = _call(urllib.request.Request(f"{API}/videos?{q}",
                                           headers={"Authorization": f"Bearer {token}"}))
    return {it["id"]: it.get("status", {}) for it in (data or {}).get("items", [])}
