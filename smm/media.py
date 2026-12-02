"""Pobieranie wideo, wyciąganie klatek i składanie miniatur."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageStat

from .store import ROOT


# --- pobieranie ---------------------------------------------------------------
def _direct_url(url: str) -> str:
    """Zamienia link do Google Drive / Dropbox na bezpośredni link do pobrania."""
    m = re.search(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?id=)([\w-]+)", url)
    if m:
        return f"https://drive.usercontent.google.com/download?id={m.group(1)}&export=download&confirm=t"
    if "dropbox.com" in url:
        return re.sub(r"([?&])dl=0", r"\1dl=1", url) if "dl=0" in url else url + ("&" if "?" in url else "?") + "dl=1"
    return url


def download(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(_direct_url(url), stream=True, timeout=60) as r:
        r.raise_for_status()
        if "text/html" in r.headers.get("content-type", ""):
            raise SystemExit("Link zwrócił stronę HTML zamiast pliku — sprawdź, czy plik jest udostępniony publicznie.")
        tmp = dest.with_suffix(dest.suffix + ".part")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        tmp.rename(dest)
    return dest


def probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    j = json.loads(out)
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    w, h = int(v["width"]), int(v["height"])
    rot = int(next((sd.get("rotation", 0) for sd in v.get("side_data_list", []) if "rotation" in sd), 0))
    if abs(rot) in (90, 270):
        w, h = h, w
    return {
        "duration_s": round(float(j["format"]["duration"]), 2),
        "width": w, "height": h,
        "vertical": h > w,
        "size_mb": round(int(j["format"]["size"]) / 1e6, 1),
        "codec": v["codec_name"],
        "fps": _fps(v.get("avg_frame_rate") or v.get("r_frame_rate")),
        "bitrate_mbps": round(int(v.get("bit_rate") or j["format"].get("bit_rate") or 0) / 1e6, 1) or None,
        "pix_fmt": v.get("pix_fmt"),
    }


def _fps(rate: str | None) -> float | None:
    try:
        n, d = (rate or "0/0").split("/")
        return round(int(n) / int(d), 2) if int(d) else None
    except ValueError:
        return None


# --- klatki -------------------------------------------------------------------
PAPER_RGB = (236, 224, 198)  # kremowe etykiety ustna.ai wypalone w filmie


def paper_fraction(img: Image.Image, paper_rgb: tuple[int, int, int] = PAPER_RGB) -> float:
    """Jaka część kadru to kremowy papier etykiety (>~1,5% = w kadrze jest już napis)."""
    g = img.convert("RGB").resize((180, 320))
    r, gg, b = paper_rgb
    px = g.load()
    hits = sum(1 for x in range(g.width) for y in range(g.height)
               if abs(px[x, y][0] - r) < 14 and abs(px[x, y][1] - gg) < 14 and abs(px[x, y][2] - b) < 16)
    return hits / (g.width * g.height)


def has_label(path: Path, paper_rgb: tuple[int, int, int] = PAPER_RGB, threshold: float = 0.015) -> bool:
    """Czy w kadrze jest już wypalona etykieta (kolor wykrywania i próg zależą od marki)."""
    with Image.open(path) as im:
        return paper_fraction(im, paper_rgb) > threshold
def _sharpness(img: Image.Image) -> float:
    g = img.convert("L").resize((320, int(320 * img.height / img.width)))
    return ImageStat.Stat(g.filter(ImageFilter.FIND_EDGES)).var[0]


def extract_frames(video: Path, out_dir: Path, n: int = 12, paper_rgb: tuple[int, int, int] = PAPER_RGB,
                   threshold: float = 0.015) -> list[dict]:
    """Wyciąga n klatek równomiernie (pomijając 5% z początku i końca) + robi stykówkę."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("frame_*.jpg"):
        old.unlink()
    dur = probe(video)["duration_s"]
    frames = []
    for i in range(n):
        t = dur * (0.05 + 0.9 * i / max(n - 1, 1))
        f = out_dir / f"frame_{i:02d}.jpg"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", "-q:v", "2", str(f)],
            check=True,
        )
        with Image.open(f) as im:
            frames.append({"index": i, "time_s": round(t, 2), "file": f, "sharpness": round(_sharpness(im), 1),
                           "has_label": paper_fraction(im, paper_rgb) > threshold})
    _contact_sheet(frames, out_dir / "contact_sheet.jpg")
    return frames


