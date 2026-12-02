"""Dane dostępowe: zmienne środowiskowe lub ~/.config/sm-manager/credentials.yaml (NIGDY w repo).

Klucze zależne od marki (konto YouTube/Dysk, strona FB/IG) szukane są jako
  SMM_<MARKA>_<SEKCJA>_<KLUCZ>     np. SMM_WYTLUMACZ_GOOGLE_REFRESH_TOKEN
  credentials.yaml: <marka>: {<sekcja>: {<klucz>: ...}}
Zapasowo, bez marki (SMM_GOOGLE_REFRESH_TOKEN, SMM_META_PAGE_TOKEN), WYŁĄCZNIE dla marki
z `legacy_credentials: true` (ustna) — żeby film jednej marki nigdy nie poszedł na konto drugiej.
Klucze wspólne (klient OAuth Google: client_id, client_secret) mogą być bez marki.
"""
from __future__ import annotations

import os
from pathlib import Path

import yaml

CRED_FILE = Path(os.environ.get("SMM_CREDENTIALS", Path.home() / ".config/sm-manager/credentials.yaml"))
BRAND_SCOPED = {("google", "refresh_token"), ("meta", "page_token")}


def _file() -> dict:
    return (yaml.safe_load(CRED_FILE.read_text()) or {}) if CRED_FILE.exists() else {}


def cred(section: str, key: str, brand: str | None = None) -> str:
    scoped = (section, key) in BRAND_SCOPED
    if scoped and not brand:
        raise SystemExit(f"{section}.{key} zależy od marki — wywołanie bez marki (błąd w kodzie)")
    names, fallback = [], True
    if brand:
        names.append(f"SMM_{brand}_{section}_{key}".upper())
        if scoped:
            from ..store import load_config
            fallback = bool(load_config(brand).get("legacy_credentials"))
    if fallback:
        names.append(f"SMM_{section}_{key}".upper())
    for env in names:
        if os.environ.get(env):
            return os.environ[env]
    data = _file()
    val = ((data.get(brand) or {}).get(section) or {}).get(key) if brand else None
    if not val and fallback:
        val = (data.get(section) or {}).get(key)
    if val:
        return str(val)
    raise SystemExit(f"Brak danych dostępowych: {section}.{key}"
                     f"{f' dla marki {brand}' if brand else ''} (zmienna {names[0]} albo {CRED_FILE})")
