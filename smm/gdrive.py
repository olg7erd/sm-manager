"""Google Drive: porządkowanie folderu publikacji, pobieranie filmów, wysyłanie miniatur.

Każda marka ma własny folder (brands.<marka>.drive.root_folder_id) i własne konto Google.
Przed użyciem: use("<marka>").

Struktura:
  <root>/
    _wrzuc-tutaj/                     ← tu użytkownik wrzuca nowe pliki
    RRRR-MM-DD – <temat>/             ← jeden folder na film (data + temat = slug)
      film/  miniatury/  stories/
    _archiwum/                        ← pliki, których nie da się przypisać

Autoryzacja: to samo konto Google co YouTube danej marki (zakres https://www.googleapis.com/auth/drive).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import requests

from .platforms.youtube import access_token
from .store import is_todo, load_config

API = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER = "application/vnd.google-apps.folder"
INBOX, ARCHIVE = "_wrzuc-tutaj", "_archiwum"
TYPES = {"film": "film", "miniatura": "miniatury", "stories": "stories"}
COMMON = {"supportsAllDrives": "true"}

_brand: str | None = None
_tok: dict[str, str] = {}


def use(brand: str) -> None:
    """Ustala markę (konto Google + folder główny) dla kolejnych operacji na Dysku."""
    global _brand
    load_config(brand)  # walidacja nazwy
    _brand = brand


def _b() -> str:
    if not _brand:
        raise SystemExit("Dysk: nie wybrano marki (gdrive.use) — błąd w kodzie")
    return _brand


def _h() -> dict:
    b = _b()
    _tok[b] = _tok.get(b) or access_token(b)
    return {"Authorization": f"Bearer {_tok[b]}"}


def _ok(r: requests.Response) -> dict:
    if not r.ok:
        raise SystemExit(f"Google Drive błąd {r.status_code}: {r.text[:400]}")
    return r.json() if r.content else {}


def root_id() -> str:
    rid = (load_config(_b()).get("drive") or {}).get("root_folder_id")
    if is_todo(rid):
        raise SystemExit(f"Brak brands.{_b()}.drive.root_folder_id w config/channel.yaml")
    return rid


# --- podstawy -----------------------------------------------------------------
def ls(folder_id: str) -> list[dict]:
    out, token = [], None
    while True:
        params = {**COMMON, "includeItemsFromAllDrives": "true", "pageSize": 1000,
                  "q": f"'{folder_id}' in parents and trashed = false",
                  "fields": "nextPageToken, files(id,name,mimeType,size,createdTime,modifiedTime,"
                            "imageMediaMetadata(width,height),videoMediaMetadata(width,height,durationMillis))",
                  "orderBy": "folder,name"}
        if token:
            params["pageToken"] = token
        j = _ok(requests.get(f"{API}/files", headers=_h(), params=params, timeout=60))
        out += j.get("files", [])
        token = j.get("nextPageToken")
        if not token:
            return out


def ensure_folder(parent: str, name: str) -> str:
    for f in ls(parent):
        if f["mimeType"] == FOLDER and f["name"] == name:
            return f["id"]
    j = _ok(requests.post(f"{API}/files", headers=_h(), params=COMMON,
                          json={"name": name, "mimeType": FOLDER, "parents": [parent]}, timeout=60))
    return j["id"]


def move(file_id: str, new_parent: str, new_name: str | None = None) -> None:
    meta = _ok(requests.get(f"{API}/files/{file_id}", headers=_h(), params={**COMMON, "fields": "parents"}, timeout=60))
    params = {**COMMON, "addParents": new_parent, "removeParents": ",".join(meta.get("parents", []))}
    _ok(requests.patch(f"{API}/files/{file_id}", headers=_h(), params=params,
                       json={"name": new_name} if new_name else {}, timeout=60))


def upload(path: Path, parent: str, name: str | None = None, mime: str = "application/octet-stream") -> dict:
    """Wysyła plik (resumable); jeśli plik o tej nazwie już jest w folderze — nadpisuje jego treść."""
    name = name or path.name
    existing = next((f for f in ls(parent) if f["name"] == name and f["mimeType"] != FOLDER), None)
    size = os.path.getsize(path)
    hdr = {**_h(), "X-Upload-Content-Type": mime, "X-Upload-Content-Length": str(size),
           "Content-Type": "application/json; charset=UTF-8"}
    if existing:
        init = requests.patch(f"{UPLOAD}/{existing['id']}", headers=hdr,
                              params={**COMMON, "uploadType": "resumable"}, data="{}", timeout=60)
    else:
        init = requests.post(UPLOAD, headers=hdr, params={**COMMON, "uploadType": "resumable"},
                             data=json.dumps({"name": name, "parents": [parent]}), timeout=60)
    if not init.ok:
        _ok(init)
    with open(path, "rb") as f:
        r = requests.put(init.headers["Location"], data=f, headers={"Content-Length": str(size)}, timeout=3600)
    return _ok(r)


def download(file_id: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(f"{API}/files/{file_id}", headers=_h(), params={**COMMON, "alt": "media"},
                      stream=True, timeout=120) as r:
        if not r.ok:
            _ok(r)
        tmp = dest.with_suffix(dest.suffix + ".part")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        tmp.rename(dest)
    return dest


# --- struktura publikacji -----------------------------------------------------
def video_folder_name(slug: str, topic: str | None = None) -> str:
    date, rest = slug[:10], slug[11:]
    return f"{date} – {topic or rest.replace('-', ' ')}"


def ensure_structure() -> dict:
    r = root_id()
    return {"root": r, "inbox": ensure_folder(r, INBOX), "archive": ensure_folder(r, ARCHIVE)}


def ensure_video_folders(slug: str, topic: str | None = None) -> dict:
    base = ensure_folder(root_id(), video_folder_name(slug, topic))
    return {"base": base, **{k: ensure_folder(base, v) for k, v in TYPES.items()}}


def tree(folder_id: str | None = None, indent: str = "") -> list[str]:
    lines = []
    for f in ls(folder_id or root_id()):
        if f["mimeType"] == FOLDER:
            lines.append(f"{indent}📁 {f['name']}/")
            lines += tree(f["id"], indent + "   ")
        else:
            mb = f" {int(f.get('size', 0)) / 1e6:.1f} MB" if f.get("size") else ""
            lines.append(f"{indent}   {f['name']}{mb}  [{f['id']}]")
    return lines
