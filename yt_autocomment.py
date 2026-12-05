"""YTAutoComment: post a fixed comment on every new upload to your YouTube channel.

Run modes:
    python yt_autocomment.py --auth      One-time browser sign-in. Saves token.json.
    python yt_autocomment.py             Check for new public uploads and comment on them.
    python yt_autocomment.py --dry-run   Show what would be commented on, without posting.

On the very first run (no state.json yet) the script records every video already on
the channel as "seen" and posts nothing, so only uploads made after setup get a comment.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "config.json"
CLIENT_SECRET_FILE = BASE_DIR / "client_secret.json"
TOKEN_FILE = BASE_DIR / "token.json"
STATE_FILE = BASE_DIR / "state.json"
LOG_FILE = BASE_DIR / "yt_autocomment.log"

# force-ssl is the scope YouTube requires for posting comments.
SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]

log = logging.getLogger("yt_autocomment")


# --------------------------------------------------------------------------- setup

def setup_logging() -> None:
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    file_handler = RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    file_handler.setFormatter(fmt)
    log.addHandler(file_handler)
    # pythonw.exe (used by the scheduled task) has no console.
    if sys.stdout is not None:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(fmt)
        log.addHandler(console)


def load_json(path: Path, default):
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    tmp.replace(path)  # atomic, so a crash can't leave a half-written state file


def load_config() -> dict:
    config = load_json(CONFIG_FILE, None)
    if not config or not str(config.get("comment_text", "")).strip():
        raise SystemExit(f"config.json is missing or has an empty comment_text: {CONFIG_FILE}")
    config.setdefault("max_videos_checked_per_run", 25)
    return config


# --------------------------------------------------------------------------- auth

def run_auth_flow() -> Credentials:
    if not CLIENT_SECRET_FILE.exists():
        raise SystemExit(
            f"client_secret.json not found in {BASE_DIR}\n"
            "Download it from Google Cloud Console (OAuth client, type 'Desktop app') "
            "and save it there with that exact name. See README.md."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET_FILE), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    log.info("Signed in. Token saved to %s", TOKEN_FILE.name)
    return creds


def get_credentials() -> Credentials:
    if not TOKEN_FILE.exists():
        raise SystemExit("Not signed in yet. Run:  python yt_autocomment.py --auth")
    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if creds.valid:
        return creds
    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError as e:
            raise SystemExit(
                f"Sign-in has expired or was revoked ({e}). Run:  python yt_autocomment.py --auth\n"
                "If this keeps happening every 7 days, set the Google Cloud app's "
                "publishing status to 'In production' (see README.md)."
            )
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
        return creds
    raise SystemExit("Saved sign-in is unusable. Run:  python yt_autocomment.py --auth")


# --------------------------------------------------------------------------- youtube

def get_channel(youtube) -> tuple[str, str, str]:
    """Return (channel_id, channel_title, uploads_playlist_id) for the signed-in account."""
    resp = youtube.channels().list(part="snippet,contentDetails", mine=True).execute()
    items = resp.get("items", [])
    if not items:
        raise SystemExit("The signed-in Google account has no YouTube channel.")
    ch = items[0]
    return ch["id"], ch["snippet"]["title"], ch["contentDetails"]["relatedPlaylists"]["uploads"]


def recent_upload_ids(youtube, playlist_id: str, limit: int) -> list[str]:
    """Newest-first video IDs from the channel's uploads playlist."""
    ids: list[str] = []
    page_token = None
    while len(ids) < limit:
        resp = youtube.playlistItems().list(
            part="contentDetails",
            playlistId=playlist_id,
            maxResults=min(50, limit - len(ids)),
            pageToken=page_token,
        ).execute()
        ids += [it["contentDetails"]["videoId"] for it in resp.get("items", [])]
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return ids


def video_details(youtube, video_ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(video_ids), 50):
        resp = youtube.videos().list(part="snippet,status", id=",".join(video_ids[i:i + 50])).execute()
        for v in resp.get("items", []):
            out[v["id"]] = v
    return out


