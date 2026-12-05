"""Builds the Instagram caption from the YouTube title and description."""

from __future__ import annotations

import re

MAX_CAPTION = 2200  # Instagram limit (characters)
MAX_HASHTAGS = 30  # Instagram limit per post
MAX_MENTIONS = 20

_HASHTAG = re.compile(r"(?<!\w)#\w+", re.UNICODE)


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:  # unknown {placeholders} stay as written
        return "{" + key + "}"


def build_caption(template: str, title: str, description: str, url: str = "") -> str:
    text = template.format_map(_SafeDict(title=title or "", description=description or "", url=url))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    # Drop hashtags past the 30th: Instagram refuses the whole post otherwise.
    count = 0

    def keep_first(match: re.Match) -> str:
        nonlocal count
        count += 1
        return match.group(0) if count <= MAX_HASHTAGS else ""

    text = _HASHTAG.sub(keep_first, text)
    text = re.sub(r"[ \t]{2,}", " ", text).strip()

    if len(text) > MAX_CAPTION:
        text = text[: MAX_CAPTION - 1].rstrip() + "…"
    return text
