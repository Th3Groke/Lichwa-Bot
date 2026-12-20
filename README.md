# LichwaBot 💰

Bot na Discorda do zarządzania kanałem z pożyczkami między znajomymi napisany dla kolegi w ramach żartu. Automatycznie wylicza oprocentowanie na podstawie liczby dni od wypłaty (zgodnie z tabelą z `oprocentowanie.png`), utrzymuje przypiętą żywą tablicę długu, przypomina o spłatach i obsługuje kary za zwłokę.

## Funkcjonalności

- **Tabela oprocentowania (Dni od wypłaty 1–30)**: domyślnie załadowana z wartościami `15,00%` (Dzień 1) → `1,00%` (Dzień 30), w pełni konfigurowalna (`/stawka ustaw`, `/stawka krzywa`, `/stawka reset`) z automatycznym powiadomieniem pożyczkobiorcy o zmianie.
- **Przypięta żywa tablica długu**: automatycznie aktualizowany embed na kanale z łącznym saldem, aktywnymi pożyczkami i dzisiejszą stawką.
- **Wnioski i zatwierdzanie**: pożyczkobiorca może wysłać `/wniosek`, a pożyczkodawca zatwierdza lub odrzuca go jednym kliknięciem.
- **Spłaty FIFO i częściowe**: `/splata` automatycznie rozlicza najstarsze aktywne pożyczki (lub wskazaną po ID).
- **Kary i odroczenia**: codzienne przypomnienia w dzień wypłaty oraz 1 dzień przed końcem 7-dniowej karencji; po terminie alert z przyciskami **Nałóż karę (15%)** lub **Uzgodniono odroczenie (+7 dni)** (można też włączyć tryb automatycznej kary).
- **Rekordy, statystyki i eksport CSV**: `/rekordy` pokazuje rekordowe kwoty pożyczek, najwyższe łączne zadłużenie i statystyki wszech czasów (plus odznaki 🏆 przy pobiciu rekordu), a `/eksport` generuje plik CSV do Excela/Google Sheets.
- **Trwała baza SQLite** montowana jako wolumen w Dockerze.

## Szybki start (Docker)

1. **Utwórz aplikację bota** w [Discord Developer Portal](https://discord.com/developers/applications):
   - W zakładce **Bot** skopiuj token.
   - W **OAuth2 → URL Generator** zaznacz scope: `bot`, `applications.commands`.
   - Uprawnienia bota: `Send Messages`, `Embed Links`, `Manage Messages` (do przypinania tablicy), `Read Message History`.
   - Zaproś bota na serwer.

2. **Skonfiguruj plik `.env`**:
   ```bash
   cp .env.example .env
   ```
   Uzupełnij `DISCORD_TOKEN` oraz `LENDER_USER_ID` (swoje / pożyczkodawcy ID użytkownika Discord — włącz *Tryb dewelopera* w Discordzie, kliknij PPM na profil → *Kopiuj ID użytkownika*). Opcjonalnie ustaw `GUILD_ID`, aby komendy slash pojawiły się od razu bez czekania na globalną synchronizację.

3. **Uruchom w Dockerze**:
   ```bash
   docker compose up -d --build
   ```

4. **Pierwsza konfiguracja na kanale Discord**:
   - `/konfiguracja kanal` — przypisz bieżący kanał
   - `/konfiguracja pozyczkobiorca @Znajomy` — ustaw pożyczkobiorcę do powiadomień
   - `/konfiguracja wyplata dzien:10` — ustaw dzień wypłaty
   - `/konfiguracja tablica` — utwórz i przypnij żywą tablicę długu

## Komendy Slash

| Komenda | Kto | Opis |
| :--- | :--- | :--- |
| `/pozyczka` | Pożyczkodawca | Zapisuje nową pożyczkę (z opcjonalnym nadpisaniem dnia lub %) |
| `/wniosek` | Każdy | Wysyła wniosek o pożyczkę z przyciskami Zatwierdź / Odrzuć |
| `/splata` | Pożyczkodawca | Księguje spłatę (FIFO lub na wskazane ID) |
| `/kara` | Pożyczkodawca | Nakłada karę (domyślnie 15% podstawy) na przeterminowane pożyczki |
| `/odroczenie` | Pożyczkodawca | Przedłuża termin spłaty pożyczki po uzgodnieniu |
| `/anuluj` | Pożyczkodawca | Anuluje błędny wpis |
| `/saldo` | Każdy | Pokazuje aktualne saldo i aktywne pożyczki |
| `/historia` | Każdy | Wyświetla historię pożyczek i operacji |
| `/kalkulator` | Każdy | Symuluje odsetki bez zapisywania pożyczki |
| `/tabela` | Każdy | Wyświetla aktualną tabelę oprocentowania i zasady |
| `/rekordy` | Każdy | Pokazuje rekordy pożyczek, rekord długu i statystyki wszech czasów |
| `/eksport` | Każdy | Eksportuje historię pożyczek lub operacji do pliku CSV |
| `/stawka ustaw\|krzywa\|reset` | Pożyczkodawca | Modyfikuje stawki oprocentowania i powiadamia na kanale |
| `/konfiguracja ...` | Pożyczkodawca | Zarządza ustawieniami bota i tablicą długu |

## Testy lokalne

```bash
pip install -r requirements.txt pytest pytest-asyncio
pytest -v
```
