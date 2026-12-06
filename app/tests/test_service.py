from pathlib import Path

import contextlib

from yt2insta import service, youtube
from yt2insta.config import Config
from yt2insta.store import Store


class FakeInstagram:
    facebook = False
    uploads_directly = False

    def __init__(self):
        self.posted = []
        self.covers = []
        self.comments = []
        self.token = "T"

    def upload_reel(self, path, caption, share_to_feed=True, cover_url=""):
        self.covers.append(cover_url)
        self.posted.append((f"direct:{path.name}", caption))
        return "C"

    def create_reel(self, url, caption, share_to_feed=True, cover_url=""):
        self.covers.append(cover_url)
        self.posted.append((url, caption))
        return "C"

    def wait_until_ready(self, container, log=None):
        pass

    def publish(self, container):
        return f"M{len(self.posted)}"

    last_publish_issue = ""
    drop_caption = False

    def media_info(self, media_id):
        return {"permalink": f"https://instagram.com/reel/{media_id}", "caption": "" if self.drop_caption else "x"}

    def comment(self, media_id, message):
        self.comments.append((media_id, message))
        return "K1"

    def refresh_token(self):
        return "NEW", 60 * 86400


def make(tmp_path: Path, monkeypatch, uploads, shorts):
    env = tmp_path / ".env"
    env.write_text("YOUTUBE_CHANNEL=UC" + "a" * 22 + "\nIG_ACCESS_TOKEN=T\n")
    config = Config.load(env)
    ig = FakeInstagram()
    reposter = service.Reposter(config, Store(tmp_path / "db.sqlite"), ig, log=lambda m: None)
    monkeypatch.setattr(youtube, "latest_uploads", lambda cid: list(uploads))
    monkeypatch.setattr(youtube, "is_short", lambda vid: shorts.get(vid))

    def fake_download(vid, folder):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{vid}.mp4"
        path.write_bytes(b"x")
        return path, {"id": vid, "title": f"T{vid}", "description": f"D{vid}", "width": 1080, "height": 1920, "duration": 30}

    monkeypatch.setattr(youtube, "download", fake_download)

    @contextlib.contextmanager
    def fake_urls(paths, method, bin_dir, log):
        yield [f"https://tmp/{p.name}" for p in paths]

    monkeypatch.setattr(service.hosting, "public_urls", fake_urls)

    def fake_cover(info, folder):
        cover = folder / "cover.jpg"
        cover.write_bytes(b"jpg")
        return cover

    monkeypatch.setattr(youtube, "make_cover", fake_cover)
    return reposter, ig, config


def v(vid):
    return youtube.Video(vid, f"t{vid}", "", "")


def test_first_run_ignores_old_then_posts_new_shorts_in_order(tmp_path, monkeypatch):
    uploads = [v("old11111111")]
    reposter, ig, _ = make(tmp_path, monkeypatch, uploads, {})
    assert reposter.check_once() == 0 and ig.posted == []

    uploads[:0] = [v("new22222222"), v("new11111111"), v("long1111111")]  # newest first, like the feed
    shorts = {"new11111111": True, "new22222222": None, "long1111111": False}
    monkeypatch.setattr(youtube, "is_short", lambda vid: shorts.get(vid))
    assert reposter.check_once() == 2
    assert [p[0] for p in ig.posted] == ["https://tmp/new11111111.mp4", "https://tmp/new22222222.mp4"]
    assert ig.posted[0][1] == "Tnew11111111\n\nDnew11111111"
    assert ig.covers[0] == "https://tmp/cover.jpg"
    assert reposter.check_once() == 0  # nothing posted twice
    assert reposter.store.video("long1111111")["status"] == "not_short"
    assert not (tmp_path / "data" / "downloads" / "new11111111").exists()


def test_failure_is_retried_then_given_up(tmp_path, monkeypatch):
    uploads = []
    reposter, ig, _ = make(tmp_path, monkeypatch, uploads, {"bad11111111": True})
    reposter.check_once()
    uploads.append(v("bad11111111"))

    def boom(*a, **k):
        raise RuntimeError("falhou")

    ig.create_reel = boom
    for _ in range(7):
        reposter.check_once()
    row = reposter.store.video("bad11111111")
    assert row["status"] == "failed" and row["attempts"] == 5


def test_token_refresh_saves_to_env(tmp_path, monkeypatch):
    reposter, ig, config = make(tmp_path, monkeypatch, [], {})
    reposter.refresh_token_if_due()
    assert "IG_ACCESS_TOKEN=NEW" in config.env_path.read_text()
    ig.refresh_token = lambda: (_ for _ in ()).throw(AssertionError("should not refresh again"))
    reposter.refresh_token_if_due()


def test_facebook_token_uploads_without_hosting(tmp_path, monkeypatch):
    uploads = []
    reposter, ig, _ = make(tmp_path, monkeypatch, uploads, {"fb111111111": True})
    ig.facebook = ig.uploads_directly = True
    reposter.check_once()
    uploads.append(v("fb111111111"))

    hosted = []

    @contextlib.contextmanager
    def only_cover(paths, method, bin_dir, log):
        hosted.extend(p.name for p in paths)
        yield [f"https://tmp/{p.name}" for p in paths]

    monkeypatch.setattr(service.hosting, "public_urls", only_cover)
    assert reposter.check_once() == 1
    assert ig.posted[0][0] == "direct:fb111111111.mp4"
    assert hosted == ["cover.jpg"]  # only the cover goes online; the video is uploaded directly
    assert ig.covers == ["https://tmp/cover.jpg"]
    reposter.refresh_token_if_due()  # no-op for Facebook tokens


def test_direct_upload_failure_falls_back_to_hosting(tmp_path, monkeypatch):
    from yt2insta.instagram import InstagramError

    uploads = []
    reposter, ig, _ = make(tmp_path, monkeypatch, uploads, {"fb222222222": True})
    ig.facebook = ig.uploads_directly = True

    def refuse(*a, **k):
        raise InstagramError("no resumable")

    ig.upload_reel = refuse
    reposter.check_once()
    uploads.append(v("fb222222222"))
    assert reposter.check_once() == 1
    assert ig.posted[0][0] == "https://tmp/fb222222222.mp4"


def test_dropped_caption_goes_to_first_comment(tmp_path, monkeypatch):
    uploads = []
    reposter, ig, _ = make(tmp_path, monkeypatch, uploads, {"cap11111111": True})
    reposter.check_once()
    uploads.append(v("cap11111111"))
    ig.drop_caption = True
    ig.last_publish_issue = "CAPTION_NOT_ATTACHED"
    assert reposter.check_once() == 1
    assert ig.comments == [("M1", "Tcap11111111\n\nDcap11111111")]
