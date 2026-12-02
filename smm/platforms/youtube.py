"""YouTube Data API v3: upload jako prywatny z publishAt + własna miniatura.

Wymaga: google.client_id, google.client_secret, google.refresh_token
(OAuth, zakresy: youtube.upload, youtube, drive — to samo konto obsługuje Dysk).
Uwaga: projekt Google Cloud bez audytu YouTube API wymusza status "private" na zawsze —
wtedy publishAt nie zadziała. Patrz README.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

import requests

from . import cred
from ..store import Video, load_config

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
THUMB_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
API = "https://www.googleapis.com/youtube/v3"
CHUNK = 16 * 1024 * 1024


def access_token() -> str:
    r = requests.post(TOKEN_URL, data={
        "client_id": cred("google", "client_id"),
        "client_secret": cred("google", "client_secret"),
        "refresh_token": cred("google", "refresh_token"),
        "grant_type": "refresh_token",
    }, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def build_body(v: Video) -> dict:
    cfg = load_config()
    yt = v.data["platforms"]["youtube"]
    return {
        "snippet": {
            "title": yt["title"],
            "description": yt.get("description", ""),
            "tags": yt.get("tags", []),
            "categoryId": str(yt.get("category_id", cfg["youtube"]["category_id"])),
            "defaultLanguage": cfg.get("language", "pl"),
            "defaultAudioLanguage": cfg.get("language", "pl"),
        },
        "status": _status(v, yt, cfg),
    }


def _status(v: Video, yt: dict, cfg: dict) -> dict:
    st = {"selfDeclaredMadeForKids": bool(yt.get("made_for_kids", cfg["youtube"]["made_for_kids"]))}
    pa = v.publish_at()
    if pa and pa > datetime.now(timezone.utc):
        st.update(privacyStatus="private", publishAt=pa.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"))
    else:
        st["privacyStatus"] = "public"   # publikacja od razu
    return st


def publish(v: Video, dry_run: bool = False) -> dict:
    body = build_body(v)
    if dry_run:
        return {"dry_run": True, "request": body}
    tok = access_token()
    auth = {"Authorization": f"Bearer {tok}"}
    size = os.path.getsize(v.video_file)

    init = requests.post(UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"},
                         headers={**auth, "Content-Type": "application/json; charset=UTF-8",
                                  "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/*"},
                         data=json.dumps(body), timeout=60)
    init.raise_for_status()
    session_url = init.headers["Location"]

    offset, resp = 0, None
    with open(v.video_file, "rb") as f:
        while offset < size:
            f.seek(offset)
            chunk = f.read(CHUNK)
            end = offset + len(chunk) - 1
            resp = requests.put(session_url, data=chunk, timeout=600, headers={
                **auth, "Content-Length": str(len(chunk)), "Content-Range": f"bytes {offset}-{end}/{size}"})
            if resp.status_code == 308:
                rng = resp.headers.get("Range")
                offset = int(rng.split("-")[1]) + 1 if rng else 0
                print(f"  YouTube: {offset * 100 // size}%")
                continue
            resp.raise_for_status()
            break
    video = resp.json()
    vid = video["id"]

    result = {"id": vid, "url": f"https://youtu.be/{vid}", "studio": f"https://studio.youtube.com/video/{vid}/edit",
              "privacy": video["status"].get("privacyStatus"), "publish_at": video["status"].get("publishAt")}
    if v.thumbnail:
        t = requests.post(THUMB_URL, params={"videoId": vid}, headers={**auth, "Content-Type": "image/jpeg"},
                          data=v.thumbnail.read_bytes(), timeout=120)
        result["thumbnail"] = "ok" if t.ok else f"błąd {t.status_code}: {t.text[:300]}"
    if body["status"].get("publishAt") and not video["status"].get("publishAt"):
        result["warning"] = ("YouTube nie przyjął publishAt — prawdopodobnie projekt API nie przeszedł audytu "
                             "i film jest zablokowany jako prywatny.")
    return result
