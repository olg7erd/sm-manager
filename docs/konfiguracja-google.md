# Konfiguracja Google (YouTube + Dysk) — krok po kroku

Jedno połączenie z kontem Google obsługuje i YouTube, i Dysk. Zajmie to ok. 15 minut.
**Nie wklejaj żadnych kluczy do czatu** — trafiają tylko do ustawień środowiska (krok 6).

## 1. Projekt
1. Wejdź na <https://console.cloud.google.com> i zaloguj się kontem, do którego należy kanał YouTube
   i folder „ustna.ai / wytlumacz.to - publication”.
2. Na górze: wybór projektu → **Nowy projekt** → nazwa `sm-manager` → Utwórz.

## 2. Włącz API
Otwórz bezpośrednie linki (na górze strony musi być wybrany projekt `sm-manager`) i kliknij
**Enable / Włącz**:
- **Google Drive API** — <https://console.cloud.google.com/apis/library/drive.googleapis.com>
- **YouTube Data API v3** — <https://console.cloud.google.com/apis/library/youtube.googleapis.com>

Nie używaj górnej wyszukiwarki konsoli — pokazuje produkty Google Cloud (np. *Cloud Storage*),
a nie API. Jeśli szukasz ręcznie: menu ☰ → **APIs & Services → Library** i dopiero tam wpisz
„Google Drive API”. *Cloud Storage* to inna usługa — nie jest potrzebna.

## 3. Ekran zgody
**Google Auth Platform** (lub *APIs & Services → OAuth consent screen*):
1. **Branding**: nazwa aplikacji `sm-manager`, Twój e-mail jako kontakt.
2. **Audience**: typ **External**, a potem **Publish app** (status *In production*).
   To ważne: w trybie *Testing* dostęp wygasa co 7 dni.

## 4. Klient OAuth
**Clients → Create client**:
- Application type: **Web application**
- Authorized redirect URIs: `https://developers.google.com/oauthplayground`
- Utwórz i zostaw okno z **Client ID** i **Client secret** otwarte.

## 5. Token (OAuth Playground)
1. Otwórz <https://developers.google.com/oauthplayground>.
2. Ikona zębatki (prawy górny róg) → zaznacz **Use your own OAuth credentials** → wklej Client ID
   i Client secret.
3. W polu „Input your own scopes” (lewa kolumna, na dole) wklej:
   ```
   https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube https://www.googleapis.com/auth/drive
   ```
   → **Authorize APIs**.
4. Zaloguj się, wybierz właściwy kanał YouTube (jeśli masz kilka). Pojawi się ostrzeżenie
   „Google hasn't verified this app” — to Twoja własna aplikacja: **Advanced → Go to sm-manager**.
5. **Exchange authorization code for tokens** → skopiuj **Refresh token**.

## 6. Zapisz w środowisku Claude
W tej sesji: menu środowiska na pasku tytułu → środowisko **sm-manager** → **Edit** →
zmienne środowiskowe:

| Zmienna | Wartość |
|---|---|
| `SMM_GOOGLE_CLIENT_ID` | Client ID z kroku 4 |
| `SMM_GOOGLE_CLIENT_SECRET` | Client secret z kroku 4 |
| `SMM_GOOGLE_REFRESH_TOKEN` | Refresh token z kroku 5 |

Środowisko jest prywatne (tylko Twoje sesje). Zmienne zadziałają w nowej sesji.

## 7. Później: audyt YouTube (planowanie publikacji)
Bez audytu YouTube wszystkie filmy wysłane przez API zostają **prywatne**, więc publikacja
w zadanym terminie nie zadziała. Formularz: „YouTube API Services – Audit and Quota Extension
Form” (link w Google Cloud przy YouTube Data API v3 → Quotas). Do czasu audytu mogę wrzucać
film jako prywatny z gotowym opisem i miniaturą, a Ty klikasz „Opublikuj” w YouTube Studio.
