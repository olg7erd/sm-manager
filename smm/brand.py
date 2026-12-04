"""Miniatury marek (ustna.ai, wytlumacz.to): etykiety z poszarpanego papieru na kadrze 9:16.

Składnia tekstu:
  |        nowa linia
  *słowa*  wyróżnienie na czerwono
  +linia   (na początku linii) linia powiększona, np. "Chcesz być|+*bogaty?*"

Szablony (współrzędne zmierzone z przykładów 1080×1920):
  hook   — duża etykieta z pytaniem/cytatem + logo na dole       (pos: top | low)
  new    — mała etykieta „Nowy film” + etykieta z tytułem
  combo  — pytanie w paskach u góry + „Nowy film” z tytułem na dole
"""
from __future__ import annotations

import random
import re
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from .store import ROOT

W, H = 1080, 1920
PAPER = (236, 224, 198)
INK = (42, 36, 31)
RED = (165, 47, 41)
FONT = ROOT / "assets/fonts/PlayfairDisplay-Bold.ttf"
SS = 2  # supersampling etykiet
TRACKING = 0.035  # rozstrzelenie liter (ułamek rozmiaru fontu), jak w oryginalnych miniaturach
LOGO_TEXT = "ustna.ai"
SHAPE = "paper"          # paper (ustna: poszarpany papier) | box (wytlumacz: zaokrąglona ramka)
BORDER = (139, 112, 69)  # box: złota obwódka
TAG_FILL, TAG_INK = (255, 189, 61), (12, 16, 32)  # box: pigułka „Nowy film”


def _rgb(hex_: str) -> tuple[int, int, int]:
    h = hex_.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def apply_style(style) -> None:
    """Ustawia kolory/font/logo marki z config (brands.<marka>.style). Odmawia, gdy styl nieuzupełniony."""
    global PAPER, INK, RED, FONT, LOGO_TEXT, SHAPE, BORDER, TAG_FILL, TAG_INK, TRACKING
    if not isinstance(style, dict):
        raise SystemExit("Ta marka nie ma jeszcze stylu miniatur (brands.<marka>.style w config/channel.yaml) — "
                         "potrzebne logo i kolory.")
    PAPER, INK, RED = _rgb(style["paper"]), _rgb(style["ink"]), _rgb(style["accent"])
    FONT = ROOT / style.get("font", "assets/fonts/PlayfairDisplay-Bold.ttf")
    LOGO_TEXT = style.get("logo_text", LOGO_TEXT)
    SHAPE = style.get("shape", "paper")
    TRACKING = float(style.get("tracking", TRACKING))
    if SHAPE == "box":
        BORDER = _rgb(style.get("border", "#8B7045"))
        TAG_FILL = _rgb(style.get("tag_fill", style["accent"]))
        TAG_INK = _rgb(style.get("tag_ink", style["paper"]))


def _seg_len(f: ImageFont.FreeTypeFont, s: str) -> float:
    return f.getlength(s) + TRACKING * f.size * len(s)


# --- tekst --------------------------------------------------------------------
def parse(text: str) -> list[dict]:
    """'Chcesz być|+*bogaty?*' -> [{'scale':1,'segs':[('Chcesz być',False)]}, {'scale':1.35,'segs':[('bogaty?',True)]}]"""
    lines = []
    for raw in text.split("|"):
        raw = raw.strip()
        scale = 1.0
        while raw.startswith("+"):
            scale *= 1.35
            raw = raw[1:].lstrip()
        segs = [(s, i % 2 == 1) for i, s in enumerate(re.split(r"\*", raw)) if s]
        lines.append({"scale": scale, "segs": segs})
    return lines


def _font(size: float) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT), max(10, round(size)))


def _line_metrics(line: dict, base: float):
    f = _font(base * line["scale"])
    width = sum(_seg_len(f, s) for s, _ in line["segs"])
    asc = -f.getbbox("ŻĄÓŚ", anchor="ls")[1]
    desc = f.getbbox("gyją", anchor="ls")[3]
    return f, width, asc, desc


