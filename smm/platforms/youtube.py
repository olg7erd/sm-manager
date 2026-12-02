"""YouTube Data API v3: upload jako prywatny z publishAt + własna miniatura.

Wymaga: google.client_id, google.client_secret (wspólny klient OAuth) oraz google.refresh_token
osobno dla każdej marki (OAuth, zakresy: youtube.upload, youtube, drive — to samo konto obsługuje Dysk).
Przed wysyłką sprawdzamy, że token należy do kanału z configu marki (youtube.channel_id).
Filmy oznaczamy jako syntetyczne (status.containsSyntheticMedia), gdy ai_generated.
Uwaga: projekt Google Cloud bez audytu YouTube API wymusza status "private" na zawsze —
wtedy publishAt nie zadziała. Patrz README.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

import requests

from . import cred
from ..store import Video, is_todo

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
THUMB_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
API = "https://www.googleapis.com/youtube/v3"
CHUNK = 16 * 1024 * 1024


def access_token(brand: str) -> str:
    r = requests.post(TOKEN_URL, data={
        "client_id": cred("google", "client_id", brand),
        "client_secret": cred("google", "client_secret", brand),
        "refresh_token": cred("google", "refresh_token", brand),
        "grant_type": "refresh_token",
    }, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def my_channel(tok: str) -> dict:
    r = requests.get(f"{API}/channels", params={"part": "snippet", "mine": "true"},
                     headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    r.raise_for_status()
    items = r.json().get("items") or []
    return {"id": items[0]["id"], "title": items[0]["snippet"]["title"]} if items else {}


def check_channel(v: Video, tok: str) -> None:
    want = v.config().get("youtube", {}).get("channel_id")
    if is_todo(want):
        raise SystemExit(f"ODMOWA: marka {v.brand} nie ma youtube.channel_id w config/channel.yaml")
    got = my_channel(tok)
    if got.get("id") != want:
        raise SystemExit(f"ODMOWA: klucz marki {v.brand} wskazuje kanał {got or '—'}, a oczekiwano {want}. "
                         "Nic nie wysłano.")


def build_body(v: Video) -> dict:
    cfg = v.config()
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
    st = {"selfDeclaredMadeForKids": bool(yt.get("made_for_kids", cfg["youtube"]["made_for_kids"])),
          "containsSyntheticMedia": v.ai_generated()}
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
    tok = access_token(v.brand)
    check_channel(v, tok)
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
    if v.ai_generated() and video["status"].get("containsSyntheticMedia"):
        result["ai_label"] = "potwierdzone przy zapisie"
    elif v.ai_generated():
        # przy wysyłce YouTube potrafi pominąć to pole → ustawiamy je osobnym zapisem statusu
        st = requests.get(f"{API}/videos", params={"part": "status", "id": vid}, headers=auth,
                          timeout=30).json()["items"][0]["status"]
        st["containsSyntheticMedia"] = True
        u = requests.put(f"{API}/videos", params={"part": "status"}, json={"id": vid, "status": st},
                         headers={**auth, "Content-Type": "application/json"}, timeout=60)
        if u.ok and u.json().get("status", {}).get("containsSyntheticMedia"):
            result["ai_label"] = "potwierdzone przy zapisie"
        else:
            result["warning_ai"] = "YouTube nie potwierdził oznaczenia AI — ustaw je ręcznie w Studio."
    if body["status"].get("publishAt") and not video["status"].get("publishAt"):
        result["warning"] = ("YouTube nie przyjął publishAt — prawdopodobnie projekt API nie przeszedł audytu "
                             "i film jest zablokowany jako prywatny.")
    return result


def verify(v: Video) -> dict:
    """Po wysyłce: czy YouTube przetworzył film w pełnej jakości i czy ma oznaczenie AI."""
    vid = (v.data.get("results", {}).get("youtube") or {}).get("id")
    if not vid:
        raise SystemExit("Film nie był jeszcze wysłany na YouTube")
    tok = access_token(v.brand)
    r = requests.get(f"{API}/videos", params={"id": vid, "part": "status,processingDetails,fileDetails,contentDetails"},
                     headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    r.raise_for_status()
    items = r.json().get("items") or []
    if not items:
        raise SystemExit(f"YouTube nie zwrócił filmu {vid}")
    it = items[0]
    vs = ((it.get("fileDetails") or {}).get("videoStreams") or [{}])[0]
    src = v.data.get("source", {}).get("info", {})
    out = {
        "processing": (it.get("processingDetails") or {}).get("processingStatus"),
        "uploaded": f"{vs.get('widthPixels', '?')}×{vs.get('heightPixels', '?')}",
        "source": f"{src.get('width', '?')}×{src.get('height', '?')}",
        "definition": (it.get("contentDetails") or {}).get("definition"),  # hd / sd
        # API nie zwraca tego pola przy odczycie → pokazujemy potwierdzenie z chwili zapisu
        "ai_label": it["status"].get("containsSyntheticMedia",
                                     (v.data.get("results", {}).get("youtube") or {}).get("ai_label")),
        "privacy": it["status"].get("privacyStatus"),
    }
    if vs.get("widthPixels") and src.get("width") and \
            sorted((vs["widthPixels"], vs["heightPixels"])) != sorted((src["width"], src["height"])):
        out["warning"] = "Rozdzielczość na YouTube różni się od pliku źródłowego!"
    if out["processing"] != "succeeded":
        out["note"] = "Przetwarzanie trwa — HD/4K pojawia się po kilku–kilkunastu minutach. Sprawdź ponownie."
    return out
