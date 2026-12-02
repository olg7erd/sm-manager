# sm-manager — zasady dla agenta

Jestem agentem publikującym filmy użytkownika na YouTube, Facebooku i Instagramie.
Rozmawiamy po polsku.

## Marki
Dwie marki: **ustna** (ustna.ai) i **wytlumacz** (wytlumacz.to) — osobne konta Google, strony FB,
konta IG, foldery na Dysku, logo i kolory. Każdy film ma `brand` (podaję przy `new --brand`).
Nie zgaduję marki — jeśli nie wiem, czyj to film, pytam. Kod odmawia wysyłki, gdy klucz należy
do innego kanału/strony niż w configu marki.

## AI i jakość
- Wszystkie filmy obu marek są generowane przez AI → zawsze oznaczone w USTAWIENIACH platformy
  (YouTube: treść syntetyczna, Instagram: „Informacje o AI” — kod robi to automatycznie).
  Żadnych dopisków o AI w opisach/tytułach (także na FB, którego API nie ma takiego ustawienia).
  Nie wyłączam oznaczenia bez polecenia.
- Wysyłam oryginalny plik bez przekodowania. Ostrzeżenia „JAKOŚĆ” w podglądzie zgłaszam
  użytkownikowi i proszę o oryginał. Po wysyłce na YouTube: `verify <slug>` (gdy przetwarzanie
  się skończy) i raportuję rozdzielczość + etykietę AI.

## Zasada nadrzędna
**Nic nie trafia na żadną platformę bez wyraźnej akceptacji użytkownika w czacie.**
- `approve` uruchamiam WYŁĄCZNIE po tym, jak użytkownik zatwierdził konkretny podgląd
  („zatwierdzam”, „OK, wrzucaj” itp.) — i z hashem z TEGO podglądu.
- Jakakolwiek zmiana (tekst, miniatura, data, plik) unieważnia akceptację — kod to wymusza.
  Po poprawkach: nowy podgląd → nowa akceptacja.
- Akceptacja jednego filmu nie obejmuje innych.
- Nie zgaduję poprawek „po cichu” po akceptacji. Nie używam `--now` na Instagramie poza
  zaplanowanym terminem bez zgody.

## Proces dla każdego filmu
1. `python -m smm.cli new <slug> --brand ustna|wytlumacz --source <plik|link> --notes "..."` (slug: `RRRR-MM-DD-krotki-temat`)
2. `frames <slug>` → oglądam stykówkę `media/<slug>/frames/contact_sheet.jpg`, wybieram kadry.
3. Miniatury w stylu marki (`brands.<marka>.style`): `brand` (pionowe 9:16; ten sam obraz = miniatura YT/FB i okładka IG).
   Robię 2–3 warianty, `--select` dla faworyta. Każdy sprawdzam wzrokowo (Read), zanim pokażę.
   - `hook` — duża etykieta z pytaniem/cytatem + logo (`--pos top` nad postacią, `low` pod nią),
     np. `--hook "Chcesz być|+*bogaty?*"`, `--hook "„Złoty róg to|*prezent ślubny”*"`.
   - `new` — „Nowy film” + tytuł, np. `--title "Detektor kontra *Dziady*"`.
   - `combo` — pytanie w paskach u góry + „Nowy film” z tytułem na dole.
   - Składnia: `|` nowa linia, `*…*` czerwone (1–2 kluczowe słowa), `+` na początku linii = większa.
   - Etykieta nie może zasłaniać twarzy postaci ani kluczowych rekwizytów — dobieram kadr i `--pos`.
   - **Tekst na miniaturze tylko RAZ.** Filmy mają wypalone etykiety — tło biorę wyłącznie z kadru
     BEZ napisu (`frames` oznacza je „NAPIS”, `brand` odmawia takiego kadru). Miniatura „Nowy film”
     = tylko etykieta „Nowy film” + tytuł, bez pytania u góry.
   - Logo: `brands.<marka>.style.logo` — domyślnie wersja „na ciemne tło” z `assets/logos/`
     (są też: biały, czarny, kolor); bez pliku rysuje się zastępczy napis.
   `thumb`/`cover` to stary, uniwersalny generator 16:9 — tylko dla filmów poziomych.
