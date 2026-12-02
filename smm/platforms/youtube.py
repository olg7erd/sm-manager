"""YouTube Data API v3: upload jako prywatny z publishAt + własna miniatura.

Wymaga: client_id, client_secret, refresh_token (OAuth, zakres youtube.upload + youtube).
Uwaga: projekt Google Cloud bez audytu YouTube API wymusza status "private" na zawsze —
wtedy publishAt nie zadziała. Patrz README.
"""
from __future__ import annotations

import json
import os
from datetime import timezone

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
        "client_id": cred("youtube", "client_id"),
        "client_secret": cred("youtube", "client_secret"),
        "refresh_token": cred("youtube", "refresh_token"),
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
        "status": {
            "privacyStatus": "private",
            "publishAt": v.publish_at().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            "selfDeclaredMadeForKids": bool(yt.get("made_for_kids", cfg["youtube"]["made_for_kids"])),
        },
    }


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
    if not video["status"].get("publishAt"):
        result["warning"] = ("YouTube nie przyjął publishAt — prawdopodobnie projekt API nie przeszedł audytu "
                             "i film jest zablokowany jako prywatny.")
    return result