def not_ready_reason(video: dict) -> str | None:
    """Why a video should be retried later instead of commented on now, or None if ready."""
    status = video.get("status", {})
    if status.get("privacyStatus") != "public":
        return f"not public yet ({status.get('privacyStatus')})"
    if status.get("uploadStatus") not in ("processed", "uploaded"):
        return f"still processing ({status.get('uploadStatus')})"
    if video.get("snippet", {}).get("liveBroadcastContent") == "upcoming":
        return "premiere/live stream hasn't started"
    return None


def post_comment(youtube, video_id: str, text: str) -> str:
    body = {"snippet": {"videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": text}}}}
    resp = youtube.commentThreads().insert(part="snippet", body=body).execute()
    return resp["id"]


def http_error_reason(err: HttpError) -> str:
    try:
        return json.loads(err.content)["error"]["errors"][0]["reason"]
    except Exception:
        return str(err.resp.status)


# --------------------------------------------------------------------------- main run

def run(dry_run: bool) -> int:
    config = load_config()
    youtube = build("youtube", "v3", credentials=get_credentials(), cache_discovery=False)

    state = load_json(STATE_FILE, None)
    channel_id, channel_title, uploads = get_channel(youtube)

    if state is None or state.get("channel_id") != channel_id:
        # First run (or a different channel): baseline existing videos, post nothing.
        existing = recent_upload_ids(youtube, uploads, 500)
        state = {
            "channel_id": channel_id,
            "channel_title": channel_title,
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "videos": {vid: {"status": "baseline"} for vid in existing},
        }
        if not dry_run:
            save_json(STATE_FILE, state)
        log.info(
            "First run for channel '%s'. Recorded %d existing videos as already handled; "
            "only uploads from now on will get the comment.", channel_title, len(existing)
        )
        return 0

    candidates = [
        vid for vid in recent_upload_ids(youtube, uploads, int(config["max_videos_checked_per_run"]))
        if vid not in state["videos"]
    ]
    if not candidates:
        log.info("No new uploads.")
        return 0

    details = video_details(youtube, candidates)
    text = config["comment_text"]
    posted = 0

    for vid in candidates:
        video = details.get(vid)
        if video is None:
            log.info("%s: not visible to the API yet, will retry.", vid)
            continue
        title = video["snippet"].get("title", "")
        reason = not_ready_reason(video)
        if reason:
            log.info("%s '%s': %s, will retry.", vid, title, reason)
            continue
        if dry_run:
            log.info("[dry run] Would comment on %s '%s'.", vid, title)
            continue
        try:
            comment_id = post_comment(youtube, vid, text)
        except HttpError as e:
            reason = http_error_reason(e)
            if reason == "commentsDisabled":
                log.warning("%s '%s': comments are turned off, skipping for good.", vid, title)
                state["videos"][vid] = {"status": "comments_disabled", "title": title}
                save_json(STATE_FILE, state)
                continue
            if reason in ("quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"):
                log.error("YouTube API quota hit (%s). Stopping until the next run.", reason)
                break
            log.error("%s '%s': posting failed (%s), will retry next run. %s", vid, title, reason, e)
            continue
        state["videos"][vid] = {
            "status": "commented",
            "title": title,
            "comment_id": comment_id,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        save_json(STATE_FILE, state)  # save after each post so a crash can't cause a double post
        posted += 1
        log.info("Commented on %s '%s' (https://youtu.be/%s).", vid, title, vid)

    log.info("Done. %d comment(s) posted.", posted)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Comment on every new upload to your YouTube channel.")
    parser.add_argument("--auth", action="store_true", help="sign in with Google (first-time setup)")
    parser.add_argument("--dry-run", action="store_true", help="show what would happen without posting")
    args = parser.parse_args()

    setup_logging()
    try:
        if args.auth:
            creds = run_auth_flow()
            youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
            _, title, _ = get_channel(youtube)
            log.info("Signed in as channel: %s", title)
            return 0
        return run(args.dry_run)
    except SystemExit as e:
        if isinstance(e.code, str):
            log.error(e.code)
            return 1
        raise
    except HttpError as e:
        log.error("YouTube API error: %s", e)
        return 1
    except Exception:
        log.exception("Unexpected error")
        return 1


if __name__ == "__main__":
    sys.exit(main())
