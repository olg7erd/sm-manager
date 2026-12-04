"""Model filmu (videos/<slug>/video.yaml), walidacja i bramka akceptacji."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
VIDEOS = ROOT / "videos"
MEDIA = ROOT / "media"          # duże pliki, poza gitem
CONFIG = ROOT / "config" / "channel.yaml"

STATUSES = ["draft", "approved", "scheduled", "published"]
PLATFORMS = ["youtube", "facebook", "instagram"]


def _merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in (b or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def brands() -> list[str]:
    return list((yaml.safe_load(CONFIG.read_text(encoding="utf-8")).get("brands") or {}).keys())


def load_config(brand: str | None = None) -> dict:
    """Konfiguracja wspólna; z `brand` — scalona z sekcją brands.<brand> (cfg["brand"] = nazwa marki)."""
    raw = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    all_brands = raw.pop("brands", {}) or {}
    if brand is None:
        return raw
    if brand not in all_brands:
        raise SystemExit(f"Nieznana marka „{brand}”. Dostępne: {', '.join(all_brands)}")
    cfg = _merge(raw, all_brands[brand])
    cfg["brand"] = brand
    return cfg


def is_todo(v) -> bool:
    return v in (None, "", "TODO") or (isinstance(v, str) and v.strip().upper().startswith("TODO"))


class Video:
    def __init__(self, slug: str):
        self.slug = slug
        self.dir = VIDEOS / slug
        self.path = self.dir / "video.yaml"
        self.approval_path = self.dir / "approval.json"
        self.data: dict = yaml.safe_load(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    @property
    def brand(self) -> str:
        b = self.data.get("brand")
        if not b:
            raise SystemExit(f"{self.slug}: brak pola `brand` w video.yaml (ustna / wytlumacz)")
        return b

    def config(self) -> dict:
        return load_config(self.brand)

    def ai_generated(self) -> bool:
        v = self.data.get("ai_generated")
        return bool(self.config().get("ai_generated", True) if v is None else v)

    # --- zapis/odczyt -----------------------------------------------------
    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            yaml.safe_dump(self.data, allow_unicode=True, sort_keys=False, width=100),
            encoding="utf-8",
        )

    @property
    def media_dir(self) -> Path:
        return MEDIA / self.slug

    @property
    def video_file(self) -> Path | None:
        f = self.data.get("source", {}).get("file")
        return (ROOT / f) if f else None

    @property
    def thumbnail(self) -> Path | None:
        t = self.data.get("thumbnail")
        return (self.dir / t) if t else None

    @property
    def cover(self) -> Path | None:
        c = self.data.get("cover")
        return (self.dir / c) if c else None

    @property
    def story_image(self) -> Path | None:
        st = self.data.get("story") or {}
        return (self.dir / st["image"]) if st.get("enabled") and st.get("image") else None

    def publish_at(self) -> datetime | None:
        v = self.data.get("publish_at")
        if not v:
            return None
        dt = v if isinstance(v, datetime) else datetime.fromisoformat(str(v))
        if dt.tzinfo is None:
            raise ValueError("publish_at musi mieć strefę czasową, np. 2026-12-08T18:00:00+01:00")
        return dt

    def enabled_platforms(self) -> list[str]:
        p = self.data.get("platforms", {})
        return [k for k in PLATFORMS if p.get(k, {}).get("enabled")]

    # --- hash treści, który akceptuje użytkownik ---------------------------
    def content_hash(self) -> str:
        h = hashlib.sha256()
        # Termin publikacji NIE wchodzi do hasha: akceptujemy treść, a termin podaje użytkownik osobno.
        payload = {
            "brand": self.data.get("brand"),
            "ai_generated": self.data.get("ai_generated"),
            "platforms": self.data.get("platforms"),
            "source": self.data.get("source", {}).get("url") or "",
            "story": {k: v for k, v in (self.data.get("story") or {}).items() if k != "sticker_box"},
        }
        h.update(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode())
        for f in (self.thumbnail, self.cover, self.story_image, self.video_file):
            if f and f.exists():
                h.update(f.name.encode())
                with open(f, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
        return h.hexdigest()[:12]

    def approval(self) -> dict | None:
        if self.approval_path.exists():
            return json.loads(self.approval_path.read_text())
        return None

    def is_approved(self) -> bool:
        a = self.approval()
        return bool(a) and a["hash"] == self.content_hash()

    def approve(self, expected_hash: str) -> None:
        current = self.content_hash()
        if expected_hash != current:
            raise SystemExit(
                f"Hash {expected_hash} nie zgadza się z aktualną treścią ({current}). "
                "Treść zmieniła się od podglądu — wygeneruj podgląd ponownie i poproś o akceptację."
            )
        problems = [p for p in self.validate() if p.startswith("BŁĄD")]
        if problems:
            raise SystemExit("Nie można zatwierdzić:\n" + "\n".join(problems))
        self.approval_path.write_text(json.dumps({
            "hash": current,
            "approved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }, indent=2))
        self.data["status"] = "approved"
        self.save()

    # --- walidacja --------------------------------------------------------
    def validate(self) -> list[str]:
        out: list[str] = []
        err = lambda m: out.append("BŁĄD: " + m)
        warn = lambda m: out.append("Uwaga: " + m)

        try:
            cfg = self.config()
        except SystemExit as e:
            return ["BŁĄD: " + str(e)]
        vf = self.video_file
        if not vf or not vf.exists():
            err("brak pliku wideo (source.file)")
        else:
            out += quality_issues(vf, cfg)
        if not self.enabled_platforms():
            err("żadna platforma nie jest włączona")
        try:
            pa = self.publish_at()
        except ValueError as e:
            err(str(e)); pa = None
        now = datetime.now(timezone.utc)
        if pa is not None and pa < now + timedelta(minutes=15):
            warn("termin publikacji jest w przeszłości lub za mniej niż 15 min")

        p = self.data.get("platforms", {})
        yt = p.get("youtube", {})
        if yt.get("enabled"):
            if is_todo(cfg.get("youtube", {}).get("channel_id")):
                err(f"YouTube: marka {self.brand} nie ma ustawionego youtube.channel_id")
            t, d = yt.get("title", ""), yt.get("description", "")
            if not t: err("YouTube: brak tytułu")
            if len(t) > 100: err(f"YouTube: tytuł ma {len(t)} znaków (max 100)")
            if len(d) > 5000: err(f"YouTube: opis ma {len(d)} znaków (max 5000)")
            if "<" in t + d or ">" in t + d: err("YouTube: znaki < > są niedozwolone w tytule/opisie")
            tags_len = sum(len(x) + (2 if " " in x else 0) for x in yt.get("tags", [])) + max(len(yt.get("tags", [])) - 1, 0)
            if tags_len > 500: err(f"YouTube: tagi mają łącznie {tags_len} znaków (max 500)")
            if not self.thumbnail or not self.thumbnail.exists():
                err("YouTube: brak wybranej miniatury")
            elif self.thumbnail.stat().st_size > 2 * 1024 * 1024:
                err("YouTube: miniatura > 2 MB")
        fb = p.get("facebook", {})
        if fb.get("enabled"):
            if is_todo(cfg.get("meta", {}).get("facebook_page_id")):
                err(f"Facebook: marka {self.brand} nie ma ustawionego meta.facebook_page_id")
            if not fb.get("description"): warn("Facebook: pusty opis")
            disc = (cfg.get("ai_disclosure") or {}).get("facebook")
            if self.ai_generated() and disc and disc not in fb.get("description", ""):
                err(f"Facebook: brak oznaczenia AI w opisie („{disc}”) — API FB nie ma etykiety AI")
            if pa and pa > now + timedelta(days=75):
                err("Facebook: publikację można zaplanować najwyżej ~75 dni do przodu")
        ig = p.get("instagram", {})
        if ig.get("enabled"):
            if is_todo(cfg.get("meta", {}).get("instagram_user_id")):
                err(f"Instagram: marka {self.brand} nie ma ustawionego meta.instagram_user_id")
            c = ig.get("caption", "")
            if len(c) > 2200: err(f"Instagram: opis ma {len(c)} znaków (max 2200)")
            if c.count("#") > 30: err("Instagram: więcej niż 30 hashtagów")
            if not self.cover or not self.cover.exists():
                warn("Instagram: brak okładki 9:16 (zostanie użyta klatka z filmu)")
        st = self.data.get("story") or {}
        if st.get("enabled"):
            if not self.story_image or not self.story_image.exists():
                err("Story: brak grafiki (polecenie story)")
            if not p.get(st.get("link_to", "instagram"), {}).get("enabled"):
                err(f"Story: link prowadzi do {st.get('link_to', 'instagram')}, a ta platforma jest wyłączona")
        return out


def quality_issues(path: Path, cfg: dict) -> list[str]:
    """Ostrzeżenia o jakości pliku: wysyłamy oryginał bez przekodowania, więc musi być dobry u źródła."""
    from .media import probe
    q = cfg.get("quality") or {}
    try:
        i = probe(path)
    except Exception as e:  # noqa: BLE001
        return [f"BŁĄD: nie da się odczytać pliku wideo ({e})"]
    out = []
    short = min(i["width"], i["height"])
    if short < q.get("min_short_side", 1080):
        out.append(f"Uwaga: JAKOŚĆ — rozdzielczość {i['width']}×{i['height']} (< {q.get('min_short_side', 1080)}p). "
                   "Poproś o oryginalny eksport.")
    mbps = i.get("bitrate_mbps")
    if mbps and short >= 1080 and mbps < q.get("min_bitrate_mbps", 4):
        out.append(f"Uwaga: JAKOŚĆ — bitrate {mbps} Mb/s, plik wygląda na przekompresowany "
                   "(np. przeszedł przez komunikator). Poproś o oryginał.")
    if i.get("fps") and i["fps"] > q.get("max_fps", 60) + 0.5:
        out.append(f"Uwaga: JAKOŚĆ — {i['fps']} kl./s (platformy przyjmują do {q.get('max_fps', 60)}).")
    if q.get("codecs") and i.get("codec") not in q["codecs"]:
        out.append(f"Uwaga: JAKOŚĆ — kodek {i.get('codec')} (zalecane: {', '.join(q['codecs'])}).")
    return out


def all_videos() -> list[Video]:
    if not VIDEOS.exists():
        return []
    return [Video(d.name) for d in sorted(VIDEOS.iterdir()) if (d / "video.yaml").exists()]
