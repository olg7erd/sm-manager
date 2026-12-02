"""sm-manager — przygotowanie, akceptacja i publikacja filmów.

  python -m smm.cli new <slug> --source <plik|URL> [--notes "..."]
  python -m smm.cli frames <slug> [-n 12]
  python -m smm.cli thumb <slug> --frame N --text "..." [--name v1] [--position left|right|bottom] [--highlight SŁOWO] [--select]
  python -m smm.cli cover <slug> --frame N --text "..."
  python -m smm.cli brand <slug> --template hook|new|combo --frame N --hook "Chcesz być|+*bogaty?*" [--title ...] [--select]
  python -m smm.cli preview <slug>
  python -m smm.cli approve <slug> --hash <hash z podglądu>     # TYLKO po akceptacji użytkownika
  python -m smm.cli publish <slug> [--platform youtube] [--dry-run]
  python -m smm.cli status
"""
from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import brand, media, preview
from .store import MEDIA, ROOT, Video, all_videos, load_config


def next_slot(cfg: dict, after: datetime | None = None) -> datetime:
    tz = ZoneInfo(cfg.get("timezone", "Europe/Warsaw"))
    now = (after or datetime.now(tz)).astimezone(tz) + timedelta(hours=12)
    taken = {str(v.data.get("publish_at")) for v in all_videos()}
    for day in range(0, 120):
        d = (now + timedelta(days=day)).date()
        for s in sorted(cfg.get("publish_slots", []), key=lambda s: s["time"]):
            if s["weekday"] != d.weekday():
                continue
            hh, mm = map(int, s["time"].split(":"))
            cand = datetime(d.year, d.month, d.day, hh, mm, tzinfo=tz)
            if cand > now and cand.isoformat() not in taken:
                return cand
    return now.replace(minute=0, second=0, microsecond=0)


def cmd_new(a):
    cfg = load_config()
    v = Video(a.slug)
    if v.path.exists():
        raise SystemExit(f"{a.slug} już istnieje")
    MEDIA.joinpath(a.slug).mkdir(parents=True, exist_ok=True)
    src = a.source
    if src.startswith(("http://", "https://")):
        name = a.filename or "source.mp4"
        dest = MEDIA / a.slug / name
        print(f"Pobieram {src} …")
        media.download(src, dest)
        url = src
    else:
        dest = MEDIA / a.slug / Path(src).name
        shutil.copy2(src, dest)
        url = None
    info = media.probe(dest)
    footers, tags = cfg.get("footers", {}), cfg.get("default_tags", {})
    hashtags = " ".join(cfg.get("default_hashtags", {}).get("instagram", []))
    v.data = {
        "slug": a.slug,
        "status": "draft",
        "working_title": a.title or a.slug,
        "notes": a.notes or "",
        "source": {"url": url, "file": str(dest.relative_to(ROOT)), "info": info},
        "publish_at": next_slot(cfg).isoformat(),
        "thumbnail": None,
        "thumbnail_frame_time_s": None,
        "cover": None,
        "platforms": {
            "youtube": {"enabled": True, "title": "", "description": "\n\n" + (footers.get("youtube") or "").strip(),
                        "tags": list(tags.get("youtube", []))},
            "facebook": {"enabled": True, "title": "", "description": "\n\n" + (footers.get("facebook") or "").strip()},
            "instagram": {"enabled": True, "caption": ("\n\n" + hashtags).rstrip(), "share_to_feed": True},
        },
        "results": {},
    }
    v.save()
    print(json.dumps(info, indent=2))
    print(f"Utworzono {v.path.relative_to(ROOT)}; proponowany termin: {v.data['publish_at']}")


def cmd_frames(a):
    v = Video(a.slug)
    frames = media.extract_frames(v.video_file, v.media_dir / "frames", a.n)
    for f in frames:
        print(f"#{f['index']:2d}  t={f['time_s']:7.2f}s  ostrość={f['sharpness']}")
    print(f"Stykówka: {v.media_dir / 'frames' / 'contact_sheet.jpg'}")


