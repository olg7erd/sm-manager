"""sm-manager — przygotowanie, akceptacja i publikacja filmów.

  python -m smm.cli new <slug> --brand ustna|wytlumacz --source <plik|URL> [--notes "..."]
  python -m smm.cli frames <slug> [-n 12]
  python -m smm.cli thumb <slug> --frame N --text "..." [--name v1] [--position left|right|bottom] [--highlight SŁOWO] [--select]
  python -m smm.cli cover <slug> --frame N --text "..."
  python -m smm.cli brand <slug> --template hook|new|combo --frame N --hook "Chcesz być|+*bogaty?*" [--title ...] [--select]
  python -m smm.cli story <slug> --frame N --title "..."        # grafika story (IG+FB) z miejscem na link
  python -m smm.cli preview <slug>
  python -m smm.cli schedule <slug> --at "2026-12-10 18:00"   # termin TYLKO od użytkownika
  python -m smm.cli approve <slug> --hash <hash z podglądu>     # TYLKO po akceptacji użytkownika
  python -m smm.cli publish <slug> [--platform youtube] [--dry-run]
  python -m smm.cli verify <slug>                              # po wysyłce: jakość i etykieta AI na YouTube
  python -m smm.cli story-ready <slug>                         # po publikacji rolki: link + story na Dysk
  python -m smm.cli drive init|tree|inbox --brand ustna|wytlumacz
  python -m smm.cli drive file <file_id> --slug <slug> --type film|miniatura|stories
  python -m smm.cli drive push <slug>                          # miniatury → Dysk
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
from .store import MEDIA, ROOT, Video, all_videos, brands, load_config, quality_issues


def _detect(v: Video) -> dict:
    """Jak wykryć wypaloną etykietę marki w kadrze: kolor + próg udziału pikseli."""
    st = v.config().get("style")
    if not isinstance(st, dict):
        return {"paper_rgb": media.PAPER_RGB, "threshold": 0.015}
    d = st.get("label_detect") or {}
    return {"paper_rgb": brand._rgb(d.get("color", st["paper"])), "threshold": float(d.get("threshold", 0.015))}


def cmd_new(a):
    cfg = load_config(a.brand)
    v = Video(a.slug)
    if v.path.exists():
        raise SystemExit(f"{a.slug} już istnieje")
    MEDIA.joinpath(a.slug).mkdir(parents=True, exist_ok=True)
    src = a.source
    if a.drive_id:
        from . import gdrive
        gdrive.use(a.brand)
        dest = MEDIA / a.slug / (a.filename or "source.mp4")
        print("Pobieram z Dysku Google …")
        gdrive.download(a.drive_id, dest)
        url = f"gdrive:{a.drive_id}"
    elif src.startswith(("http://", "https://")):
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
    fb_desc = "\n\n" + (footers.get("facebook") or "").strip()
    disc = (cfg.get("ai_disclosure") or {}).get("facebook")
    if cfg.get("ai_generated", True) and disc:
        fb_desc = fb_desc.rstrip() + "\n\n" + disc
    v.data = {
        "slug": a.slug,
        "brand": a.brand,
        "status": "draft",
        "working_title": a.title or a.slug,
        "notes": a.notes or "",
        "source": {"url": url, "file": str(dest.relative_to(ROOT)), "info": info},
        "publish_at": None,      # termin podaje użytkownik (polecenie schedule)
        "thumbnail": None,
        "thumbnail_frame_time_s": None,
        "cover": None,
        "platforms": {
            "youtube": {"enabled": True, "title": "", "description": "\n\n" + (footers.get("youtube") or "").strip(),
                        "tags": list(tags.get("youtube", []))},
            "facebook": {"enabled": True, "title": "", "description": fb_desc},
            "instagram": {"enabled": True, "caption": ("\n\n" + hashtags).rstrip(), "share_to_feed": True},
        },
        "story": {"enabled": True, "image": None, "title": None, "link_text": "Zobacz film",
                  "link_to": "instagram", "share_to": ["instagram", "facebook"]},
        "results": {},
    }
    v.save()
    print(json.dumps(info, indent=2))
    for q in quality_issues(dest, cfg):
        print(q)
    print(f"Utworzono {v.path.relative_to(ROOT)} (marka: {a.brand})")


def cmd_frames(a):
    v = Video(a.slug)
    frames = media.extract_frames(v.video_file, v.media_dir / "frames", a.n, **_detect(v))
    for f in frames:
        print(f"#{f['index']:2d}  t={f['time_s']:7.2f}s  ostrość={f['sharpness']}"
              f"{'  ← ma już napis w kadrze' if f['has_label'] else ''}")
    print(f"Stykówka: {v.media_dir / 'frames' / 'contact_sheet.jpg'}")


def _frame(v: Video, idx: int, at: float | None, image: str | None = None) -> tuple[Path, float]:
    if image:  # przygotowana klatka (np. retusz drobnego napisu) — czas podaj w --at, jeśli znany
        src = Path(image)
        out = v.media_dir / "frames" / f"custom_{src.stem}.jpg"
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, out)
        return out, at if at is not None else 0.0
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
    media.compose_thumbnail(frame, a.text, dest, v.config(), position=a.position,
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
    media.compose_thumbnail(frame, a.text, dest, v.config(), size=(1080, 1920),
                            position="center", focus_x=a.focus, highlight=a.highlight)
    v.data["cover"] = str(dest.relative_to(v.dir))
    v.save()
    print(dest)


def cmd_brand(a):
    v = Video(a.slug)
    style = v.config().get("style")
    brand.apply_style(style)
    frame, t = _frame(v, a.frame, a.at, a.image)
    if media.has_label(frame, **_detect(v)) and not a.force:
        raise SystemExit("Ten kadr ma już wypalony napis — miniatura miałaby tekst dwa razy. Wybierz inny kadr "
                         "(--frame/--at) albo --force, jeśli to pewne, że etykieta zostanie przykryta.")
    norm = lambda x: "".join(ch for ch in (x or "").lower() if ch.isalnum())
    if a.template == "combo" and norm(a.hook) == norm(a.title):
        raise SystemExit("Pytanie i tytuł są takie same — użyj szablonu new (tekst tylko raz).")
    dest = v.dir / "thumbnails" / f"{a.name}.jpg"
    logo = ROOT / (a.logo or style.get("logo") or "assets/logo.png")
    brand.render(a.template, frame, dest, hook=a.hook, title=a.title, pos=a.pos, seed=a.seed,
                 logo=logo, focus_x=a.focus, show_logo=False if a.no_logo else None)
    if a.select:
        rel = str(dest.relative_to(v.dir))
        v.data["thumbnail"] = rel
        v.data["cover"] = rel          # 9:16 — ten sam obraz jako okładka Reelsa
        v.data["thumbnail_frame_time_s"] = t
        v.save()
    print(dest)


def cmd_story(a):
    v = Video(a.slug)
    style = v.config().get("style")
    brand.apply_style(style)
    frame, _ = _frame(v, a.frame, a.at, a.image)
    if media.has_label(frame, **_detect(v)) and not a.force:
        raise SystemExit("Ten kadr ma już wypalony napis — story miałoby tekst dwa razy. Wybierz inny kadr.")
    st = v.data.setdefault("story", {"enabled": True, "link_text": "Zobacz film", "link_to": "instagram",
                                     "share_to": ["instagram", "facebook"]})
    title = a.title or st.get("title")
    if not title:
        raise SystemExit("Podaj --title (tytuł na story, składnia jak w miniaturach)")
    dest, guide = v.dir / "story" / "story.jpg", v.dir / "story" / "story_guide.jpg"
    logo = ROOT / (style.get("logo") or "assets/logo.png")
    zone = brand.render_story(frame, dest, guide, title=title, seed=a.seed, logo=logo, focus_x=a.focus,
                              title_top=a.top)
    st.update({"enabled": True, "image": str(dest.relative_to(v.dir)), "title": title, "sticker_box": zone})
    v.save()
    print(dest)
    print(guide, "(podgląd z miejscem na naklejkę — nie publikować)")


def cmd_story_ready(a):
    """Po publikacji rolki: link do rolki + grafika story na Dysk (stories/). Naklejkę dokłada użytkownik."""
    from . import gdrive
    v = Video(a.slug)
    st = v.data.get("story") or {}
    if not st.get("enabled"):
        raise SystemExit("Story wyłączone dla tego filmu.")
    if not v.is_approved():
        raise SystemExit("ODMOWA: story nie jest zatwierdzone w aktualnej wersji (zmiana po akceptacji).")
    target = st.get("link_to", "instagram")
    link = (v.data.get("results", {}).get(target) or {}).get("url")
    if not link:
        raise SystemExit(f"Brak linku do filmu na {target} — rolka jeszcze nie opublikowana?")
    img, guide = v.dir / st["image"], v.dir / "story" / "story_guide.jpg"
    gdrive.use(v.brand)
    dirs = gdrive.ensure_video_folders(a.slug)
    up = gdrive.upload(img, dirs["stories"], f"{a.slug}_story.jpg", "image/jpeg")
    if guide.exists():
        gdrive.upload(guide, dirs["stories"], f"{a.slug}_story_PODGLAD-miejsce-na-link.jpg", "image/jpeg")
    v.data.setdefault("results", {})["story"] = {
        "prepared_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "link": link, "drive_file_id": up.get("id"), "posted": False}
    v.save()
    b = st.get("sticker_box") or {}
    print(f"Link do filmu: {link}")
    print(f"Grafika: {img}  (Dysk: {gdrive.video_folder_name(a.slug)}/stories/)")
    print(f"Naklejka „{st.get('link_text', 'Zobacz film')}”: wycentrowana pod tytułem "
          f"(x {b.get('x0')}–{b.get('x1')}, y {b.get('y0')}–{b.get('y1')} na 1080×1920)")
    print("Udostępnij na: " + " + ".join(st.get("share_to", ["instagram", "facebook"])))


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


def cmd_schedule(a):
    """Ustawia termin podany przez użytkownika (czas lokalny z config, np. "2026-12-10 18:00")."""
    v = Video(a.slug)
    if a.clear:
        v.data["publish_at"] = None
    else:
        tz = ZoneInfo(v.config().get("timezone", "Europe/Warsaw"))
        dt = datetime.fromisoformat(a.at)
        dt = dt.replace(tzinfo=tz) if dt.tzinfo is None else dt
        v.data["publish_at"] = dt.isoformat()
    v.save()
    print(f"Termin {a.slug}: {v.data['publish_at'] or 'brak'}")


def cmd_publish(a):
    from .platforms import meta, youtube
    v = Video(a.slug)
    if not a.dry_run and not v.is_approved():
        raise SystemExit("ODMOWA: brak aktualnej akceptacji. Treść zmieniła się po akceptacji albo nie była "
                         "zatwierdzona. Wygeneruj podgląd, pokaż go użytkownikowi i uruchom approve.")
    if not v.data.get("publish_at") and not a.now and not a.dry_run:
        raise SystemExit("ODMOWA: brak terminu. Ustaw termin podany przez użytkownika (schedule) "
                         "albo użyj --now, jeśli użytkownik kazał publikować od razu.")
    print(f"Marka: {v.brand} ({v.config().get('channel_name')}) · oznaczenie AI: {'tak' if v.ai_generated() else 'NIE'}")
    targets = [a.platform] if a.platform else v.enabled_platforms()
    results = v.data.setdefault("results", {})
    fns = {"youtube": youtube.publish, "facebook": meta.publish_facebook,
           "instagram": lambda vid, dry_run: meta.publish_instagram(vid, dry_run, now=a.now)}
    for p in targets:
        if p not in v.enabled_platforms():
            continue
        if results.get(p, {}).get("id") and not a.dry_run:
            print(f"{p}: już wysłane ({results[p].get('url')}) — pomijam")
            continue
        print(f"{p}: {'symulacja' if a.dry_run else 'wysyłam'} …")
        if a.now:
            v.data["publish_at"] = None  # natychmiast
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


def cmd_verify(a):
    from .platforms import youtube
    v = Video(a.slug)
    print(json.dumps(youtube.verify(v), indent=2, ensure_ascii=False))


def cmd_drive(a):
    from . import gdrive
    if a.action == "push" and a.file_id and not a.slug:  # `drive push <slug>` jak w dokumentacji
        a.slug, a.file_id = a.file_id, None
    b = Video(a.slug).brand if a.slug else a.brand
    if not b:
        raise SystemExit("Podaj markę: --brand " + "|".join(brands()))
    if a.slug and a.brand and a.brand != b:
        raise SystemExit(f"Film {a.slug} należy do marki {b}, nie {a.brand}")
    gdrive.use(b)
    print(f"[Dysk: {b}]")
    if a.action == "init":
        print(json.dumps(gdrive.ensure_structure(), indent=2))
    elif a.action == "tree":
        print("\n".join(gdrive.tree()) or "(pusto)")
    elif a.action == "inbox":
        ids = gdrive.ensure_structure()
        for f in gdrive.ls(ids["inbox"]):
            vm = f.get("videoMediaMetadata") or f.get("imageMediaMetadata") or {}
            dur = f" {int(vm['durationMillis']) / 1000:.0f}s" if vm.get("durationMillis") else ""
            print(f"{f['id']}  {f['mimeType']:28s} {vm.get('width', '?')}x{vm.get('height', '?')}{dur}  "
                  f"{f['createdTime'][:10]}  {f['name']}")
    elif a.action == "file":
        if not (a.file_id and a.slug and a.type):
            raise SystemExit("drive file <file_id> --slug <slug> --type film|miniatura|stories [--rename nazwa]")
        dirs = gdrive.ensure_video_folders(a.slug)
        gdrive.move(a.file_id, dirs[a.type], a.rename)
        print(f"Przeniesiono do {gdrive.video_folder_name(a.slug)}/{gdrive.TYPES[a.type]}/")
    elif a.action == "archive":
        gdrive.move(a.file_id, gdrive.ensure_structure()["archive"])
        print("Przeniesiono do _archiwum/")
    elif a.action == "push":
        # wysyła warianty miniatur filmu do <data – temat>/miniatury/
        v = Video(a.slug)
        dirs = gdrive.ensure_video_folders(a.slug)
        for t in sorted(v.dir.glob("thumbnails/*.jpg")):
            gdrive.upload(t, dirs["miniatura"], f"{a.slug}_{t.name}", "image/jpeg")
            print(f"↑ miniatury/{a.slug}_{t.name}")
        for t in sorted(v.dir.glob("story/*.jpg")):
            gdrive.upload(t, dirs["stories"], f"{a.slug}_{t.name}", "image/jpeg")
            print(f"↑ stories/{a.slug}_{t.name}")


def cmd_status(a):
    for v in all_videos():
        appr = "zatwierdzony" if v.is_approved() else ("ZMIENIONY po akceptacji" if v.approval() else "czeka na akceptację")
        res = v.data.get("results", {})
        plat = ", ".join(f"{p}{'✓' if res.get(p, {}).get('id') else ('⏳' if res.get(p, {}).get('pending') else '')}"
                         for p in v.enabled_platforms())
        if (v.data.get("story") or {}).get("enabled"):
            sr = res.get("story") or {}
            plat += ", story" + ("✓" if sr.get("posted") else ("⏳" if sr else ""))
        print(f"{v.data.get('brand', '?'):10s} {v.slug:40s} {v.data.get('status'):10s} {appr:24s} {v.data.get('publish_at') or 'termin: —':25s}  [{plat}]")


def main():
    ap = argparse.ArgumentParser(prog="smm", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)

    p = sp.add_parser("new"); p.add_argument("slug"); p.add_argument("--source", default="")
    p.add_argument("--brand", required=True, choices=brands())
    p.add_argument("--drive-id", help="ID pliku na Dysku Google (zamiast --source)")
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
    p = sp.add_parser("brand", help="miniatura w stylu marki (9:16)"); p.add_argument("slug")
    p.add_argument("--template", default="hook", choices=["hook", "new", "combo"])
    p.add_argument("--frame", type=int, default=0); p.add_argument("--at", type=float)
    p.add_argument("--hook", help="pytanie/cytat; | = nowa linia, *słowo* = czerwone, +linia = większa")
    p.add_argument("--title", help="tytuł do etykiety pod „Nowy film”")
    p.add_argument("--pos", default="top", choices=["top", "low"]); p.add_argument("--seed", type=int, default=7)
    p.add_argument("--focus", type=float, default=0.5); p.add_argument("--logo"); p.add_argument("--no-logo", action="store_true")
    p.add_argument("--force", action="store_true", help="pozwól na kadr z wypalonym napisem")
    p.add_argument("--image", help="gotowa klatka tła 9:16 zamiast --frame (np. po retuszu napisu)")
    p.add_argument("--name", default="v1"); p.add_argument("--select", action="store_true"); p.set_defaults(fn=cmd_brand)
    p = sp.add_parser("story", help="grafika story 9:16 z miejscem na naklejkę z linkiem"); p.add_argument("slug")
    p.add_argument("--frame", type=int, default=0); p.add_argument("--at", type=float)
    p.add_argument("--title", help="tytuł na story; | = nowa linia, *słowo* = wyróżnienie")
    p.add_argument("--seed", type=int, default=7); p.add_argument("--focus", type=float, default=0.5)
    p.add_argument("--top", type=int, help="góra etykiety tytułu w px na 1920 (domyślnie 620)")
    p.add_argument("--image", help="gotowa klatka tła 9:16 zamiast --frame")
    p.add_argument("--force", action="store_true"); p.set_defaults(fn=cmd_story)
    p = sp.add_parser("story-ready", help="po publikacji rolki: link + story na Dysk"); p.add_argument("slug")
    p.set_defaults(fn=cmd_story_ready)
    p = sp.add_parser("select"); p.add_argument("slug"); p.add_argument("name"); p.set_defaults(fn=cmd_select)
    p = sp.add_parser("preview"); p.add_argument("slug"); p.set_defaults(fn=cmd_preview)
    p = sp.add_parser("approve"); p.add_argument("slug"); p.add_argument("--hash", required=True); p.set_defaults(fn=cmd_approve)
    p = sp.add_parser("publish"); p.add_argument("slug"); p.add_argument("--platform", choices=["youtube", "facebook", "instagram"])
    p.add_argument("--dry-run", action="store_true"); p.add_argument("--now", action="store_true", help="publikuj od razu (tylko na polecenie użytkownika)")
    p.set_defaults(fn=cmd_publish)
    p = sp.add_parser("schedule"); p.add_argument("slug"); p.add_argument("--at", help='np. "2026-12-10 18:00"')
    p.add_argument("--clear", action="store_true"); p.set_defaults(fn=cmd_schedule)
    p = sp.add_parser("drive"); p.add_argument("action", choices=["init", "tree", "inbox", "file", "archive", "push"])
    p.add_argument("file_id", nargs="?"); p.add_argument("--slug"); p.add_argument("--rename")
    p.add_argument("--type", choices=["film", "miniatura", "stories"]); p.add_argument("--brand", choices=brands())
    p.set_defaults(fn=cmd_drive)
    p = sp.add_parser("verify"); p.add_argument("slug"); p.set_defaults(fn=cmd_verify)
    p = sp.add_parser("status"); p.set_defaults(fn=cmd_status)

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
