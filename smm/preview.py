"""Strona podglądu do akceptacji: wszystko, co pójdzie na platformy, w jednym pliku HTML."""
from __future__ import annotations

import base64
import html
from pathlib import Path
from zoneinfo import ZoneInfo

from .store import Video

CSS = """
:root{--bg:#f6f6f4;--card:#fff;--fg:#16161a;--muted:#6b6b72;--line:#e3e3df;--err:#c62828;--warn:#a15c00;--ok:#1b7a3d}
@media (prefers-color-scheme:dark){:root{--bg:#121214;--card:#1c1c20;--fg:#ececef;--muted:#9a9aa3;--line:#2c2c32;--err:#ff6b6b;--warn:#ffb74d;--ok:#5fd08a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:980px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:0 0 12px}
.meta{color:var(--muted);margin-bottom:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px;margin-bottom:16px}
.hash{font:600 15px ui-monospace,monospace;background:var(--bg);padding:2px 8px;border-radius:6px}
.thumbs{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px}
.thumbs figure{margin:0}.thumbs img{width:100%;border-radius:8px;display:block;border:3px solid transparent}
.thumbs .sel img{border-color:var(--ok)}figcaption{font-size:13px;color:var(--muted);margin-top:4px}
.cover img{max-width:220px}
pre{white-space:pre-wrap;word-break:break-word;font:14px/1.5 system-ui,sans-serif;margin:0;background:var(--bg);padding:12px;border-radius:8px}
.lbl{font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);margin:12px 0 4px}
.issues li{margin:2px 0}.e{color:var(--err)}.w{color:var(--warn)}.okk{color:var(--ok)}
.tags span{display:inline-block;background:var(--bg);border-radius:12px;padding:1px 10px;margin:2px;font-size:13px}
"""


def _img(path: Path) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()


