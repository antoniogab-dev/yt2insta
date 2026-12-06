from pathlib import Path

import httpx
import pytest

from yt2insta import hosting, youtube
from yt2insta.caption import build_caption
from yt2insta.config import Config, parse_env_file, update_env_file
from yt2insta.instagram import Instagram, InstagramError

FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
 <entry><yt:videoId>BBBBBBBBBBB</yt:videoId><title>Novo</title><published>2026-12-05T10:00:00+00:00</published>
  <media:group><media:description>Desc nova #corte</media:description></media:group></entry>
 <entry><yt:videoId>AAAAAAAAAAA</yt:videoId><title>Velho</title><published>2026-12-01T10:00:00+00:00</published>
  <media:group><media:description></media:description></media:group></entry>
</feed>"""


def test_parse_feed():
    videos = youtube.parse_feed(FEED)
    assert [v.video_id for v in videos] == ["BBBBBBBBBBB", "AAAAAAAAAAA"]
    assert videos[0].description == "Desc nova #corte"


def test_channel_id_from_link_without_network():
    cid = "UC" + "a" * 22
    assert youtube.resolve_channel_id(f"https://www.youtube.com/channel/{cid}") == cid


def test_caption_limits():
    text = build_caption("{title}\n\n{description}", "Title", " ".join(f"#t{i}" for i in range(40)))
    assert text.startswith("Title")
    assert text.count("#") == 30
    assert len(build_caption("{description}", "", "x" * 5000)) == 2200
    assert build_caption("{title} {outro}", "A", "") == "A {outro}"


def test_env_file_roundtrip(tmp_path: Path):
    env = tmp_path / ".env"
    env.write_text("# comment\nYOUTUBE_CHANNEL=@canal\nIG_ACCESS_TOKEN=old\nCAPTION_TEMPLATE=\"{title}\\n\\n{description}\"\n")
    update_env_file(env, "IG_ACCESS_TOKEN", "IG" + "n" * 60)
    values = parse_env_file(env)
    assert values["IG_ACCESS_TOKEN"] == "IG" + "n" * 60 and values["YOUTUBE_CHANNEL"] == "@canal"
    assert values["CAPTION_TEMPLATE"] == "{title}\n\n{description}"
    assert env.read_text().startswith("# comment")
    config = Config.load(env)
    assert config.problems() == []
    assert config.data_dir == tmp_path / "data"


def test_looks_like_short():
    assert youtube.looks_like_short({"width": 1080, "height": 1920, "duration": 45})
    assert not youtube.looks_like_short({"width": 1920, "height": 1080, "duration": 45})
    assert not youtube.looks_like_short({"width": 1080, "height": 1920, "duration": 600})


def test_file_server_serves_only_secret_path_and_ranges(tmp_path: Path):
    video = tmp_path / "v.mp4"
    video.write_bytes(bytes(range(256)) * 10)
    with hosting.serve_file(video) as (port, path):
        base = f"http://127.0.0.1:{port}"
        assert httpx.get(base + "/v.mp4").status_code == 404
        full = httpx.get(base + path)
        assert full.status_code == 200 and full.content == video.read_bytes()
        part = httpx.get(base + path, headers={"Range": "bytes=10-19"})
        assert part.status_code == 206 and part.content == bytes(range(10, 20))
        assert httpx.head(base + path).headers["content-length"] == "2560"


def _fake_instagram(statuses: list[str]):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        path = request.url.path
        if path.endswith("/media"):
            return httpx.Response(200, json={"id": "C1"})
        if path.endswith("/media_publish"):
            return httpx.Response(200, json={"id": "M1"})
        if path.endswith("/C1"):
            return httpx.Response(200, json={"status_code": statuses.pop(0)})
        if path.endswith("/M1"):
            return httpx.Response(200, json={"permalink": "https://www.instagram.com/reel/x/", "caption": "legenda"})
        if path.endswith("/me"):
            return httpx.Response(200, json={"user_id": "17841", "username": "eu"})
        return httpx.Response(404, json={"error": {"message": "?"}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return Instagram("TOKEN", client=client, sleep=lambda _: None), calls


def test_instagram_publish_flow():
    ig, calls = _fake_instagram(["IN_PROGRESS", "FINISHED"])
    container = ig.create_reel("https://x/v.mp4", "legenda", share_to_feed=True)
    ig.wait_until_ready(container)
    assert ig.publish(container) == "M1"
    assert ig.permalink("M1").endswith("/reel/x/")
    create = next(c for c in calls if c.url.path.endswith("/media"))
    query = create.url.params
    assert query["media_type"] == "REELS" and query["caption"] == "legenda" and "/17841/media" in str(create.url)
    assert "cover_url" not in query


def test_instagram_error_status():
    ig, _ = _fake_instagram(["ERROR"])
    with pytest.raises(InstagramError):
        ig.wait_until_ready("C1")


def test_instagram_expired_token_message():
    client = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(400, json={"error": {"message": "Session expired", "code": 190}})))
    with pytest.raises(InstagramError, match="token"):
        Instagram("T", "1", client=client).account()


def test_token_cleanup(tmp_path: Path):
    env = tmp_path / ".env"
    env.write_text("YOUTUBE_CHANNEL=@c\nIG_ACCESS_TOKEN=' IGAA" + "x" * 100 + "'\n")
    config = Config.load(env)
    assert config.ig_access_token.startswith("IGAA") and config.problems() == []


def test_facebook_token_finds_page_and_uploads_directly(tmp_path: Path):
    calls = []
    user_token, page_token = "EAAuser" + "u" * 60, "EAApage" + "p" * 60

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        path = request.url.path
        assert request.url.host in {"graph.facebook.com", "rupload.facebook.com"}
        if path.endswith("/me/accounts"):
            return httpx.Response(200, json={"data": [
                {"name": "Sem IG", "access_token": "EAAx"},
                {"name": "Minha Página", "access_token": page_token,
                 "instagram_business_account": {"id": "1784", "username": "eu"}}]})
        if path.endswith("/1784/media"):
            return httpx.Response(200, json={"id": "C9"})
        if request.url.host == "rupload.facebook.com":
            assert request.headers["authorization"] == f"OAuth {page_token}"
            assert request.headers["file_size"] == "3"
            return httpx.Response(200, json={"success": True, "message": "Upload successful."})
        return httpx.Response(404, json={"error": {"message": "?"}})

    ig = Instagram(user_token, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert ig.uploads_directly
    account = ig.account()
    assert account.user_id == "1784" and account.page_name == "Minha Página"
    assert ig.token == page_token and ig.page_token_found
    video = tmp_path / "v.mp4"
    video.write_bytes(b"abc")
    assert ig.upload_reel(video, "legenda") == "C9"
    create = next(c for c in calls if c.url.path.endswith("/1784/media"))
    assert create.url.params["upload_type"] == "resumable" and "video_url" not in create.url.params


def test_unified_login_token_uses_assigned_accounts():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "graph.facebook.com"
        if request.url.path.endswith("/me/assigned_instagram_accounts"):
            return httpx.Response(200, json={"data": [{"id": "17841480849139424", "username": "eu"}]})
        return httpx.Response(404, json={"error": {"message": "?"}})

    ig = Instagram("EAAsys" + "s" * 60, client=httpx.Client(transport=httpx.MockTransport(handler)))
    account = ig.account()
    assert account.user_id == "17841480849139424" and not ig.page_token_found


def test_facebook_token_with_known_user_id():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/17841480849139424")
        return httpx.Response(200, json={"id": "17841480849139424", "username": "eu"})

    ig = Instagram("EAAsys" + "s" * 60, "17841480849139424",
                   client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert ig.account().username == "eu"


def test_caption_with_accents_and_cover_go_in_query():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        return httpx.Response(200, json={"id": "C1"})

    ig = Instagram("IG" + "t" * 60, "1", client=httpx.Client(transport=httpx.MockTransport(handler)))
    ig.create_reel("https://x/v.mp4", "A ORIGEM do OTÁRIO\n\n#palavras", cover_url="https://i.ytimg.com/vi/x/oar2.jpg")
    assert seen["caption"] == "A ORIGEM do OTÁRIO\n\n#palavras"
    assert seen["cover_url"] == "https://i.ytimg.com/vi/x/oar2.jpg"


def test_best_thumbnail_prefers_vertical_jpeg():
    info = {"id": "abc", "thumbnails": [
        {"url": "https://i.ytimg.com/vi/abc/maxresdefault.jpg", "width": 1280, "height": 720},
        {"url": "https://i.ytimg.com/vi_webp/abc/maxresdefault.webp", "width": 1280, "height": 720},
        {"url": "https://i.ytimg.com/vi/abc/oar2.jpg?sqp=x&rs=y", "width": 1080, "height": 1920},
    ]}
    assert youtube.best_thumbnail(info).startswith("https://i.ytimg.com/vi/abc/oar2.jpg")
    info["thumbnails"].pop()
    assert youtube.best_thumbnail(info) == "https://i.ytimg.com/vi/abc/maxresdefault.jpg"
    assert youtube.best_thumbnail({"id": "abc"}) == "https://i.ytimg.com/vi/abc/hqdefault.jpg"


def test_mentions_become_plain_text():
    desc = "TikTok: @azphilosophyofc\nInstagram: @azphilosophy\nemail a@b.com @@x"
    text = build_caption("{description}", "", desc)
    assert "@⁠azphilosophyofc" in text and "@⁠azphilosophy\n" in text
    assert "a@b.com" in text
    assert text.replace("⁠", "") == desc
    assert build_caption("{description}", "", desc, plain_mentions=False) == desc


def test_make_cover_removes_black_bars_and_fills_9_16(tmp_path: Path, monkeypatch):
    import subprocess

    # 1280x720 thumbnail: black bars left/right around a 405x720 red picture.
    thumb = tmp_path / "thumb.jpg"
    subprocess.run([youtube.ffmpeg_path(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=black:s=1280x720", "-f", "lavfi", "-i", "color=red:s=404x720",
                    "-filter_complex", "[0][1]overlay=438:0", "-frames:v", "1", str(thumb)], check=True)
    monkeypatch.setattr(youtube, "_client", lambda: httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, content=thumb.read_bytes()))))
    cover = youtube.make_cover({"id": "abc"}, tmp_path / "work")
    assert cover is not None
    probe = subprocess.run([youtube.ffmpeg_path(), "-i", str(cover), "-vf", "crop=60:60:0:930,scale=1:1",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    r, g, b = probe.stdout[:3]
    assert r > 180 and g < 80 and b < 80  # left edge is the red picture, not a black bar
    size = subprocess.run([youtube.ffmpeg_path(), "-i", str(cover)], capture_output=True, text=True).stderr
    assert "1080x1920" in size


def test_tunnel_failure_falls_back_to_litterbox(tmp_path: Path, monkeypatch):
    import contextlib

    @contextlib.contextmanager
    def broken(*a, **k):
        raise RuntimeError("quick tunnel provisioning failed with status 429")
        yield

    monkeypatch.setattr(hosting, "cloudflared_urls", broken)
    monkeypatch.setattr(hosting.time, "sleep", lambda s: None)
    monkeypatch.setattr(hosting, "litterbox_upload", lambda path, log: f"https://litter/{path.name}")
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    messages = []
    with hosting.public_urls([video], "cloudflared", tmp_path, messages.append) as urls:
        assert urls == ["https://litter/v.mp4"]
    assert sum("failed" in m for m in messages) == 3
