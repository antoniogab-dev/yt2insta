"""Finds new Shorts on a YouTube channel and downloads them.

No YouTube API key is needed: new uploads come from the channel's public RSS
feed, and the /shorts/<id> page tells a Short apart from a normal video.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import httpx

FEED_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
SHORTS_URL = "https://www.youtube.com/shorts/{video_id}"
WATCH_URL = "https://www.youtube.com/watch?v={video_id}"

# Skips the cookie consent page that YouTube shows in some countries.
_COOKIES = {"SOCS": "CAI", "CONSENT": "YES+"}
_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) yt2insta", "Accept-Language": "en"}
_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}
_CHANNEL_ID = re.compile(r"\bUC[0-9A-Za-z_-]{22}\b")


@dataclass
class Video:
    video_id: str
    title: str
    description: str
    published: str

    @property
    def url(self) -> str:
        return WATCH_URL.format(video_id=self.video_id)


def _client() -> httpx.Client:
    return httpx.Client(headers=_HEADERS, cookies=_COOKIES, timeout=30)


def resolve_channel_id(channel: str) -> str:
    """Accepts a channel ID (UC...), a link (/channel/UC..., /@handle) or just @handle."""
    channel = channel.strip()
    found = _CHANNEL_ID.search(channel)
    if found and "/watch" not in channel:
        return found.group(0)
    if channel.startswith("@"):
        url = f"https://www.youtube.com/{channel}"
    elif channel.startswith("http"):
        url = channel
    else:
        url = f"https://www.youtube.com/@{channel}"
    with _client() as client:
        html = client.get(url, follow_redirects=True).text
    for pattern in (
        r'<meta itemprop="identifier" content="(UC[0-9A-Za-z_-]{22})"',
        r'"externalId":"(UC[0-9A-Za-z_-]{22})"',
        r'"channelId":"(UC[0-9A-Za-z_-]{22})"',
        r'channel_id=(UC[0-9A-Za-z_-]{22})',
    ):
        match = re.search(pattern, html)
        if match:
            return match.group(1)
    raise RuntimeError(f"Could not find the YouTube channel at '{channel}'. Check the link in YOUTUBE_CHANNEL.")


def parse_feed(xml_text: str) -> list[Video]:
    """Newest first, as YouTube sends it (the feed holds the last ~15 uploads)."""
    root = ET.fromstring(xml_text)
    videos = []
    for entry in root.findall("atom:entry", _NS):
        video_id = entry.findtext("yt:videoId", default="", namespaces=_NS)
        if not video_id:
            continue
        videos.append(
            Video(
                video_id=video_id,
                title=entry.findtext("atom:title", default="", namespaces=_NS),
                description=entry.findtext("media:group/media:description", default="", namespaces=_NS),
                published=entry.findtext("atom:published", default="", namespaces=_NS),
            )
        )
    return videos


def latest_uploads(channel_id: str) -> list[Video]:
    with _client() as client:
        response = client.get(FEED_URL.format(channel_id=channel_id))
        response.raise_for_status()
    return parse_feed(response.text)


def is_short(video_id: str) -> bool | None:
    """True for a Short, False for a normal video, None when YouTube gave no clear answer.

    YouTube serves /shorts/<id> for Shorts and redirects it to /watch for normal videos.
    """
    try:
        with _client() as client:
            response = client.head(SHORTS_URL.format(video_id=video_id), follow_redirects=False)
    except httpx.HTTPError:
        return None
    if response.status_code == 200:
        return True
    if response.is_redirect:
        target = response.headers.get("location", "")
        if "/watch" in target:
            return False
    return None


def ffmpeg_path() -> str:
    """ffmpeg from the PATH, or the copy that comes with the imageio-ffmpeg package."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def download(video_id: str, folder: Path) -> tuple[Path, dict]:
    """Downloads the video as MP4 (H.264 + AAC, what Instagram accepts best).

    Returns the file and yt-dlp's info (title, description, width, height, duration...).
    """
    import yt_dlp

    folder.mkdir(parents=True, exist_ok=True)
    options = {
        "format": (
            "bv*[vcodec^=avc1][height<=1920]+ba[acodec^=mp4a]/"
            "b[vcodec^=avc1][acodec^=mp4a]/bv*+ba/b"
        ),
        "merge_output_format": "mp4",
        "outtmpl": str(folder / "%(id)s.%(ext)s"),
        "ffmpeg_location": ffmpeg_path(),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "overwrites": True,
    }
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(SHORTS_URL.format(video_id=video_id), download=True)
    path = Path(info.get("requested_downloads", [{}])[0].get("filepath") or folder / f"{video_id}.mp4")
    vcodec = (info.get("vcodec") or "").lower()
    acodec = (info.get("acodec") or "").lower()
    if path.suffix.lower() != ".mp4" or not vcodec.startswith("avc1") or not (acodec.startswith("mp4a") or acodec == "none"):
        path = convert_to_instagram_mp4(path)
    return path, info


def convert_to_instagram_mp4(source: Path) -> Path:
    """Re-encodes to H.264/AAC MP4 with the index at the start (Instagram's preferred format)."""
    target = source.with_name(source.stem + "_ig.mp4")
    subprocess.run(
        [
            ffmpeg_path(), "-y", "-loglevel", "error", "-i", str(source),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-r", "30", "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
            "-movflags", "+faststart", str(target),
        ],
        check=True,
    )
    source.unlink(missing_ok=True)
    return target


def looks_like_short(info: dict) -> bool:
    """Backup check from the downloaded video's shape: vertical or square and at most 3 minutes."""
    width, height = info.get("width") or 0, info.get("height") or 0
    duration = info.get("duration") or 0
    return bool(width and height and height >= width and duration and duration <= 180)
