# yt2insta

A program that watches your YouTube channel and, when a **new Short** comes out, downloads it and posts it as an **Instagram Reel** with the same caption (title + description). It runs on your own PC and costs nothing.

It is separate from CutForge on purpose. The code lives in `app/yt2insta/`, and the main parts (`service.py`, `youtube.py`, `instagram.py`, `hosting.py`) do not depend on the command line, so they can move into CutForge later without a rewrite.

## How it works

1. **Finding new Shorts:** YouTube has a public feed for every channel with its latest videos. The program reads that feed every 10 minutes. No YouTube API key is needed.
2. **Telling a Short apart:** it opens `youtube.com/shorts/ID`. If YouTube shows it as a Short, it is a Short. Regular videos are skipped.
3. **Downloading:** it uses yt-dlp (the same tool CutForge uses) and saves an MP4, the format Instagram accepts.
4. **Getting the video to Instagram:** with the token new Meta apps give (starts with `EAA`, see step 3), the video is uploaded straight from your PC. With an older Instagram token (starts with `IG`), the API does not accept a file sent straight from your PC; it asks for a **public link** to the video and fetches it from there. So the program opens a temporary `https://xxxx.trycloudflare.com` address (Cloudflare Quick Tunnel, free, no account) that points only to that file, under a secret random path. Once Instagram has fetched it, the address closes and the file is deleted.
   - If that fails on your PC, set `HOSTING=litterbox` in `.env`: the video goes to a free site that deletes it after 1 hour.
5. **Cover:** the Reel cover is the Short's YouTube thumbnail (your custom one, if you set it). The program cuts away black bars and zooms in until it fills a vertical 9:16 cover, then puts it online for a few minutes (the same temporary address as above) so Instagram can fetch it. Turn it off with `USE_YOUTUBE_THUMBNAIL=false`.
6. **Posting:** it uses the official Instagram API (the same one paid tools like Repurpose use).
7. **On the first run** it only takes note of the videos already on the channel and does **not** post any of them. From then on, every new Short goes to Instagram, in the same order.

## Setup, step by step (only once)

### Step 1. Make Instagram a professional account

In the Instagram app: **Settings → Account type and tools → Switch to professional account**, then choose **Creator** (or Business). The account must be **public**. No Facebook Page is needed.

### Step 2. Create the free Meta app

1. Go to <https://developers.facebook.com/apps> and sign in with Facebook. The first time, it asks you to register as a developer (free, just confirm your phone or email).
2. Click **Create app**.
3. For the use case, choose **Other** → **Next**. App type: **Business** → **Next**.
4. Give it a name (e.g. `yt2insta`) and your email, then click **Create app**. You can skip the business portfolio part.
5. In the app dashboard, find the **Instagram** product and click **Set up**. You will see **API setup with unified login** (older apps show "API setup with Instagram login").

### Step 3. Create the token

New Meta apps use **API setup with unified login** (the old "Instagram login" option is no longer offered to new apps). The token it gives starts with `EAA`, and that is expected.

1. In the app dashboard, open **App roles → Roles** and add your Instagram account as an **Instagram Tester**. Accept the invite on instagram.com: **Settings → Apps and websites → Tester invites**.
2. Open **Instagram → API setup with unified login**, go to **2. Generate access tokens** and click **Add account**. Sign in with your **Instagram** account. Your Instagram and Facebook can be different accounts.
3. Your Instagram username appears with a long number next to it (it starts with `17841`). That number is your **IG_USER_ID**.
4. Click **Generate token** next to it and copy the token.
5. In `.env`, paste the token after `IG_ACCESS_TOKEN=` and the number after `IG_USER_ID=`.

With this token the video goes straight from your PC to Instagram, with no temporary address. If Instagram refuses the direct upload, the program falls back to the temporary address by itself.

#### Older apps

- **Token starts with `IG`** (from "API setup with Instagram login"): it works as is. It lasts about 60 days, and the program renews it every week while it is running.
- **Token starts with `EAA` and your Instagram is linked to a Facebook Page** (from "API setup with Facebook login" or the Graph API Explorer): make it last longer in the Access Token Debugger (<https://developers.facebook.com/tools/debug/accesstoken/>, click **Debug**, then **Extend Access Token**). Leave `IG_USER_ID` empty, and `check.bat` finds the Page and saves its token, which never expires.

The app stays in **development mode**, which is enough to post to **your own** account (no Meta "App Review" needed).

> **The token is a password.** Don't share it and don't push `.env` to GitHub (the `.gitignore` already blocks it).

### Step 4. Fill in `.env`

1. Install **uv** if you don't have it yet (CutForge already uses it): `winget install astral-sh.uv`.
2. Double-click **`start.bat`**. The first time, it creates the `.env` file and opens it in Notepad.
3. Fill in:
   - `YOUTUBE_CHANNEL=` your channel link (e.g. `https://www.youtube.com/@yourchannel`)
   - `IG_ACCESS_TOKEN=` the token from step 3
   - `IG_USER_ID=` the number from step 3
4. Save and close.

Nothing needs to be set up on YouTube: the channel feed is public.

### Step 5. Test

1. Double-click **`check.bat`**. It checks the channel and the token **without posting anything**. It should end with "All good!".
2. Try a real post with **`post-one.bat`**: paste the link of one of your Shorts and wait (1 to 3 minutes). At the end it shows the Reel link.

### Step 6. Keep it running

Double-click **`start.bat`** and leave the window open (you can minimize it). It checks the channel every 10 minutes. To stop, close the window.

**To run it in the background** (no window, and starting again when the PC starts), use Docker: open a terminal in this folder and run

```
docker compose up -d
```

To see what it is doing: `docker compose logs -f`. To stop: `docker compose down`.

## Other commands

In the `app` folder, with `uv run python -m yt2insta <command>`:

| Command | What it does |
|---|---|
| *(nothing)* or `run` | Keeps watching the channel |
| `check` | Tests the settings |
| `once` | Checks the channel once and exits |
| `post LINK` | Reposts one specific Short now |
| `history` | Shows what was posted (and errors) |

The history, the log (`yt2insta.log`) and the downloaded cloudflared are kept in the `data/` folder.

## Instagram limits

- Up to 100 API posts every 24 hours.
- Captions up to 2,200 characters and 30 hashtags (the program trims the extra by itself).
- If the caption has @names Instagram can't tag (like your TikTok or YouTube handle), Instagram drops the whole caption. So the program keeps @names as plain text: they look the same but don't tag anyone. Set `PLAIN_MENTIONS=false` to turn this off.
- If a Short fails, it tries again on the next checks (up to 5 times). See why with `history`.
- The Short's music goes along with the video, but Instagram may mute or block copyrighted music.

## When the caption goes missing

Instagram can publish a Reel and silently drop its caption when the caption "fails an integrity check" (Meta's words; it doesn't say what the check looks at). When that happens the log says so, and the program posts the caption as the **first comment** instead. Turn this off with `CAPTION_AS_COMMENT=false`.