def _text_block(lines: list[dict], base: float, max_w: float, gap: float = 0.08):
    """Dopasowuje rozmiar tak, by najszersza linia mieściła się w max_w."""
    while True:
        ms = [_line_metrics(l, base) for l in lines]
        if max(m[1] for m in ms) <= max_w or base < 20:
            break
        base *= 0.95
    heights = [m[2] + m[3] for m in ms]
    total = sum(heights) + gap * base * (len(lines) - 1)
    return base, ms, max(m[1] for m in ms), total


# --- papier -------------------------------------------------------------------
def _torn_polygon(w: int, h: int, rnd: random.Random, amp: float, tear: float) -> list[tuple[float, float]]:
    pts = []
    x = 0.0
    while x < w:  # górna krawędź
        pts.append((x, amp + rnd.uniform(-amp, amp) + (rnd.uniform(0, tear) if rnd.random() < 0.08 else 0)))
        x += rnd.uniform(4, 12) * SS
    y = 0.0
    while y < h:  # prawa
        pts.append((w - rnd.uniform(0, amp * 0.7), y))
        y += rnd.uniform(8, 20) * SS
    x = float(w)
    while x > 0:  # dolna
        pts.append((x, h - amp + rnd.uniform(-amp, amp) - (rnd.uniform(0, tear) if rnd.random() < 0.08 else 0)))
        x -= rnd.uniform(4, 12) * SS
    y = float(h)
    while y > 0:  # lewa
        pts.append((rnd.uniform(0, amp * 0.7), y))
        y -= rnd.uniform(8, 20) * SS
    return pts


def _draw_text(img: Image.Image, lines: list[dict], ms, x0: float, y0: float, box_w: float, base: float,
               ink, accent) -> None:
    d = ImageDraw.Draw(img)
    y = y0
    gap = 0.08 * base
    for line, (f, width, asc, desc) in zip(lines, ms):
        fs = _font(f.size * SS)
        x = x0 + (box_w - width * SS) / 2
        y_base = y + asc * SS
        for s_, red in line["segs"]:
            for ch_ in s_:
                d.text((x, y_base), ch_, font=fs, fill=accent if red else ink, anchor="ls")
                x += fs.getlength(ch_) + TRACKING * fs.size
        y += (asc + desc + gap) * SS


