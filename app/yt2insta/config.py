"""Settings, read from a simple `.env` file next to the program (KEY=value per line)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CAPTION = "{title}\n\n{description}"


def parse_env_file(path: Path) -> dict[str, str]:
    """Reads KEY=value lines. Ignores blank lines and lines starting with #."""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value.replace("\\n", "\n")
    return values


def update_env_file(path: Path, key: str, value: str) -> None:
    """Sets one key in the .env file, keeping every other line as it was."""
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    for i, raw in enumerate(lines):
        if raw.strip().startswith(f"{key}="):
            lines[i] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "sim", "on"}


@dataclass
class Config:
    youtube_channel: str = ""
    ig_access_token: str = ""
    ig_user_id: str = ""
    check_every_minutes: int = 10
    caption_template: str = DEFAULT_CAPTION
    hosting: str = "cloudflared"  # "cloudflared" or "litterbox"
    share_to_feed: bool = True
    use_youtube_thumbnail: bool = True
    plain_mentions: bool = True
    caption_as_comment: bool = True
    data_dir: Path = field(default_factory=lambda: Path("data"))
    env_path: Path | None = None

    @classmethod
    def load(cls, env_path: Path) -> "Config":
        values = parse_env_file(env_path)

        def get(key: str, default: str = "") -> str:
            return os.environ.get(key) or values.get(key) or default

        try:
            minutes = max(1, int(get("CHECK_EVERY_MINUTES", "10")))
        except ValueError:
            minutes = 10
        data_dir = Path(get("DATA_DIR", str(env_path.parent / "data")))
        return cls(
            youtube_channel=get("YOUTUBE_CHANNEL").strip(),
            ig_access_token=get("IG_ACCESS_TOKEN").strip().strip("\"'<>").strip(),
            ig_user_id=get("IG_USER_ID").strip(),
            check_every_minutes=minutes,
            caption_template=get("CAPTION_TEMPLATE", DEFAULT_CAPTION),
            hosting=get("HOSTING", "cloudflared").strip().lower(),
            share_to_feed=_bool(get("SHARE_TO_FEED"), True),
            use_youtube_thumbnail=_bool(get("USE_YOUTUBE_THUMBNAIL"), True),
            plain_mentions=_bool(get("PLAIN_MENTIONS"), True),
            caption_as_comment=_bool(get("CAPTION_AS_COMMENT"), True),
            data_dir=data_dir,
            env_path=env_path,
        )

    def problems(self) -> list[str]:
        """Human-readable list of missing settings, shown to the user."""
        found = []
        if not self.youtube_channel:
            found.append("YOUTUBE_CHANNEL is empty (put your channel link, e.g. https://www.youtube.com/@yourchannel).")
        if not self.ig_access_token:
            found.append("IG_ACCESS_TOKEN is empty (follow step 3 of the README to create the Instagram token).")
        token = self.ig_access_token
        if token and (" " in token or len(token) < 50):
            found.append("IG_ACCESS_TOKEN looks cut or has spaces. Copy the whole token again (step 3 of the README).")
        if self.hosting not in {"cloudflared", "litterbox"}:
            found.append("HOSTING must be 'cloudflared' or 'litterbox'.")
        return found
