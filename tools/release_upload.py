"""Wysyłka wyrenderowanego filmu do roboczego release'u (draft) na GitHubie.

Dla sesji montażysty. Pliki > 25–30 MB nie przejdą przez zwykły commit ani przez API plików,
więc film idzie jako załącznik release'u (do 2 GB na plik) przez uploads.github.com.

  python tools/release_upload.py --tag 2026-12-02-makbet --marka ustna film-v2.mp4 film-v2.srt
  python tools/release_upload.py --tag 2026-12-02-makbet --list

Zasady:
- tag = slug filmu RRRR-MM-DD-krotki-temat (ten sam, którego używa sm-manager);
- release jest zawsze DRAFTEM (niewidoczny publicznie, nie tworzy taga w repo);
- w opisie release'u pierwsza linia: `marka: ustna|wytlumacz`;
- pliki: film-vN.mp4 (+ film-vN.srt z napisami, opcjonalnie tagi.json); nowa wersja po poprawkach
  = nowy numer (film-v3.mp4), stare zostają do porównania. Istniejącego pliku nie nadpisuje bez --nadpisz.
Wymaga `gh` (zalogowanego, jak w sesjach Claude Code w chmurze). Bez zewnętrznych bibliotek.
"""
import argparse
import json
import os
import re
import subprocess
import sys

REPO = "olg7erd/retention-engine"
MARKI = ("ustna", "wytlumacz")
TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime", ".srt": "application/x-subrip",
         ".json": "application/json", ".png": "image/png", ".jpg": "image/jpeg"}


def gh(*args, input_path=None):
    cmd = ["gh", "api", *args]
    if input_path:
        cmd += ["--input", input_path]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("BŁĄD gh api %s:\n%s%s" % (" ".join(args[:3]), r.stdout[-800:], r.stderr[-800:]))
    return json.loads(r.stdout) if r.stdout.strip() else None


def find_release(repo, tag):
    """Drafty nie są dostępne przez /releases/tags/{tag} → szukamy na liście (strony po 100)."""
    page = 1
    while True:
        rels = gh("repos/%s/releases?per_page=100&page=%d" % (repo, page))
        for r in rels:
            if r["tag_name"] == tag:
                return r
        if len(rels) < 100:
            return None
        page += 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pliki", nargs="*")
    ap.add_argument("--tag", required=True, help="slug filmu RRRR-MM-DD-temat")
    ap.add_argument("--marka", choices=MARKI, help="wymagana przy tworzeniu nowego release'u")
    ap.add_argument("--notatka", default="", help="dopisek do opisu (co zmieniono w tej wersji)")
    ap.add_argument("--nadpisz", action="store_true", help="zastąp plik o tej samej nazwie")
    ap.add_argument("--list", action="store_true", help="pokaż pliki w release")
    ap.add_argument("--repo", default=REPO)
    a = ap.parse_args()

    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}-[a-z0-9-]+", a.tag):
        sys.exit("Tag musi mieć postać RRRR-MM-DD-krotki-temat (małe litery, cyfry, myślniki).")
    for p in a.pliki:
        if not os.path.isfile(p):
            sys.exit("Brak pliku: %s" % p)
        n = os.path.basename(p)
        if n.endswith((".mp4", ".mov")) and not re.fullmatch(r"film-v\d+\.(mp4|mov)", n):
            sys.exit("Film nazwij film-vN.mp4 (np. film-v2.mp4), a nie %s" % n)

    rel = find_release(a.repo, a.tag)
    if rel and not rel["draft"]:
        sys.exit("Release %s jest już opublikowany (nie draft) — nic nie zmieniam." % a.tag)
    if not rel:
        if a.list:
            sys.exit("Nie ma release'u %s." % a.tag)
        if not a.marka:
            sys.exit("Nowy release: podaj --marka ustna|wytlumacz")
        body = "marka: %s\n" % a.marka + ("\n" + a.notatka + "\n" if a.notatka else "")
        rel = gh("repos/%s/releases" % a.repo, "-X", "POST", "-f", "tag_name=%s" % a.tag,
                 "-f", "name=%s" % a.tag, "-f", "body=%s" % body, "-F", "draft=true")
        print("Utworzono draft %s (marka: %s)" % (a.tag, a.marka))
    else:
        if a.marka and ("marka: %s" % a.marka) not in (rel.get("body") or ""):
            sys.exit("Release %s ma inną markę w opisie:\n%s" % (a.tag, rel.get("body")))
        if a.notatka:
            rel = gh("repos/%s/releases/%d" % (a.repo, rel["id"]), "-X", "PATCH",
                     "-f", "body=%s\n%s\n" % ((rel.get("body") or "").rstrip(), a.notatka))

    assets = {x["name"]: x for x in rel.get("assets", [])}
    for p in a.pliki:
        name = os.path.basename(p)
        size = os.path.getsize(p)
        if name in assets:
            if not a.nadpisz:
                sys.exit("%s już jest w release — nowa wersja = nowy numer (film-vN+1) albo --nadpisz." % name)
            gh("repos/%s/releases/assets/%d" % (a.repo, assets[name]["id"]), "-X", "DELETE")
        ctype = TYPES.get(os.path.splitext(name)[1].lower(), "application/octet-stream")
        print("↑ %s (%.1f MB) …" % (name, size / 1e6), flush=True)
        up = gh("https://uploads.github.com/repos/%s/releases/%d/assets?name=%s" % (a.repo, rel["id"], name),
                "-X", "POST", "-H", "Content-Type: %s" % ctype, input_path=p)
        if up.get("size") != size or up.get("state") != "uploaded":
            sys.exit("BŁĄD: %s — na GitHubie %s B (%s), lokalnie %d B" % (name, up.get("size"), up.get("state"), size))
        print("  OK, %d B" % size)

    rel = find_release(a.repo, a.tag)
    print("\nRelease %s (draft) — %s" % (a.tag, rel["html_url"]))
    print((rel.get("body") or "").strip())
    for x in sorted(rel["assets"], key=lambda x: x["name"]):
        print("  %-16s %8.1f MB  %s" % (x["name"], x["size"] / 1e6, x["updated_at"]))


if __name__ == "__main__":
    main()