def _frame(v: Video, idx: int, at: float | None) -> tuple[Path, float]:
    if at is not None:
        out = v.media_dir / "frames" / f"at_{at:.2f}.jpg"
        out.parent.mkdir(parents=True, exist_ok=True)
        import subprocess
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{at}", "-i", str(v.video_file),
                        "-frames:v", "1", "-q:v", "2", str(out)], check=True)
        return out, at
    f = v.media_dir / "frames" / f"frame_{idx:02d}.jpg"
    if not f.exists():
        raise SystemExit("Najpierw uruchom: frames")
    dur = v.data["source"]["info"]["duration_s"]
    n = len(list(f.parent.glob("frame_*.jpg")))
    return f, round(dur * (0.05 + 0.9 * idx / max(n - 1, 1)), 2)


def cmd_thumb(a):
    v = Video(a.slug)
    frame, t = _frame(v, a.frame, a.at)
    dest = v.dir / "thumbnails" / f"{a.name}.jpg"
    media.compose_thumbnail(frame, a.text, dest, load_config(), position=a.position,
                            focus_x=a.focus, highlight=a.highlight)
    if a.select:
        v.data["thumbnail"] = str(dest.relative_to(v.dir))
        v.data["thumbnail_frame_time_s"] = t
        v.save()
    print(dest)


def cmd_cover(a):
    v = Video(a.slug)
    frame, _ = _frame(v, a.frame, a.at)
    dest = v.dir / "thumbnails" / "cover_ig.jpg"
    media.compose_thumbnail(frame, a.text, dest, load_config(), size=(1080, 1920),
                            position="center", focus_x=a.focus, highlight=a.highlight)
    v.data["cover"] = str(dest.relative_to(v.dir))
    v.save()
    print(dest)


def cmd_brand(a):
    v = Video(a.slug)
    frame, t = _frame(v, a.frame, a.at)
    dest = v.dir / "thumbnails" / f"{a.name}.jpg"
    logo = ROOT / a.logo if a.logo else (ROOT / "assets/logo.png")
    brand.render(a.template, frame, dest, hook=a.hook, title=a.title, pos=a.pos, seed=a.seed,
                 logo=logo, focus_x=a.focus, show_logo=False if a.no_logo else None)
    if a.select:
        rel = str(dest.relative_to(v.dir))
        v.data["thumbnail"] = rel
        v.data["cover"] = rel          # 9:16 — ten sam obraz jako okładka Reelsa
        v.data["thumbnail_frame_time_s"] = t
        v.save()
    print(dest)


def cmd_select(a):
    v = Video(a.slug)
    p = v.dir / "thumbnails" / f"{a.name}.jpg"
    if not p.exists():
        raise SystemExit(f"Brak {p}")
    v.data["thumbnail"] = str(p.relative_to(v.dir))
    if v.data.get("source", {}).get("info", {}).get("vertical"):
        v.data["cover"] = v.data["thumbnail"]
    v.save()
    print(f"Wybrana miniatura: {p.name}")


def cmd_preview(a):
    v = Video(a.slug)
    out = preview.build(v, v.dir / "preview.html")
    for i in v.validate():
        print(i)
    print(f"Hash wersji: {v.content_hash()}")
    print(out)


def cmd_approve(a):
    v = Video(a.slug)
    v.approve(a.hash)
    print(f"Zatwierdzono {a.slug} (hash {a.hash}).")


def cmd_publish(a):
    from .platforms import meta, youtube
    v = Video(a.slug)
    if not a.dry_run and not v.is_approved():
        raise SystemExit("ODMOWA: brak aktualnej akceptacji. Treść zmieniła się po akceptacji albo nie była "
                         "zatwierdzona. Wygeneruj podgląd, pokaż go użytkownikowi i uruchom approve.")
    targets = [a.platform] if a.platform else v.enabled_platforms()
    results = v.data.setdefault("results", {})
    fns = {"youtube": youtube.publish, "facebook": meta.publish_facebook,
           "instagram": lambda vid, dry_run: meta.publish_instagram(vid, dry_run, force_now=a.now)}
    for p in targets:
        if p not in v.enabled_platforms():
            continue
        if results.get(p, {}).get("id") and not a.dry_run:
            print(f"{p}: już wysłane ({results[p].get('url')}) — pomijam")
            continue
        print(f"{p}: {'symulacja' if a.dry_run else 'wysyłam'} …")
        r = fns[p](v, dry_run=a.dry_run)
        print(json.dumps(r, indent=2, ensure_ascii=False))
        if not a.dry_run:
            results[p] = r
            v.save()
    if not a.dry_run:
        done = [p for p in v.enabled_platforms() if results.get(p, {}).get("id")]
        if len(done) == len(v.enabled_platforms()):
            v.data["status"] = "scheduled"
            v.save()