def _contact_sheet(frames: list[dict], dest: Path, cols: int = 4, tile_w: int = 480) -> None:
    ims = [Image.open(f["file"]) for f in frames]
    tile_h = int(tile_w * ims[0].height / ims[0].width)
    rows = (len(ims) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tile_w, rows * tile_h), "black")
    font = ImageFont.truetype(str(ROOT / "assets/fonts/Inter-SemiBold.otf"), 28)
    d = ImageDraw.Draw(sheet)
    for k, (im, fr) in enumerate(zip(ims, frames)):
        x, y = (k % cols) * tile_w, (k // cols) * tile_h
        sheet.paste(im.convert("RGB").resize((tile_w, tile_h)), (x, y))
        label = f"#{fr['index']}  {fr['time_s']:.0f}s"
        d.rectangle([x, y, x + 150, y + 42], fill=(0, 0, 0))
        d.text((x + 10, y + 6), label, font=font, fill="white")
        if fr.get("has_label"):
            d.rectangle([x, y + 46, x + 150, y + 88], fill=(165, 47, 41))
            d.text((x + 10, y + 52), "NAPIS", font=font, fill="white")
        im.close()
    sheet.save(dest, quality=85)


# --- miniatury ----------------------------------------------------------------
def _cover_crop(img: Image.Image, size: tuple[int, int], focus_x: float = 0.5) -> Image.Image:
    tw, th = size
    scale = max(tw / img.width, th / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left = int((img.width - tw) * focus_x)
    top = (img.height - th) // 2
    return img.crop((left, top, left + tw, top + th))


def _wrap(text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if font.getlength(test) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur); cur = w
    if cur:
        lines.append(cur)
    return lines


def _fit_text(text: str, font_path: str, max_w: int, max_h: int, start: int, max_lines: int = 3):
    size = start
    while size > 24:
        font = ImageFont.truetype(font_path, size)
        lines = _wrap(text, font, max_w)
        line_h = int(size * 1.08)
        if len(lines) <= max_lines and line_h * len(lines) <= max_h and all(font.getlength(l) <= max_w for l in lines):
            return font, lines, line_h
        size -= 4
    font = ImageFont.truetype(font_path, size)
    return font, _wrap(text, font, max_w), int(size * 1.08)


def compose_thumbnail(frame: Path, text: str, dest: Path, cfg: dict, *,
                      size=(1280, 720), position: str = "left", focus_x: float = 0.5,
                      highlight: str | None = None) -> Path:
    """Miniatura: kadr + gradient + duży napis z obrysem + pasek w kolorze akcentu.

    position: left | right | bottom | center — gdzie postawić tekst.
    highlight: słowo/fraza z napisu wyróżniona kolorem akcentu.
    """
    st = cfg["thumbnail"]
    W, H = size
    base = _cover_crop(Image.open(frame).convert("RGB"), size, focus_x)
    base = Image.blend(base, base.filter(ImageFilter.UnsharpMask(2, 80, 2)), 0.6)

    # gradient pod tekstem
    grad = Image.new("L", size, 0)
    gd = ImageDraw.Draw(grad)
    if position in ("left", "right"):
        span = int(W * 0.65)
        for i in range(span):
            a = int(200 * (1 - i / span) ** 1.4)
            x = i if position == "left" else W - 1 - i
            gd.line([(x, 0), (x, H)], fill=a)
    elif position == "bottom":
        span = int(H * 0.6)
        for i in range(span):
            gd.line([(0, H - 1 - i), (W, H - 1 - i)], fill=int(210 * (1 - i / span) ** 1.4))
    else:  # center: przyciemniony pas przez środek (bezpieczna strefa Reels / siatki profilu)
        c, half = H // 2, int(H * 0.3)
        for i in range(-half, half):
            gd.line([(0, c + i), (W, c + i)], fill=int(170 * (1 - abs(i) / half) ** 0.8))
    base = Image.composite(Image.new("RGB", size, "black"), base, grad)

    if st.get("uppercase", True):
        text = text.upper()
        highlight = highlight.upper() if highlight else None

    pad = int(W * 0.05)
    box_w = int(W * (0.58 if position in ("left", "right") else 0.9))
    box_h = int(H * (0.62 if position in ("left", "right") else 0.42 if position == "bottom" else 0.3))
    font_path = str(ROOT / st["font"])
    font, lines, line_h = _fit_text(text, font_path, box_w, box_h, start=int(H * 0.2))
    total_h = line_h * len(lines)
    x0 = pad if position != "right" else W - pad - box_w
    y0 = (H - total_h) // 2 if position != "bottom" else H - pad - total_h
    if position == "center":
        x0 = (W - box_w) // 2

    d = ImageDraw.Draw(base)
    stroke = max(4, font.size // 14)
    hl_words = set(highlight.split()) if highlight else set()
    for k, line in enumerate(lines):
        y = y0 + k * line_h
        lw = font.getlength(line)
        x = x0 if position != "right" else x0 + box_w - lw
        cx = x
        for word in line.split(" "):
            color = st["accent_color"] if word in hl_words else st["text_color"]
            d.text((cx, y), word, font=font, fill=color, stroke_width=stroke, stroke_fill=st["stroke_color"])
            cx += font.getlength(word + " ")
    # pasek akcentu
    bar_y = y0 + total_h + int(line_h * 0.12)
    bar_x = x0 if position != "right" else x0 + box_w - int(box_w * 0.35)
    d.rectangle([bar_x, bar_y, bar_x + int(box_w * 0.35), bar_y + max(8, H // 70)], fill=st["accent_color"])

    if st.get("logo"):
        logo = Image.open(ROOT / st["logo"]).convert("RGBA")
        lh = H // 9
        logo = logo.resize((int(logo.width * lh / logo.height), lh), Image.LANCZOS)
        lx = W - pad - logo.width if position != "right" else pad
        base.paste(logo, (lx, pad // 2), logo)

    dest.parent.mkdir(parents=True, exist_ok=True)
    q = 92
    while True:
        base.save(dest, "JPEG", quality=q, optimize=True)
        if dest.stat().st_size < 1_900_000 or q <= 60:
            break
        q -= 8
    return dest
