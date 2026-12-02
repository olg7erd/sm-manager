"""Dane dostępowe: zmienne środowiskowe lub ~/.config/sm-manager/credentials.yaml (NIGDY w repo)."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

CRED_FILE = Path(os.environ.get("SMM_CREDENTIALS", Path.home() / ".config/sm-manager/credentials.yaml"))


def cred(section: str, key: str) -> str:
    env = f"SMM_{section}_{key}".upper()
    if os.environ.get(env):
        return os.environ[env]
    if CRED_FILE.exists():
        data = yaml.safe_load(CRED_FILE.read_text()) or {}
        val = (data.get(section) or {}).get(key)
        if val:
            return str(val)
    raise SystemExit(f"Brak danych dostępowych: {section}.{key} (zmienna {env} albo {CRED_FILE})")