def build(v: Video, out: Path) -> Path:
    cfg = v.config()
    esc = html.escape
    d = v.data
    tz = ZoneInfo(cfg.get("timezone", "Europe/Warsaw"))
    pa = v.publish_at()
    days = ["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"]
    if pa:
        lp = pa.astimezone(tz)
        when = f"{days[lp.weekday()]} {lp:%d.%m.%Y, %H:%M} ({cfg.get('timezone')})"
    else:
        when = "do ustalenia (podasz termin osobno)"
    issues = v.validate()
    h = v.content_hash()

    ai = "TAK — oznaczony jako treść AI" if v.ai_generated() else "NIE (wyłączone dla tego filmu)"
    parts = [f"<main><h1>{esc(d.get('working_title') or v.slug)}</h1>",
             f"<div class=meta>Marka: <b>{esc(cfg.get('channel_name') or v.brand)}</b> · AI: <b>{esc(ai)}</b></div>",
             f"<div class=meta>Publikacja: <b>{esc(when)}</b> · Platformy: <b>{', '.join(v.enabled_platforms()) or '—'}</b>"
             f" · Wersja do akceptacji: <span class=hash>{h}</span></div>"]

    parts.append("<div class=card><h2>Kontrola</h2>")
    if issues:
        parts.append("<ul class=issues>" + "".join(
            f"<li class={'e' if i.startswith('BŁĄD') else 'w'}>{esc(i)}</li>" for i in issues) + "</ul>")
    else:
        parts.append("<p class=okk>Wszystko w limitach platform.</p>")
    info = d.get("source", {}).get("info")
    if info:
        extra = "".join(f", {lbl}{info[k]}{unit}" for k, lbl, unit in
                        (("codec", "", ""), ("fps", "", " kl./s"), ("bitrate_mbps", "", " Mb/s")) if info.get(k))
        parts.append(f"<p class=meta>Plik (wysyłany bez przekodowania): {info['width']}×{info['height']}, "
                     f"{info['duration_s']:.0f} s, {info['size_mb']} MB{esc(extra)}</p>")
    parts.append("</div>")

    variants = sorted(v.dir.glob("thumbnails/*.jpg"))
    variants = [p for p in variants if not p.name.startswith("cover")]
    if variants:
        parts.append("<div class=card><h2>Miniatury</h2><div class=thumbs>")
        for p in variants:
            sel = v.thumbnail and p.resolve() == v.thumbnail.resolve()
            parts.append(f"<figure class={'sel' if sel else ''}><img src='{_img(p)}'><figcaption>{esc(p.stem)}"
                         f"{' — wybrana' if sel else ''}</figcaption></figure>")
        parts.append("</div>")
        if v.cover and v.cover.exists() and v.cover != v.thumbnail:
            parts.append(f"<div class=lbl>Okładka Instagram (9:16)</div><figure class=cover><img src='{_img(v.cover)}'></figure>")
        parts.append("</div>")

    p = d.get("platforms", {})
    yt = p.get("youtube", {})
    if yt.get("enabled"):
        parts.append("<div class=card><h2>YouTube</h2>"
                     f"<div class=lbl>Tytuł ({len(yt.get('title',''))}/100)</div><pre>{esc(yt.get('title',''))}</pre>"
                     f"<div class=lbl>Opis ({len(yt.get('description',''))}/5000)</div><pre>{esc(yt.get('description',''))}</pre>"
                     "<div class=lbl>Tagi</div><div class=tags>" + "".join(f"<span>{esc(t)}</span>" for t in yt.get("tags", [])) + "</div>"
                     f"<div class=lbl>Ustawienia</div><pre>Widoczność: prywatny → publiczny o czasie publikacji\n"
                     f"Dla dzieci: {'tak' if yt.get('made_for_kids', cfg['youtube']['made_for_kids']) else 'nie'}</pre></div>")
    fb = p.get("facebook", {})
    if fb.get("enabled"):
        parts.append("<div class=card><h2>Facebook</h2>"
                     f"<div class=lbl>Tytuł</div><pre>{esc(fb.get('title',''))}</pre>"
                     f"<div class=lbl>Opis</div><pre>{esc(fb.get('description',''))}</pre></div>")
    ig = p.get("instagram", {})
    if ig.get("enabled"):
        parts.append("<div class=card><h2>Instagram (Reels)</h2>"
                     f"<div class=lbl>Opis ({len(ig.get('caption',''))}/2200, hashtagi: {ig.get('caption','').count('#')}/30)</div>"
                     f"<pre>{esc(ig.get('caption',''))}</pre>"
                     f"<div class=lbl>Ustawienia</div><pre>Udostępnij też w siatce profilu: {'tak' if ig.get('share_to_feed', True) else 'nie'}</pre></div>")
    st = d.get("story") or {}
    if st.get("enabled"):
        parts.append("<div class=card><h2>Story (Instagram + Facebook)</h2>")
        g = v.dir / "story" / "story_guide.jpg"
        if v.story_image and v.story_image.exists():
            parts.append("<div class=thumbs>"
                         f"<figure class=sel><img src='{_img(v.story_image)}'><figcaption>story — do publikacji</figcaption></figure>"
                         + (f"<figure><img src='{_img(g)}'><figcaption>miejsce na naklejkę z linkiem</figcaption></figure>"
                            if g.exists() else "") + "</div>")
        parts.append(f"<div class=lbl>Naklejka z linkiem</div><pre>„{esc(st.get('link_text', 'Zobacz film'))}” → "
                     f"link do {'rolki na Instagramie' if st.get('link_to', 'instagram') == 'instagram' else esc(st['link_to'])}, "
                     f"wycentrowana pod tytułem\nKiedy: ok. 3 min po publikacji rolki · Udostępnij na: "
                     f"{esc(' + '.join(st.get('share_to', ['instagram', 'facebook'])))}\n"
                     "Półautomat: przygotowuję grafikę i link, naklejkę dodajesz w aplikacji (API jej nie obsługuje).</pre></div>")
    parts.append("</main>")

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"<!doctype html><html lang=pl><head><meta charset=utf-8>"
                   f"<meta name=viewport content='width=device-width,initial-scale=1'>"
                   f"<title>Podgląd: {esc(v.slug)}</title><style>{CSS}</style></head><body>{''.join(parts)}</body></html>",
                   encoding="utf-8")
    return out
