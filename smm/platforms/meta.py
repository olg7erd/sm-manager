"""Facebook (strona) i Instagram (Reels) przez Graph API.

Wymaga: meta.page_token — długoterminowy token strony z uprawnieniami
pages_manage_posts, pages_read_engagement, instagram_basic, instagram_content_publish.

Facebook: natywne planowanie (published=false + scheduled_publish_time).
Instagram: API NIE ma planowania — publikujemy dokładnie o czasie (zadanie zaplanowane).
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone

import requests

from . import cred
from ..store import Video, load_config


def _cfg():
    m = load_config()["meta"]
    return m, f"https://graph.facebook.com/{m['graph_api_version']}"


def _check(r: requests.Response) -> dict:
    try:
        j = r.json()
    except ValueError:
        r.raise_for_status(); raise
    if not r.ok or "error" in j:
        raise SystemExit(f"Graph API błąd {r.status_code}: {j.get('error', j)}")
    return j


# --- Facebook ----------------------------------------------------------------
def publish_facebook(v: Video, dry_run: bool = False) -> dict:
    m, _ = _cfg()
    fb = v.data["platforms"]["facebook"]
    pa = v.publish_at()
    fields = {"title": fb.get("title", ""), "description": fb.get("description", "")}
    if pa and pa > datetime.now(timezone.utc):
        fields.update(published="false", scheduled_publish_time=str(int(pa.timestamp())))
    else:
        fields["published"] = "true"
    if dry_run:
        return {"dry_run": True, "request": fields}
    url = f"https://graph-video.facebook.com/{m['graph_api_version']}/{m['facebook_page_id']}/videos"
    files = {"source": (v.video_file.name, open(v.video_file, "rb"), "video/mp4")}
    if v.thumbnail:
        files["thumb"] = (v.thumbnail.name, open(v.thumbnail, "rb"), "image/jpeg")
    try:
        j = _check(requests.post(url, data={**fields, "access_token": cred("meta", "page_token")},
                                 files=files, timeout=3600))
    finally:
        for f in files.values():
            f[1].close()
    return {"id": j["id"], "url": f"https://www.facebook.com/{m['facebook_page_id']}/videos/{j['id']}",
            "scheduled_for": pa.isoformat() if fields["published"] == "false" else "od razu"}


# --- Instagram ---------------------------------------------------------------
def publish_instagram(v: Video, dry_run: bool = False, now: bool = False) -> dict:
    m, base = _cfg()
    ig = v.data["platforms"]["instagram"]
    pa = v.publish_at()
    t_now = datetime.now(timezone.utc)
    params = {"media_type": "REELS", "upload_type": "resumable", "caption": ig.get("caption", ""),
              "share_to_feed": "true" if ig.get("share_to_feed", True) else "false"}
    if ig.get("cover_url"):
        params["cover_url"] = ig["cover_url"]
    elif v.data.get("thumbnail_frame_time_s") is not None:
        params["thumb_offset"] = str(int(v.data["thumbnail_frame_time_s"] * 1000))
    if dry_run:
        return {"dry_run": True, "request": params}
    if not now and pa and (pa - t_now).total_seconds() > 300:
        return {"pending": True, "due": pa.isoformat(),
                "note": "Instagram nie wspiera planowania przez API — opublikuj o czasie (zadanie zaplanowane)."}

    token = cred("meta", "page_token")
    c = _check(requests.post(f"{base}/{m['instagram_user_id']}/media", data={**params, "access_token": token}, timeout=60))
    cid = c["id"]
    size = os.path.getsize(v.video_file)
    with open(v.video_file, "rb") as f:
        _check(requests.post(f"https://rupload.facebook.com/ig-api-upload/{m['graph_api_version']}/{cid}",
                             headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)},
                             data=f, timeout=3600))
    for _ in range(120):  # do ~10 min przetwarzania
        st = _check(requests.get(f"{base}/{cid}", params={"fields": "status_code,status", "access_token": token}, timeout=30))
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") in ("ERROR", "EXPIRED"):
            raise SystemExit(f"Instagram odrzucił wideo: {st}")
        time.sleep(5)
    else:
        raise SystemExit("Instagram: przetwarzanie trwa zbyt długo")
    pub = _check(requests.post(f"{base}/{m['instagram_user_id']}/media_publish",
                               data={"creation_id": cid, "access_token": token}, timeout=60))
    link = _check(requests.get(f"{base}/{pub['id']}", params={"fields": "permalink", "access_token": token}, timeout=30))
    return {"id": pub["id"], "url": link.get("permalink")}