def cmd_status(a):
    for v in all_videos():
        appr = "zatwierdzony" if v.is_approved() else ("ZMIENIONY po akceptacji" if v.approval() else "czeka na akceptację")
        res = v.data.get("results", {})
        plat = ", ".join(f"{p}{'✓' if res.get(p, {}).get('id') else ('⏳' if res.get(p, {}).get('pending') else '')}"
                         for p in v.enabled_platforms())
        print(f"{v.slug:40s} {v.data.get('status'):10s} {appr:24s} {v.data.get('publish_at')}  [{plat}]")


def main():
    ap = argparse.ArgumentParser(prog="smm", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)

    p = sp.add_parser("new"); p.add_argument("slug"); p.add_argument("--source", required=True)
    p.add_argument("--notes"); p.add_argument("--title"); p.add_argument("--filename"); p.set_defaults(fn=cmd_new)
    p = sp.add_parser("frames"); p.add_argument("slug"); p.add_argument("-n", type=int, default=12); p.set_defaults(fn=cmd_frames)
    for name, fn in (("thumb", cmd_thumb), ("cover", cmd_cover)):
        p = sp.add_parser(name); p.add_argument("slug"); p.add_argument("--frame", type=int, default=0)
        p.add_argument("--at", type=float, help="czas klatki w sekundach (zamiast --frame)")
        p.add_argument("--text", required=True); p.add_argument("--highlight")
        p.add_argument("--focus", type=float, default=0.5, help="0=lewa, 1=prawa krawędź kadru")
        if name == "thumb":
            p.add_argument("--name", default="v1"); p.add_argument("--position", default="left", choices=["left", "right", "bottom"])
            p.add_argument("--select", action="store_true")
        p.set_defaults(fn=fn)
    p = sp.add_parser("brand", help="miniatura w stylu ustna.ai (9:16)"); p.add_argument("slug")
    p.add_argument("--template", default="hook", choices=["hook", "new", "combo"])
    p.add_argument("--frame", type=int, default=0); p.add_argument("--at", type=float)
    p.add_argument("--hook", help="pytanie/cytat; | = nowa linia, *słowo* = czerwone, +linia = większa")
    p.add_argument("--title", help="tytuł do etykiety pod „Nowy film”")
    p.add_argument("--pos", default="top", choices=["top", "low"]); p.add_argument("--seed", type=int, default=7)
    p.add_argument("--focus", type=float, default=0.5); p.add_argument("--logo"); p.add_argument("--no-logo", action="store_true")
    p.add_argument("--name", default="v1"); p.add_argument("--select", action="store_true"); p.set_defaults(fn=cmd_brand)
    p = sp.add_parser("select"); p.add_argument("slug"); p.add_argument("name"); p.set_defaults(fn=cmd_select)
    p = sp.add_parser("preview"); p.add_argument("slug"); p.set_defaults(fn=cmd_preview)
    p = sp.add_parser("approve"); p.add_argument("slug"); p.add_argument("--hash", required=True); p.set_defaults(fn=cmd_approve)
    p = sp.add_parser("publish"); p.add_argument("slug"); p.add_argument("--platform", choices=["youtube", "facebook", "instagram"])
    p.add_argument("--dry-run", action="store_true"); p.add_argument("--now", action="store_true", help="Instagram: publikuj natychmiast")
    p.set_defaults(fn=cmd_publish)
    p = sp.add_parser("status"); p.set_defaults(fn=cmd_status)

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