def box_label(lines: list[dict], base: float, *, min_w: int = 0, max_w: int = 1040, pad_x: int = 60,
              pad_y: int = 30, tag: bool = False, **_) -> Image.Image:
    """Styl wytlumacz.to: ciemna zaokrąglona ramka ze złotą obwódką i poświatą; tag = żółta pigułka."""
    base, ms, text_w, text_h = _text_block(lines, base, max_w - 2 * pad_x)
    lw = int(max(text_w + 2 * pad_x, min_w))
    lh = int(text_h + 2 * pad_y)
    m = 40
    cw, ch = (lw + 2 * m) * SS, (lh + 2 * m) * SS
    r = (lh // 2 if tag else 30) * SS
    rect = (m * SS, m * SS, (m + lw) * SS - 1, (m + lh) * SS - 1)
    out = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    if not tag:  # poświata
        glow_m = Image.new("L", (cw, ch), 0)
        ImageDraw.Draw(glow_m).rounded_rectangle(rect, r, outline=255, width=6 * SS)
        glow_m = glow_m.filter(ImageFilter.GaussianBlur(14 * SS)).point(lambda v: v * 150 // 255)
        out.paste(BORDER + (255,), (0, 0), glow_m)
    body = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    ImageDraw.Draw(body).rounded_rectangle(rect, r, fill=(TAG_FILL if tag else PAPER) + (255,),
                                           outline=None if tag else BORDER + (255,), width=3 * SS)
    out = Image.alpha_composite(out, body)
    ink = TAG_INK if tag else INK
    _draw_text(out, lines, ms, m * SS, m * SS + pad_y * SS, lw * SS, base, ink, TAG_INK if tag else RED)
    return out.resize((cw // SS, ch // SS), Image.LANCZOS)


def label(lines: list[dict], base: float, *, min_w: int = 0, max_w: int = 900, pad_x: int = 60, pad_y: int = 26,
          seed: int = 1, tilt: float = 0.0, tag: bool = False) -> Image.Image:
    """Zwraca etykietę RGBA (z cieniem) z wyśrodkowanym tekstem."""
    if SHAPE == "box":
        return box_label(lines, base, min_w=min_w, max_w=max(max_w, 1000) if not tag else max_w,
                         pad_x=pad_x, pad_y=pad_y, tag=tag)
    rnd = random.Random(seed)
    base, ms, text_w, text_h = _text_block(lines, base, max_w - 2 * pad_x)
    lw = int(max(text_w + 2 * pad_x, min_w))
    lh = int(text_h + 2 * pad_y)
    m = 24  # margines na cień i obrót
    cw, ch = (lw + 2 * m) * SS, (lh + 2 * m) * SS

    poly = [(x + m * SS, y + m * SS) for x, y in _torn_polygon(lw * SS, lh * SS, rnd, amp=2.2 * SS, tear=5 * SS)]
    mask = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(mask).polygon(poly, fill=255)

    # faktura papieru: szum + lekko ciemniejsze brzegi
    noise = Image.effect_noise((cw, ch), 18).filter(ImageFilter.GaussianBlur(SS))
    paper = Image.new("RGB", (cw, ch), PAPER)
    paper = ImageChops.subtract(paper, noise.point(lambda v: max(0, v - 128) // 6).convert("RGB"))
    edge = mask.filter(ImageFilter.GaussianBlur(3 * SS))
    edge = ImageChops.subtract(mask, edge).point(lambda v: min(255, v * 2))
    paper = Image.composite(Image.new("RGB", (cw, ch), (200, 186, 158)), paper, edge.point(lambda v: v // 3))

    # tekst
    d = ImageDraw.Draw(paper)
    y = m * SS + pad_y * SS
    gap = 0.08 * base
    for line, (f, width, asc, desc) in zip(lines, ms):
        fs = _font(f.size * SS)
        x = m * SS + (lw * SS - width * SS) / 2
        y_base = y + asc * SS
        for s, red in line["segs"]:
            for ch_ in s:
                d.text((x, y_base), ch_, font=fs, fill=RED if red else INK, anchor="ls")
                x += fs.getlength(ch_) + TRACKING * fs.size
        y += (asc + desc + gap) * SS

    lab = paper.convert("RGBA")
    lab.putalpha(mask)

    shadow = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sh_mask = mask.filter(ImageFilter.GaussianBlur(5 * SS)).point(lambda v: v * 120 // 255)
    shadow.paste((10, 8, 6, 255), (3 * SS, 6 * SS), sh_mask)
    out = Image.alpha_composite(shadow, lab)
    if tilt:
        out = out.rotate(tilt, resample=Image.BICUBIC, expand=False)
    return out.resize((cw // SS, ch // SS), Image.LANCZOS)


def _paste_center(canvas: Image.Image, lab: Image.Image, cy: float | None = None, top: float | None = None,
                  bottom: float | None = None) -> tuple[int, int]:
    """Wkleja etykietę wyśrodkowaną w poziomie; zwraca (górę, dół) samego papieru."""
    m = 24
    x = (W - lab.width) // 2
    paper_h = lab.height - 2 * m
    if top is not None:
        y = int(top) - m
    elif bottom is not None:
        y = int(bottom) - paper_h - m
    else:
        y = int(cy - lab.height / 2)
    canvas.alpha_composite(lab, (x, y))
    return y + m, y + m + paper_h


# --- logo ---------------------------------------------------------------------
def draw_logo(canvas: Image.Image, cy: int, logo_path: Path | None) -> None:
    if logo_path and logo_path.exists():
        lg = Image.open(logo_path).convert("RGBA")
        lg = lg.crop(lg.getchannel("A").getbbox() or (0, 0, lg.width, lg.height))  # bez pustego marginesu
        lh = 78
        lg = lg.resize((round(lg.width * lh / lg.height), lh), Image.LANCZOS)
        canvas.alpha_composite(lg, ((W - lg.width) // 2, cy - lh // 2))
        return
    # zastępczo: napis (do czasu otrzymania pliku z logo)
    f = _font(72)
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((W / 2, cy), LOGO_TEXT, font=f, fill=(250, 246, 238, 255), anchor="mm")
    sh = layer.split()[3].filter(ImageFilter.GaussianBlur(4)).point(lambda v: v * 140 // 255)
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    shadow.paste((0, 0, 0, 255), (2, 3), sh)
    canvas.alpha_composite(shadow)
    canvas.alpha_composite(layer)


# --- tło ------------------------------------------------------------------------
def background(frame: Path, focus_x: float = 0.5) -> Image.Image:
    img = Image.open(frame).convert("RGB")
    s = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    left = int((img.width - W) * focus_x)
    top = (img.height - H) // 2
    return img.crop((left, top, left + W, top + H)).convert("RGBA")


# --- szablony -----------------------------------------------------------------
def render(template: str, frame: Path, dest: Path, *, hook: str | None = None, title: str | None = None,
           pos: str = "top", tag: str = "Nowy film", seed: int = 7, logo: Path | None = None,
           focus_x: float = 0.5, show_logo: bool | None = None) -> Path:
    c = background(frame, focus_x)

    def new_block(bottom: int):
        box = SHAPE == "box"
        t_lab = label(parse(title), 84 if box else 74, min_w=880 if box else 760, max_w=1000 if box else 880,
                      pad_y=30, seed=seed)
        top, _ = _paste_center(c, t_lab, bottom=bottom)
        tag_lab = label(parse(f"*{tag}*"), 46, pad_x=38, pad_y=16, seed=seed + 1, tag=True)
        _paste_center(c, tag_lab, bottom=top + 6)  # lekko zachodzi na etykietę tytułu

    if template == "hook":
        if not hook:
            raise SystemExit("Szablon hook wymaga --hook")
        box = SHAPE == "box"
        lab = label(parse(hook), 124 if box else 104, min_w=820 if box else 0, max_w=1040 if box else 900,
                    pad_x=64, pad_y=40 if box else 34, seed=seed)
        if pos == "top":
            _paste_center(c, lab, top=415)
            logo_y = 1580
        else:
            _paste_center(c, lab, bottom=1500)
            logo_y = 1630
        if show_logo is not False:
            draw_logo(c, logo_y, logo)
    elif template == "new":
        if not title:
            raise SystemExit("Szablon new wymaga --title")
        new_block(1430)
        if show_logo:
            draw_logo(c, 1630, logo)
    elif template == "combo":
        if not (hook and title):
            raise SystemExit("Szablon combo wymaga --hook i --title")
        y = 245
        for k, line in enumerate(parse(hook)):
            strip = label([line], 62, pad_x=34, pad_y=14, max_w=1000, seed=seed + 10 + k)
            _, y = _paste_center(c, strip, top=y)
            y += 8
        new_block(1415)
    else:
        raise SystemExit(f"Nieznany szablon: {template}")

    dest.parent.mkdir(parents=True, exist_ok=True)
    rgb = c.convert("RGB")
    q = 92
    while True:
        rgb.save(dest, "JPEG", quality=q, optimize=True)
        if dest.stat().st_size < 1_900_000 or q <= 60:
            break
        q -= 8
    return dest


# --- story (IG + FB, półautomat) ------------------------------------------------
# Strefy bezpieczne story 1080×1920: u góry ~250 px (pasek postępu, nazwa konta), u dołu ~300 px (pole odpowiedzi).
STORY_TITLE_TOP = 620          # góra etykiety z tytułem
STICKER_GAP = 90               # odstęp tytuł → miejsce na naklejkę
STICKER_W, STICKER_H = 560, 140  # miejsce na naklejkę z linkiem „Zobacz film” (wyśrodkowane)


def render_story(frame: Path, dest: Path, guide: Path, *, title: str, tag: str = "Nowy film", seed: int = 7,
                 logo: Path | None = None, focus_x: float = 0.5, title_top: int | None = None) -> dict:
    """Grafika story: „Nowy film” + tytuł, pod tytułem wycentrowane, puste miejsce na naklejkę z linkiem.

    API Instagrama/Facebooka nie dodaje naklejek, więc naklejkę „Zobacz film” użytkownik kładzie
    w aplikacji. `guide` = ta sama grafika z zaznaczonym miejscem (tylko dla użytkownika, nie publikować).
    Zwraca prostokąt miejsca na naklejkę (x0, y0, x1, y1).
    """
    c = background(frame, focus_x)
    # lekkie przyciemnienie, żeby biała naklejka i etykiety były czytelne na każdym kadrze
    c.alpha_composite(Image.new("RGBA", c.size, (0, 0, 0, 70)))
    box = SHAPE == "box"
    t_lab = label(parse(title), 84 if box else 74, min_w=880 if box else 760, max_w=1000 if box else 880,
                  pad_y=30, seed=seed)
    top, bottom = _paste_center(c, t_lab, top=title_top or STORY_TITLE_TOP)
    tag_lab = label(parse(f"*{tag}*"), 46, pad_x=38, pad_y=16, seed=seed + 1, tag=True)
    _paste_center(c, tag_lab, bottom=top + 6)
    y0 = bottom + STICKER_GAP
    zone = ((W - STICKER_W) // 2, y0, (W + STICKER_W) // 2, y0 + STICKER_H)
    if zone[3] < 1500:  # logo tylko, gdy nie koliduje z miejscem na naklejkę
        draw_logo(c, 1560, logo)

    def save(img: Image.Image, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        img.convert("RGB").save(path, "JPEG", quality=92, optimize=True)

    save(c, dest)
    g = c.copy()
    d = ImageDraw.Draw(g)
    x0, y0, x1, y1 = zone
    yellow = (255, 214, 0, 255)
    dash = 18
    for x in range(x0, x1, dash * 2):  # przerywana ramka
        d.line([(x, y0), (min(x + dash, x1), y0)], fill=yellow, width=5)
        d.line([(x, y1), (min(x + dash, x1), y1)], fill=yellow, width=5)
    for y in range(y0, y1, dash * 2):
        d.line([(x0, y), (x0, min(y + dash, y1))], fill=yellow, width=5)
        d.line([(x1, y), (x1, min(y + dash, y1))], fill=yellow, width=5)
    f = ImageFont.truetype(str(ROOT / "assets/fonts/Inter-SemiBold.otf"), 38)
    d.text((W / 2, (y0 + y1) / 2 - 22), "tu naklejka z linkiem", font=f, fill=yellow, anchor="mm")
    d.text((W / 2, (y0 + y1) / 2 + 26), "„Zobacz film”", font=f, fill=yellow, anchor="mm")
    f2 = ImageFont.truetype(str(ROOT / "assets/fonts/Inter-SemiBold.otf"), 34)
    d.rectangle((0, 0, W, 110), fill=(198, 40, 40, 255))
    d.text((W / 2, 55), "PODGLĄD — nie publikuj tej wersji", font=f2, fill=(255, 255, 255, 255), anchor="mm")
    save(g, guide)
    return {"x0": zone[0], "y0": zone[1], "x1": zone[2], "y1": zone[3]}