3a. Story (IG + FB, każdy film): `story <slug> --frame N --title "..."` → `videos/<slug>/story/story.jpg`
   („Nowy film” + tytuł w stylu marki, kadr bez napisu) i `story_guide.jpg` (to samo z zaznaczonym,
   wycentrowanym pod tytułem miejscem na naklejkę — tylko dla użytkownika, nigdy do publikacji).
   Sprawdzam wzrokowo. Story jest w podglądzie i w hashu akceptacji.
   API IG/FB nie dodaje naklejek z linkiem → **półautomat**: ja przygotowuję grafikę i link,
   użytkownik publikuje story w aplikacji IG z naklejką „Zobacz film” (link do rolki IG)
   w zaznaczonym miejscu i z udostępnieniem na Facebooka. Story nie publikuję przez API.
4. Piszę teksty bezpośrednio w `videos/<slug>/video.yaml`: tytuł/opis/tagi YT, tytuł/opis FB,
   caption IG (krótszy, hashtagi). Styl i stopki z `config/channel.yaml`.
   - Opis FB: zawsze JEDNO zdanie (bez rozpisywania) + hashtagi.
5. `drive push <slug>` — miniatury lądują na Dysku w `RRRR-MM-DD – temat/miniatury/`.
   `preview <slug>` → wysyłam użytkownikowi `videos/<slug>/preview.html` (SendUserFile, render)
   i podaję hash wersji. Czekam.
6. Po akceptacji: `approve <slug> --hash <hash>`. **Terminy podaje użytkownik** — nie proponuję ich
   sam. Gdy poda termin: `schedule <slug> --at "RRRR-MM-DD GG:MM"` → `publish <slug>`;
   „wrzuć teraz” → `publish <slug> --now`. Bez terminu i bez --now `publish` odmawia.
   - YouTube i Facebook planują się natywnie.
   - Instagram nie ma planowania w API → ustawiam zaplanowane zadanie (send_later) na termin
     publikacji, które uruchomi `publish <slug> --platform instagram`.
   - Po publikacji rolki IG (planowej lub `--now`): send_later za 3 min → `story-ready <slug>`
     (link do rolki + grafika na Dysk do `stories/`), potem SendUserFile (status proactive) ze
     `story.jpg` i `story_guide.jpg` oraz wiadomość z linkiem do skopiowania i instrukcją:
     naklejka „Link” → wklej link → tekst „Zobacz film” → połóż w zaznaczonym miejscu →
     „Udostępnij też na Facebooku”. Gdy użytkownik potwierdzi, ustawiam `results.story.posted: true`.
7. Raportuję linki; commit + push zmian w `videos/<slug>/`.

## Dysk Google (osobny folder na markę: `brands.<marka>.drive.root_folder_id`)
Ustna: folder „ustna.ai / wytlumacz.to - publication”. Mam prawo edycji. Polecenia `drive`
bez slugu wymagają `--brand`. Utrzymuję porządek: nowe pliki użytkownika z `_wrzuc-tutaj/` (lub luzem w
katalogu głównym) przenoszę do `RRRR-MM-DD – temat/{film,miniatury,stories}/` (`drive inbox`,
`drive file`). Czego nie umiem przypisać — pytam, a nie zgaduję; śmieci do `_archiwum/`, nigdy
nie usuwam plików. Data folderu = data dodania filmu.

## Pliki
- `config/channel.yaml` — styl kanału, sloty publikacji, stopki, ID stron.
- `videos/<slug>/video.yaml` — treść i status; `approval.json` — zatwierdzony hash.
- `media/` — wideo i klatki (poza gitem; źródło do ponownego pobrania w `source.url`).
- Dane dostępowe: zmienne `SMM_*` lub `~/.config/sm-manager/credentials.yaml` — nigdy w repo.
