"""The actual work: check the channel, repost new Shorts. No printing or CLI here,
so CutForge can call these functions from its own job runner later."""

from __future__ import annotations

import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from . import hosting, youtube
from .caption import build_caption
from .config import Config, update_env_file
from .instagram import Instagram, InstagramError
from .store import Store

Log = Callable[[str], None]
TOKEN_REFRESH_EVERY = timedelta(days=7)


class Reposter:
    def __init__(self, config: Config, store: Store | None = None, instagram: Instagram | None = None,
                 log: Log = print):
        self.config = config
        self.store = store or Store(config.data_dir / "yt2insta.db")
        self.instagram = instagram or Instagram(config.ig_access_token, config.ig_user_id)
        self.log = log

    # -- helpers -------------------------------------------------------------------
    def channel_id(self) -> str:
        cached_for = self.store.get("channel_input")
        if cached_for == self.config.youtube_channel and self.store.get("channel_id"):
            return self.store.get("channel_id")
        channel_id = youtube.resolve_channel_id(self.config.youtube_channel)
        self.store.set("channel_id", channel_id)
        self.store.set("channel_input", self.config.youtube_channel)
        self.store.set("baseline_done", "")  # new channel: start fresh
        return channel_id

    def refresh_token_if_due(self) -> None:
        """Instagram tokens last 60 days; renewing weekly keeps the program running forever."""
        if self.instagram.facebook:
            return  # Facebook Page tokens don't expire
        last = self.store.get("token_refreshed_at")
        if last and datetime.now(timezone.utc) - datetime.fromisoformat(last) < TOKEN_REFRESH_EVERY:
            return
        try:
            token, expires_in = self.instagram.refresh_token()
        except Exception as error:  # a brand-new token (< 24 h) can't be refreshed yet; that's fine
            retry_tomorrow = datetime.now(timezone.utc) - TOKEN_REFRESH_EVERY + timedelta(days=1)
            self.store.set("token_refreshed_at", retry_tomorrow.isoformat())
            self.log(f"Warning: could not renew the token now ({error}). Will try again later.")
            return
        self.config.ig_access_token = token
        if self.config.env_path:
            update_env_file(self.config.env_path, "IG_ACCESS_TOKEN", token)
        self.store.set("token_refreshed_at", datetime.now(timezone.utc).isoformat())
        self.log(f"Instagram token renewed (valid for {expires_in // 86400} more days).")

    def prepare_account(self):
        """Finds the Instagram account; with a Facebook user token, saves the Page token to .env."""
        account = self.instagram.account()
        if self.config.env_path and (self.instagram.page_token_found or not self.config.ig_user_id):
            if self.instagram.page_token_found:
                update_env_file(self.config.env_path, "IG_ACCESS_TOKEN", self.instagram.token)
                self.config.ig_access_token = self.instagram.token
                self.instagram.page_token_found = False
            update_env_file(self.config.env_path, "IG_USER_ID", account.user_id)
            self.config.ig_user_id = account.user_id
        return account

    # -- main steps ----------------------------------------------------------------
    def check_once(self) -> int:
        """Looks for new Shorts and reposts them. Returns how many were posted."""
        channel_id = self.channel_id()
        uploads = youtube.latest_uploads(channel_id)

        if not self.store.get("baseline_done"):
            # First run: everything already on the channel counts as old, so we
            # don't flood Instagram with the whole back catalog.
            for video in uploads:
                if self.store.video(video.video_id) is None:
                    self.store.mark(video.video_id, "old", video.title)
            self.store.set("baseline_done", "1")
            self.log(f"First check: skipped the {len(uploads)} videos already on the channel. "
                     "From now on, every new Short goes to Instagram.")
            return 0

        posted = 0
        for video in reversed(uploads):  # oldest first, so Instagram keeps the same order
            if not self.store.needs_work(video.video_id):
                continue
            short = youtube.is_short(video.video_id)
            if short is False:
                self.store.mark(video.video_id, "not_short", video.title)
                self.log(f"'{video.title}' is a regular video (not a Short). Skipped.")
                continue
            if self.repost(video.video_id, video.title, video.description, require_short=short is None):
                posted += 1
        return posted

    def repost(self, video_id: str, title: str = "", description: str = "", require_short: bool = False,
               caption_override: str | None = None) -> bool:
        """Downloads one video and publishes it as a Reel. Returns True when it was posted."""
        work = self.config.data_dir / "downloads" / video_id
        try:
            self.log(f"New Short: '{title or video_id}'. Downloading...")
            path, info = youtube.download(video_id, work)
            title = info.get("title") or title
            description = info.get("description") if info.get("description") is not None else description
            if require_short and not youtube.looks_like_short(info):
                self.store.mark(video_id, "not_short", title)
                self.log(f"'{title}' does not look like a Short (not vertical or longer than 3 min). Skipped.")
                return False

            caption = build_caption(self.config.caption_template, title, description,
                                    youtube.WATCH_URL.format(video_id=video_id), self.config.plain_mentions)
            if caption_override is not None:
                caption = caption_override
            preview = caption.replace("\n", " / ")[:80]
            self.log(f"Caption ({len(caption)} characters): {preview}{'...' if len(caption) > 80 else ''}")
            cover_file = youtube.make_cover(info, work) if self.config.use_youtube_thumbnail else None
            if self.config.use_youtube_thumbnail and cover_file is None:
                self.log("Could not prepare the cover; Instagram will use the first frame.")
            covers = [cover_file] if cover_file else []
            container = None
            if self.instagram.uploads_directly:
                self.log("Sending to Instagram...")
                try:
                    with hosting.public_urls(covers, self.config.hosting, self.config.data_dir / "bin", self.log) as urls:
                        container = self.instagram.upload_reel(path, caption, self.config.share_to_feed,
                                                               urls[0] if urls else "")
                        self.instagram.wait_until_ready(container, log=self.log)
                except InstagramError as error:
                    self.log(f"Direct upload did not work ({error}). Trying with a temporary address...")
                    container = None
            if container is None:
                with hosting.public_urls([path, *covers], self.config.hosting, self.config.data_dir / "bin",
                                         self.log) as urls:
                    self.log("Sending to Instagram...")
                    container = self.instagram.create_reel(urls[0], caption, self.config.share_to_feed,
                                                           urls[1] if len(urls) > 1 else "")
                    self.instagram.wait_until_ready(container, log=self.log)
            media_id = self.instagram.publish(container)
            posted = self.instagram.media_info(media_id)
            link = posted.get("permalink", "")
            issue = getattr(self.instagram, "last_publish_issue", "")
            if issue:
                self.log(f"Instagram reported: {issue}")
            if caption and (issue == "CAPTION_NOT_ATTACHED" or (posted and not posted.get("caption"))):
                self.log("Instagram published the Reel without the caption (it failed Instagram's own check).")
                if self.config.caption_as_comment:
                    try:
                        self.instagram.comment(media_id, caption)
                        self.log("Posted the caption as the first comment instead.")
                    except Exception as error:
                        self.log(f"Could not post the caption as a comment either: {error}")
            self.store.mark(video_id, "posted", title, ig_media_id=media_id, permalink=link)
            self.log(f"Posted on Instagram: {link or media_id}")
            return True
        except Exception as error:
            self.store.mark(video_id, "failed", title, error=str(error)[:500])
            row = self.store.video(video_id)
            self.log(f"Error with '{title or video_id}' (attempt {row['attempts']}): {error}")
            return False
        finally:
            shutil.rmtree(work, ignore_errors=True)
