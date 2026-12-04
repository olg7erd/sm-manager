"""Facebook (strona) i Instagram (Reels) przez Graph API.

Wymaga: meta.page_token (osobny dla każdej marki) — długoterminowy token strony z uprawnieniami
pages_manage_posts, pages_read_engagement, instagram_basic, instagram_content_publish.
Przed wysyłką sprawdzamy, że token należy do strony i konta IG z configu marki.

Oznaczenie AI: Instagram — parametr is_ai_generated (etykieta „Informacje o AI”);
Facebook — API strony nie ma takiego pola; decyzja użytkownika: bez dopisku w opisie.

Facebook: natywne planowanie (published=false + scheduled_publish_time).
Instagram: API NIE ma planowania — publikujemy dokładnie o czasie (zadanie zaplanowane).
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone

import requests

from . import cred
from ..store import Video, is_todo


def _cfg(v: Video):
    m = v.config()["meta"]
    for k in ("facebook_page_id", "instagram_user_id"):
        if is_todo(m.get(k)):
            raise SystemExit(f"ODMOWA: marka {v.brand} nie ma meta.{k} w config/channel.yaml")
    return m, f"https://graph.facebook.com/{m['graph_api_version']}"


def _token(v: Video) -> str:
    return cred("meta", "page_token", v.brand)


def check_account(v: Video, instagram: bool = False) -> None:
    """Token marki musi należeć do strony (i konta IG) z configu tej marki — inaczej nic nie wysyłamy."""
    m, base = _cfg(v)
    tok = _token(v)
    me = _check(requests.get(f"{base}/me", params={"fields": "id,name", "access_token": tok}, timeout=30))
    if str(me.get("id")) != str(m["facebook_page_id"]):
        raise SystemExit(f"ODMOWA: token marki {v.brand} należy do strony {me.get('name')} ({me.get('id')}), "
                         f"a oczekiwano {m['facebook_page_id']}. Nic nie wysłano.")
    if instagram:
        pg = _check(requests.get(f"{base}/{m['facebook_page_id']}",
                                 params={"fields": "instagram_business_account", "access_token": tok}, timeout=30))
        ig = (pg.get("instagram_business_account") or {}).get("id")
        if str(ig) != str(m["instagram_user_id"]):
            raise SystemExit(f"ODMOWA: strona marki {v.brand} ma podpięte IG {ig}, a oczekiwano "
                             f"{m['instagram_user_id']}. Nic nie wysłano.")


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
    m, _ = _cfg(v)
    fb = v.data["platforms"]["facebook"]
    pa = v.publish_at()
    fields = {"title": fb.get("title", ""), "description": fb.get("description", "")}
    if pa and pa > datetime.now(timezone.utc):
        fields.update(published="false", scheduled_publish_time=str(int(pa.timestamp())))
    else:
        fields["published"] = "true"
    if dry_run:
        return {"dry_run": True, "request": fields}
    check_account(v)
    url = f"https://graph-video.facebook.com/{m['graph_api_version']}/{m['facebook_page_id']}/videos"
    files = {"source": (v.video_file.name, open(v.video_file, "rb"), "video/mp4")}
    if v.thumbnail:
        files["thumb"] = (v.thumbnail.name, open(v.thumbnail, "rb"), "image/jpeg")
    try:
        j = _check(requests.post(url, data={**fields, "access_token": _token(v)},
                                 files=files, timeout=3600))
    finally:
        for f in files.values():
            f[1].close()
    return {"id": j["id"], "url": f"https://www.facebook.com/{m['facebook_page_id']}/videos/{j['id']}",
            "scheduled_for": pa.isoformat() if fields["published"] == "false" else "od razu"}


# --- Instagram ---------------------------------------------------------------
def _cover_url(v: Video, base: str, m: dict, token: str) -> str | None:
    """API IG przyjmuje okładkę tylko jako publiczny URL → wgrywamy ją jako NIEPUBLIKOWANE zdjęcie
    strony (niewidoczne dla odbiorców) i podajemy jego adres z CDN. Błąd → None (zostaje thumb_offset)."""
    try:
        with open(v.cover, "rb") as f:
            ph = _check(requests.post(f"{base}/{m['facebook_page_id']}/photos",
                                      data={"published": "false", "temporary": "true", "access_token": token},
                                      files={"source": (v.cover.name, f, "image/jpeg")}, timeout=120))
        info = _check(requests.get(f"{base}/{ph['id']}", params={"fields": "images", "access_token": token},
                                   timeout=30))
        imgs = sorted(info.get("images", []), key=lambda i: i.get("width", 0), reverse=True)
        return imgs[0]["source"] if imgs else None
    except SystemExit as e:
        print(f"  Instagram: nie udało się przygotować okładki ({e}) — użyję kadru z filmu")
        return None


def publish_instagram(v: Video, dry_run: bool = False, now: bool = False) -> dict:
    m, base = _cfg(v)
    ig = v.data["platforms"]["instagram"]
    pa = v.publish_at()
    t_now = datetime.now(timezone.utc)
    params = {"media_type": "REELS", "upload_type": "resumable", "caption": ig.get("caption", ""),
              "share_to_feed": "true" if ig.get("share_to_feed", True) else "false"}
    if v.ai_generated():
        params["is_ai_generated"] = "true"
    if ig.get("cover_url"):
        params["cover_url"] = ig["cover_url"]
    elif v.data.get("thumbnail_frame_time_s") is not None:
        params["thumb_offset"] = str(int(v.data["thumbnail_frame_time_s"] * 1000))
    if dry_run:
        return {"dry_run": True, "request": params,
                "cover": str(v.cover) if v.cover and not ig.get("cover_url") else None}
    if not now and pa and (pa - t_now).total_seconds() > 300:
        return {"pending": True, "due": pa.isoformat(),
                "note": "Instagram nie wspiera planowania przez API — opublikuj o czasie (zadanie zaplanowane)."}

    check_account(v, instagram=True)
    token = _token(v)
    if not ig.get("cover_url") and v.cover and v.cover.exists():
        url = _cover_url(v, base, m, token)
        if url:
            params.pop("thumb_offset", None)
            params["cover_url"] = url
    size = os.path.getsize(v.video_file)
    for attempt in range(1, 5):  # rupload losowo zwraca ProcessingFailedError → nowy kontener i ponowna próba
        c = _check(requests.post(f"{base}/{m['instagram_user_id']}/media", data={**params, "access_token": token},
                                 timeout=60))
        cid = c["id"]
        with open(v.video_file, "rb") as f:
            up = requests.post(f"https://rupload.facebook.com/ig-api-upload/{m['graph_api_version']}/{cid}",
                               headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)},
                               data=f, timeout=3600)
        if up.ok and up.json().get("success"):
            break
        print(f"  Instagram: wysyłka pliku nieudana (próba {attempt}): {up.text[:200]}")
        time.sleep(10 * attempt)
    else:
        raise SystemExit("Instagram: wysyłka pliku nie powiodła się po 4 próbach")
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
