#!/usr/bin/env sh
# Starts yt2insta (Mac/Linux). Same as start.bat.
cd "$(dirname "$0")"
[ -f .env ] || { cp config.example.env .env; echo "Created .env. Fill it in and run again."; exit 1; }
cd app && exec uv run python -m yt2insta "$@"
