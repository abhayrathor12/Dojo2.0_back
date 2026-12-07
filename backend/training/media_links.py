"""Recognise video links so the frontend can embed them."""
import re
from urllib.parse import parse_qs, urlparse

_YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


def youtube_id(url):
    u = urlparse(url)
    host = (u.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    vid = None
    if host == "youtu.be":
        vid = u.path.lstrip("/").split("/")[0]
    elif host in ("youtube.com", "youtube-nocookie.com", "music.youtube.com"):
        if u.path == "/watch":
            vid = parse_qs(u.query).get("v", [None])[0]
        else:
            parts = [p for p in u.path.split("/") if p]
            if len(parts) >= 2 and parts[0] in ("embed", "shorts", "live", "v"):
                vid = parts[1]
    return vid if vid and _YT_ID.match(vid) else None


def vimeo_id(url):
    u = urlparse(url)
    host = (u.hostname or "").lower().removeprefix("www.")
    if host in ("vimeo.com", "player.vimeo.com"):
        m = re.search(r"/(?:video/)?(\d+)", u.path)
        return m.group(1) if m else None
    return None


def video_player(url):
    """-> {"type": "youtube"|"vimeo"|"direct", "url": <embeddable url>}"""
    if vid := youtube_id(url):
        return {"type": "youtube", "url": f"https://www.youtube-nocookie.com/embed/{vid}?rel=0"}
    if vid := vimeo_id(url):
        return {"type": "vimeo", "url": f"https://player.vimeo.com/video/{vid}"}
    return {"type": "direct", "url": url}
