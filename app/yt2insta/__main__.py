"""Command line:

    python -m yt2insta            keeps watching the channel (default)
    python -m yt2insta check      tests the settings without posting anything
    python -m yt2insta once       checks the channel one time and exits
    python -m yt2insta post URL   reposts one specific Short now (good for a first test)
    python -m yt2insta history    shows what was posted
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from . import youtube
from .config import Config
from .service import Reposter

ROOT = Path(__file__).resolve().parents[2]  # the yt2insta folder (holds .env)


def make_logger(data_dir: Path):
    data_dir.mkdir(parents=True, exist_ok=True)
    log_file = data_dir / "yt2insta.log"

    def log(message: str) -> None:
        line = f"[{datetime.now():%d/%m %H:%M}] {message}"
        print(line, flush=True)
        with log_file.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    return log


def video_id_from(text: str) -> str:
    match = re.search(r"(?:shorts/|v=|youtu\.be/)([0-9A-Za-z_-]{11})", text)
    if match:
        return match.group(1)
    if re.fullmatch(r"[0-9A-Za-z_-]{11}", text.strip()):
        return text.strip()
    raise SystemExit(f"Could not read this video link: {text}")


def cmd_check(config: Config, log) -> int:
    ok = True
    for problem in config.problems():
        log(f"MISSING: {problem}")
        ok = False
    if not ok:
        return 1
    reposter = Reposter(config, log=log)
    try:
        channel_id = reposter.channel_id()
        uploads = youtube.latest_uploads(channel_id)
        log(f"YouTube OK: channel {channel_id}, {len(uploads)} recent videos in the feed.")
        for video in uploads[:3]:
            log(f"   - {video.title}")
    except Exception as error:
        log(f"YouTube problem: {error}")
        ok = False
    try:
        account = reposter.prepare_account()
        via = f" via Facebook Page '{account.page_name}'" if account.page_name else ""
        log(f"Instagram OK: account @{account.username} (id {account.user_id}){via}.")
        if reposter.instagram.facebook:
            log("   Facebook token: videos are uploaded straight from this PC (no temporary address needed).")
            try:
                info = reposter.instagram.token_info()
                expires = info.get("expires_at") or 0
                if expires:
                    log(f"   Warning: this token expires on {datetime.fromtimestamp(expires):%d/%m/%Y %H:%M}. "
                        "Extend it as in step 3 of the README to get one that never expires.")
                else:
                    log("   Token never expires.")
                scopes = info.get("scopes") or []
                can_publish = any(x in scopes for x in ("instagram_content_publish", "instagram_business_content_publish"))
                if scopes and not can_publish:
                    log("   Warning: the token has no permission to publish (instagram_business_content_publish). "
                        "Add it to the app's configuration and create the token again.")
                    ok = False
            except Exception:
                pass
        quota = reposter.instagram.publishing_quota()
        if quota:
            total = (quota.get("config") or {}).get("quota_total", "?")
            log(f"   API posts in the last 24 h: {quota.get('quota_usage', 0)} of {total}.")
    except Exception as error:
        log(f"Instagram problem: {error}")
        ok = False
    log("All good!" if ok else "Fix the items above and run check again.")
    return 0 if ok else 1


def cmd_diagnose(config: Config, log) -> int:
    """Looks into why captions go missing. Changes only the caption of the newest reposted Reel."""
    reposter = Reposter(config, log=log)
    ig = reposter.instagram
    account = reposter.prepare_account()
    log(f"Account @{account.username} ({account.user_id}), host {'graph.facebook.com' if ig.facebook else 'graph.instagram.com'}")
    if ig.facebook:
        try:
            info = ig.token_info()
            log(f"Token: type={info.get('type')} app={info.get('application')} valid={info.get('is_valid')}")
            log(f"Token permissions: {', '.join(info.get('scopes') or []) or '(none listed)'}")
        except Exception as error:
            log(f"Token info failed: {error}")
    try:
        for media in ig.recent_media():
            caption = (media.get("caption") or "").replace("\n", " / ")[:60]
            log(f"Recent: {media.get('timestamp', '')[:16]} {media.get('media_product_type')} "
                f"{media.get('permalink')} caption={caption!r}")
    except Exception as error:
        log(f"Reading recent posts failed: {error}")
    rows = [r for r in reposter.store.history(50) if r["status"] == "posted" and r["ig_media_id"]]
    if not rows:
        log("No reposted Reel to test with.")
        return 0
    row = rows[0]
    log(f"Trying to set the caption of {row['permalink'] or row['ig_media_id']} through the API...")
    try:
        result = ig.set_caption(row["ig_media_id"], "Teste de legenda do yt2insta (editada pela API)")
        log(f"Answer: {result}")
    except Exception as error:
        log(f"Answer: {error}")
    after = ig.media_info(row["ig_media_id"])
    log(f"Caption now: {after.get('caption')!r}")
    return 0


def cmd_run(config: Config, log, once: bool) -> int:
    problems = config.problems()
    if problems:
        for problem in problems:
            log(f"MISSING: {problem}")
        log("Run 'check' after filling in the .env file.")
        return 1
    reposter = Reposter(config, log=log)
    while True:
        try:
            reposter.prepare_account()
            break
        except Exception as error:
            log(f"Instagram problem: {error}")
            if once:
                return 1
            log(f"Trying again in {config.check_every_minutes} min (the window can stay open).")
            time.sleep(config.check_every_minutes * 60)
    if not once:
        log(f"Watching the channel every {config.check_every_minutes} min. Close this window to stop.")
    while True:
        try:
            reposter.refresh_token_if_due()
            posted = reposter.check_once()
            if posted:
                log(f"{posted} Short(s) posted in this round.")
        except Exception as error:
            log(f"Error in this check (will try again next time): {error}")
        if once:
            return 0
        time.sleep(config.check_every_minutes * 60)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="yt2insta", description="Reposts YouTube Shorts as Instagram Reels.")
    parser.add_argument("command", nargs="?", default="run", choices=["run", "check", "once", "post", "history", "diagnose"])
    parser.add_argument("url", nargs="?", help="Short link (only for 'post')")
    parser.add_argument("--caption", help="use this caption instead (only for 'post', good for tests)")
    parser.add_argument("--env", default=str(ROOT / ".env"), help="settings file")
    args = parser.parse_args(argv)

    env_path = Path(args.env)
    if not env_path.exists():
        print(f"Could not find {env_path}. Copy config.example.env to .env and fill it in.")
        return 1
    config = Config.load(env_path)
    log = make_logger(config.data_dir)

    if args.command == "check":
        return cmd_check(config, log)
    if args.command in {"run", "once"}:
        return cmd_run(config, log, once=args.command == "once")
    if args.command == "diagnose":
        return cmd_diagnose(config, log)
    if args.command == "history":
        rows = Reposter(config, log=log).store.history()
        if not rows:
            print("No Shorts reposted yet.")
        for row in rows:
            print(f"{row['updated_at'][:16]}  {row['status']:<9}  {row['title'][:50]:<50}  {row['permalink'] or row['error'][:80]}")
        return 0
    if args.command == "post":
        if not args.url:
            print("Use: post https://www.youtube.com/shorts/XXXXXXXXXXX")
            return 1
        problems = [p for p in config.problems() if "YOUTUBE" not in p]
        if problems:
            for problem in problems:
                log(f"MISSING: {problem}")
            return 1
        reposter = Reposter(config, log=log)
        try:
            reposter.prepare_account()
        except Exception as error:
            log(f"Instagram problem: {error}")
            return 1
        return 0 if reposter.repost(video_id_from(args.url), caption_override=args.caption) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
