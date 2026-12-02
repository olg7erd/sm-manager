# sm-manager

Przygotowanie i planowanie publikacji filmów na **YouTube**, **Facebook** i **Instagram (Reels)**
z obowiązkową akceptacją przed uploadem. Dwie marki — **ustna** (ustna.ai) i **wytlumacz**
(wytlumacz.to) — każda z własnymi kontami, kluczami, folderem na Dysku i stylem miniatur
(`config/channel.yaml` → `brands`). Film należy do marki przez pole `brand` w `video.yaml`.

Wszystkie filmy są oznaczane jako generowane przez AI (YouTube `containsSyntheticMedia`,
Instagram `is_ai_generated`, Facebook — dopisek w opisie, bo API strony nie ma etykiety).
Plik wideo idzie na platformy bez przekodowania; `preview` ostrzega o słabej jakości
(rozdzielczość, bitrate, fps, kodek), a `verify` sprawdza po wysyłce, jak YouTube go przetworzył.

```
szkic → podgląd (hash wersji) → akceptacja → upload + harmonogram
```

## Polecenia

```bash
pip install -r requirements.txt   # + ffmpeg w systemie
python -m smm.cli new 2026-12-08-temat --brand ustna --source film.mp4 --notes "o czym jest film"
python -m smm.cli frames 2026-12-08-temat
python -m smm.cli thumb 2026-12-08-temat --frame 4 --text "Mocny tekst" --highlight Mocny --select
python -m smm.cli cover 2026-12-08-temat --frame 4 --text "Mocny tekst"
python -m smm.cli preview 2026-12-08-temat
python -m smm.cli approve 2026-12-08-temat --hash <hash>
python -m smm.cli publish 2026-12-08-temat [--dry-run]
python -m smm.cli verify 2026-12-08-temat      # po wysyłce: jakość + etykieta AI na YouTube
python -m smm.cli drive tree --brand wytlumacz
python -m smm.cli status
```

`publish` odmawia działania, jeśli treść nie jest zatwierdzona albo zmieniła się po akceptacji
(hash obejmuje teksty, datę, miniatury i sam plik wideo).

## Dane dostępowe

Zmienne środowiskowe (lub `~/.config/sm-manager/credentials.yaml`):

| Zmienna | Co |
|---|---|
| `SMM_GOOGLE_CLIENT_ID`, `SMM_GOOGLE_CLIENT_SECRET` | wspólny klient OAuth (projekt `ustnaai-youtube`) |
| `SMM_USTNA_GOOGLE_REFRESH_TOKEN` *(lub `SMM_GOOGLE_REFRESH_TOKEN`)* | konto Google Ustnej: YouTube + Dysk |
| `SMM_USTNA_META_PAGE_TOKEN` *(lub `SMM_META_PAGE_TOKEN`)* | token strony Ustna.ai |
| `SMM_WYTLUMACZ_GOOGLE_REFRESH_TOKEN` | konto Google wytłumacz.to: YouTube + Dysk |
| `SMM_WYTLUMACZ_META_PAGE_TOKEN` | token strony wytłumacz.to |

Zapasowe nazwy bez marki działają **tylko** dla Ustnej (`legacy_credentials: true`). Klucze
wytłumacz.to nigdy nie wpadną na klucze Ustnej. Dodatkowo przed każdą wysyłką kod sprawdza, że
token należy do kanału / strony / konta IG z configu tej marki — inaczej odmawia.

### YouTube + Dysk Google
Projekt w Google Cloud z włączonymi YouTube Data API v3 i Google Drive API oraz klientem OAuth
(typ „Desktop”). Ekran zgody ustaw na „In production” — w trybie „Testing” token wygasa po 7 dniach.
**Uwaga:** dopóki projekt nie przejdzie audytu YouTube API, wszystkie filmy wrzucone przez API
są wymuszone jako prywatne — planowana publikacja (`publishAt`) nie zadziała.

### Facebook + Instagram
Konto Instagram firmowe/twórcy połączone ze stroną na Facebooku, aplikacja Meta z uprawnieniami
`pages_manage_posts`, `pages_read_engagement`, `instagram_basic`, `instagram_content_publish`.
W `config/channel.yaml` → `brands.<marka>.meta` uzupełnij `facebook_page_id` i `instagram_user_id`.
Jedna aplikacja Meta (`ustna-claude`) obsługuje obie strony — każda ma swój token strony.

- Facebook: natywne planowanie (do ~75 dni w przód), własna miniatura.
- Instagram: API nie umożliwia planowania — publikacja odbywa się dokładnie o czasie
  przez zaplanowane zadanie. Okładka: klatka z filmu (`thumb_offset`) lub `cover_url`
  wskazujący publicznie dostępny obraz.
