# Katalog API platformy Trade'm (platform.tradem.online)

Stan: 11.12.2026, ok. 13:20 czasu polskiego. Analiza wyłącznie offline: bez logowania, bez połączeń z platformą i z siecią, bez otwierania `.env`, bez gita, bez uruchamiania poleceń bota. W folderach źródłowych niczego nie zmieniałem.

## 0. Skrót: 10 największych problemów (od najgroźniejszego)

1. **Kara nocna 1% od długu przy każdym shorcie rolowanym o północy.** Kod M zamyka short o 23:40 i otwiera o 00:10 czasu polskiego (kopia C jest od 13:17 poprawiana: zamknięcie 00:30, otwarcie 01:10), więc pożyczka zawsze żyje w chwili zadań serwera (najpewniej 00:50 i 01:00 PL). Zmierzone: 2 z 2 pożyczek otwartych 00:10 i 00:26 urosły dokładnie o 1%, 2 z 2 pożyczek dziennych nie zapłaciły nic. Model kosztów zakłada 0,6% na noc, realnie wychodzi ok. 1,4%. Kary nie widać w rankingu (patrz 6). Sekcje 3 (Z03–Z07), 4 (S01–S03), 5 (H1–H4).
2. **Mechanizm kary i stawki nieznane.** Trzy sprzeczne stawki: UI 0,05%/dzień, panel admina 10%/dzień, pomiar 1%/noc. Nie wiadomo, czy to kara za nieopłaconą ratę 0,05%, czy stałe odsetki. Nikt nie testował pożyczki z monetą w portfelu w chwili zadania. Nie wiadomo, czy przy innym układzie nie wyjdzie 10%.
3. **Moment i zasady rankingu końcowego nieznane.** Odejmowanie długu to tylko ustna deklaracja z Discorda (7.12). Nie wiadomo: który znacznik wyceny liczy się jako końcowy (23:50 czy 23:59:59), po jakiej cenie liczony jest dług, czy z narosłym 1%, i czy admin może zamrozić ranking.
4. **Strefa czasu.** Kod zakłada CET dla rund i dla „północy”, a dowody pośrednie wskazują, że zadania serwera idą wg UTC. Start finału (14.12) i koniec rundy mogą być przesunięte o godzinę względem założeń bota.
5. **Remisy.** Żywy ranking porządkuje równe wartości alfabetycznie po nazwie (380 z 380 próbkowanych znaczników), a kod i dokumenty zakładają kolejność „wg rejestracji” i „remis przegrywa”. W dniu pomiaru 17–29 drużyn stało na dokładnie 1 000 000, czyli blisko progu top 20.
6. **Ranking na żywo nie odejmuje pożyczek** (drużyny z shortem widoczne z ok. 1,5–2,1 mln), a wyceny kont wpływają partiami do kilku minut po znaczniku. Wartości bywają `null`, mają od 0 do 10 miejsc po przecinku. Okno korekty pożyczek w bocie to 6 h.
7. **`exchangeRate` nie jest wiarygodnym limitem.** Kupno wypełniało się 1,1% gorzej niż limit, a sprzedaż bywała odrzucana „Invalid exchange rate”. Jedyną ochroną jest porównanie z Coinbase; bez referencji `PriceGuard` przepuszcza wszystko.
8. **Skoki i zatrzymania kursu platformy:** +1% przez mniej niż 5 s (11–15% próbek), zatrzymany kurs +4–6%, wycena z takim skokiem w 2 z 11 przypadków. Wszystko z jednej sesji pomiarowej 5.12, więc częstość jest szacunkiem.
9. **Stałe kosztów w kodzie sprzeczne z pomiarem:** `FEE` = 0,2% przy realnej opłacie 0,10% wbudowanej w kurs, `LOAN_DAILY_INTEREST` = 10%, komunikaty „2%” i „2,5%” w kodzie i docs, `REOPEN_AFTER_MIN` = 10. Zaokrąglenia ETH niejednolite (jedna anomalia w górę).
10. **Niesprawdzone i nieudokumentowane:** limity zapytań i współbieżność sesji, `GET /ui/api/wallet` odpowiada 400 (a nasz `identyfikatory.py` na nim polega), trasy `/api/*` kontra `/ui/api/*`, pole `amountToDestWallet` kontra `amountToDestinationWallet`, tryb konserwacji `/ui/api/status`, „50% LTV” kontra pożyczki po ok. 97% portfela.

## 1. Źródła i oznaczenia

### 1.1 Skróty źródeł

| Skrót | Co to jest |
|---|---|
| M | Folder bota zespołu z logami: `D:\Kariera\trading\Monte-Carlo-Casino\` (kod Milana, pliki z 7.12 19:17). **To prawdopodobnie ten kod gra od 7.12** (nie sprawdzałem, który proces działa). Numery linii z „M” są dokładne, sprawdzone dziś ok. 13:30 |
| C | Kopia robocza `D:\Kariera\trading\Monte-Carlo-Casino-usprawnienia\` (start z kodu M, potem zmiany). **Od 11.12 ok. 13:17 ktoś edytuje ją równolegle**: `config.py` ma już `LOAN_DAILY_INTEREST = 0.01` i `LOAN_CHARGE_UTC = (23, 50)`, `chase.py` ma `REOPEN_AFTER_MIN = 20` liczone od startu zadań, komunikaty `bot.py`/`autopilot.py` mówią już „1% o 01:00”. Linie z C mogły się przesunąć, więc tam, gdzie nie sprawdziłem, podaję nazwę funkcji. Sprzeczności z sekcji 4 dotyczą kodu M, nie poprawionego C |
| T | Nasz osobny bot: `D:\Kariera\trading\tradem\` (klient: `api.py`, `identyfikatory.py`, `ranking.py`, opis: `README.md`, konfiguracja: `konfiguracja.przyklad.toml`). Nigdy nie uruchomiony na żywo na platformie (handel i odczyt niesprawdzone) |
| L | Zapisane logi bota zespołu: `D:\Kariera\trading\Monte-Carlo-Casino\logs\trades.csv` (35 wierszy, 7–11.12) i `ranking_history.jsonl` (3800 zapisów, 536 znaczników wyceny, 7.12 18:30Z – 11.12 12:00Z). Liczby z L policzyłem sam |
| N | Notatki własne (pomiary użytkownika z 10.12: historia konta w aplikacji, wpis „System”) |
| ZM | Pomiary Milana z 5.12 na koncie próbnym, opisane w `C\docs\RESEARCH.md` §5, §8 i `STRATEGY.md`. Surowych danych nie mam |
| K | Kod aplikacji webowej (publiczne pliki JS). Kopia pobrana dziś ok. 13:10 **przez kogoś innego** w lokalnym folderze roboczym (`webapp\js\`); stałe sprawdziłem lokalnie w tej kopii. Obok leży cudza notatka `aplikacja_webowa.md` |
| D | Oficjalne README `tradem-competition/tradem-client-api`, kopia lokalna `github\readme.md` (też cudza). Zawiera przykład odpowiedzi pożyczki z 5.12.2026 i próbki z 2023 |

### 1.2 Oznaczenia pewności

- **[Z]** zmierzone w konkursie (L), przeliczone przeze mnie. **[ZM]** zmierzone przez Milana 5.12 (praktyka, bez surowych danych). **[K]** z kodu aplikacji. **[D]** z oficjalnego README. **[N]** z notatki użytkownika. **[A]** założenie w kodzie, bez potwierdzenia.
- Pewność: **W** wysoka, **Ś** średnia, **N** niska.
- Czas: PL = UTC+1 (w grudniu). Znaczniki w L są w UTC.

## 2. Katalog endpointów

Adres bazowy `https://platform.tradem.online`. Wszystkie trasy „aplikacji” są pod `/ui/api/`. Ciała zapytań i odpowiedzi to JSON.

### 2.1 Tabela

| # | Metoda i ścieżka | Parametry / ciało | Kształt odpowiedzi | Użycie w bocie | Status |
|---|---|---|---|---|---|
| E01 | `POST https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=<publiczny klucz Firebase>` | `{email, password, returnSecureToken:true}` | `{idToken, refreshToken, expiresIn}` (`expiresIn` jako tekst sekund, domyślnie 3600) | C `client.py:24,162-177` (`expiresIn`, domyślnie 3600 s) | [Z], W (bot loguje się od 7.12). T używa starszego `https://www.googleapis.com/identitytoolkit/v3/relyingparty/verifyPassword` (`api.py:25`, z example.py [D]) [A] |
| E02 | `POST https://securetoken.googleapis.com/v1/token?key=…` | form: `grant_type=refresh_token`, `refresh_token` | `{id_token, refresh_token, expires_in}` | C `client.py:25,189-204`; odświeżanie 5 min przed końcem (`:209`) | [A]. Bot gra >4 doby, ale nie wiadomo, czy odświeżał, czy logował się ponownie |
| E03 | `POST /ui/api/auth/login` | nagłówek `Authorization: <idToken>` (surowy token, **bez** „Bearer”), bez ciała | ciało nieznane; **ustawia ciasteczko sesji** (Set-Cookie). Błąd ≥400 to tylko ostrzeżenie | C `client.py:179-187`; T `api.py:109-123` | [Z] W (tryb `cookie` domyślny, gra od 7.12) i [D]. Czas życia ciasteczka nieznany |
| E04 | `GET /ui/api/user` | brak | `{"user":{id, defaultAccountId (bywa null), accounts:[{id, name, type, wallets:[{id, currencyId, balance:"<tekst>"}]}]}}`. Portfele zagnieżdżone nie mają `accountId` | C `engine.py:59-100` (jedyne źródło sald i id portfeli) | [ZM]+[K] (UI czyta `user.accounts`), Ś. Kształt znam z testów `tests/test_selftest.py:31-34` |
| E05 | `GET /ui/api/wallet` | brak | **HTTP 400 na żywo** wg komentarza | C `engine.py:61-63` (tylko zapas); **T `identyfikatory.py:3-4` i `README.md:609` na nim polegają** | [ZM], Ś. Sprzeczność, patrz S12 |
| E06 | `GET /ui/api/ranking` | brak | po `unwrap`: lista `[{id, name, latestBaseCurrencyBalance}]`, posortowana malejąco wg wartości; 62→67 drużyn. `latestBaseCurrencyBalance` to **tekst** z 0–10 miejscami po przecinku (`"1000000"` dla bezczynnych), rzadko `null` | C `history.RankingRecorder` (zapis co minutę), `bot.py` status/watch, `engine.find_me`, `tie_winners` | [Z] W (kształt). Że `id` = id konta: [A] (`README.md:157-158`, `selftest.py:110`) |
| E07 | `GET /ui/api/ranking/timeline?from=<ISO ms Z>&to=<ISO ms Z>` | `from`, `to` jako `toISOString()` | `[{createdAt, snapshot:[{id,name,latestBaseCurrencyBalance}]}]`. **Tylko top 5 drużyn** | C `client.py:290-293`, `history.py:62-67` (znacznik wyceny), `engine.build_field` | [ZM] W (top 5); [K] trasa |
| E08 | `GET /ui/api/rates?currencyId=BTC\|ETH&type=current` | `currencyId` **wielkimi**, `type=current` | `{"rates":{"ticker":{"lastTrade":{"p":…},"day":{"c":…},"min":{"c":…}}}}` (migawka w stylu Polygon). Cena w USD za 1 monetę | C `client.py:66-84,304-307`; `execution.py:46-50,125`; `engine.load_account`; T `api.py:150-154,209-221` | [ZM] W; wariant `type=history` zob. E15 |
| E09 | `GET /ui/api/accounts/{accountId}/loans[?status&limit&offset]` | opcjonalne `status`, `limit`, `offset` | lista pożyczek (kod toleruje `data` i `loans`): `{id, accountId, currencyId:"eth", amount:"<tekst>", paidAmount, time, closedAt\|null, createdAt, updatedAt}` | C `shorts.parse_loans`, `engine.load_account`, `bot.py` `cmd_loans` (zakłada pola `transactions`, `comment`, `type` [A]) | Rdzeń pól [Z] (z odpowiedzi POST/PATCH w `trades.csv`); sam GET [ZM] |
| E10 | `GET /ui/api/accounts/{accountId}/loans/{coin}/allowed_value` | `coin` **małymi** (`eth`, `btc`) | `{"data":{"allowedLoanValue":"<tekst>","takenLoanValue":"<tekst>"}}`. **`allowedLoanValue` jest w jednostkach monety**, mimo nazwy (przycisk „Max” w UI wpisuje je jako ilość pożyczki) | C `shorts.allowed_coins`, `ShortDesk.open` | [K] W; [ZM] „ok. 100% wartości portfela” |
| E11 | `POST /ui/api/transactions` | `{sourceWalletId, destWalletId, amountFromSourceWallet:<liczba>, exchangeRate:<liczba>}`. Alternatywa „ilość docelowa”: README `amountToDestWallet`, **UI wysyła `amountToDestinationWallet`** | `{"transaction":[{id, sourceWalletId, amountFromSourceWallet:"…", destWalletId, amountToDestWallet:"…", exchangeRate:"…", creatorId, state:"done", createdAt, …}]}`. Wykonanie **synchroniczne** (`state:"done"`) | C `client.py:321-336`, `execution.py:61-101` | [Z] W (kształt i pola z `trades.csv`). Ilość docelowa: niezmierzona (bot używa tylko źródłowej) |
| E12 | `POST /ui/api/accounts/{accountId}/loans` | `{amount:<liczba>, currencyId:"eth"\|"btc"}` (**małymi**) | `{"loan":{id, accountId, currencyId, amount:"…", paidAmount:"0", time, closedAt:null, createdAt, updatedAt}}` oraz wg [D]: `transaction` (komentarz „Loan disbursement - Loan ID: …”, kurs 1), `provisionTransaction` (prowizja w USD, komentarz „Loan provision”), `provisionAmount` | C `client.py:347-351`, `ShortDesk.open` | rdzeń [Z] W; `transaction`/`provision*` [D] |
| E13 | `PATCH /ui/api/accounts/{accountId}/loans?loanId=<id>` | brak ciała | `{"result":{id, amount:"…", paidAmount:<liczba>, time, closedAt, createdAt, updatedAt, accountId, currencyId, …}}`; wg [D] także `transaction` (komentarz „Loan repayment …”), `paymentAmount`, `fullyPaid`. Wymaga monety w portfelu na cały dług (kod kupuje z zapasem) | C `client.py:353-354`, `ShortDesk.close` | rdzeń [Z] W; reszta [D]. Czy dopuszcza spłatę częściową: [A] |
| E14 | `GET /ui/api/transactions?from&to&offset&limit` | UI: `getTransactions(from,to,0,200)` | `{"transactions":[…]}` | C `client.py:300-302` (tylko `from`), **nieużywane** | [K] |
| E15 | `GET /ui/api/rates?type=history&currencyId&from&to&multiplier&timespan` | `from`,`to` w ms | `{"rates":{"results":[{t,o,h,l,c,vw}]}}` | C `client.py:309-319`, **nieużywane** | [K] (parametry UI: `currencyId,type,from,to,multiplier,timespan`) |
| E16 | trasy tylko w aplikacji: `/ui/api/wallet/{id}`, `/wallet/{id}/states`, `/wallet/{id}/valuation`, `/accounts`, `/accounts/{id}`, `/accounts/{id}/valuation?from&to`, `/accounts/valuation`, `GET\|POST /ui/api/status {appStatus}` | zob. K | nieznane | C ma `wallet_states` (`:282`) i `account_valuation` (`:295`), **nieużywane** | [K] |
| E17 | trasy administratora `/ui/api/admin/*` (users, telemetry, rates/reconnect, jobs/trigger, reset, …) | – | – | **nie wywoływać** | [K] |
| E18 | oficjalne trasy `/api/*`: `POST /api/transactions`, `GET /api/wallet/:id/valuation?limit&fromTime&toTime&offset`, `POST /api/accounts/:id/loans`, `PATCH /api/accounts/:id/loans?loanId=` | jak E11–E13; wycena: lista `[{id, balance, baseCurrencyBalance, createdAt, updatedAt, walletId, accountValuationId}]` | **inna koperta niż w `/ui/api`:** transakcja jako JSON:API `{jsonapi, data:[{type,id,attributes}]}` | tylko T: `api.py:140-194` (saldo z `/api/wallet/:id/valuation?limit=1`) | [D] wyłącznie. Żadna z nich niesprawdzona na żywo. Czy `/api` i `/ui/api` zachowują się tak samo (np. `exchangeRate`), nie wiadomo |

### 2.2 Konwencje, typy i jednostki

- **Kwoty w odpowiedziach to teksty** dziesiętne, w ciałach zapytań liczby. `paidAmount` bywa tekstem (`"0"` przy tworzeniu) i liczbą (po spłacie, `PATCH`). Kwoty po naliczeniu kary mają szum zmiennoprzecinkowy (`"346.75168499999995"`), czyli platforma liczy w float JS [Z].
- **`exchangeRate` = jednostki docelowe na 1 źródłową**: kupno ETH za USD to ETH na USD (np. 0,0007048, cena = 1/kurs), sprzedaż to USD na monetę. Etykieta w README („USD/BTC”, „SOURCE/DESTINATION”) jest mylna [D vs Z]. `amountToDestWallet` = `amountFromSourceWallet × exchangeRate` co do zaokrąglenia (sprawdzone na 9 transakcjach), więc **opłaty nie widać jako osobnej kwoty**: siedzi w kursie.
- **Czas:** ISO-8601 UTC z milisekundami i `Z`; zapytania `from/to` jak `Date.toISOString()`; `rates?type=history` w ms od epoki.
- **Wielkość liter `currencyId`:** `rates` wielkimi (`BTC`), `loans` (POST, ścieżka `allowed_value`) małymi (`eth`), odpowiedzi pożyczek małymi, portfele różnie (kod normalizuje `.upper()`, `client.py:98-101`).
- **Kroki i minima:** USD 2 miejsca, BTC 5, ETH 4; minimalne zlecenie $5 oraz 1e-5 BTC / 1e-4 ETH [K: `MIN_TRANSACTION_USD:5`, `minAmount`, `stepDecimals`].
- **Identyfikatory:** UUID; w rankingu `id` unikalne, `name` nie (1 duplikat w ostatnim znaczniku) [Z].
- **Zakres znaczników wyceny** i **kolejność w rankingu:** patrz Z21–Z26.

### 2.3 Założenia w kodzie bez pomiaru (lista [A])

| Założenie | Gdzie |
|---|---|
| tryby `bearer` i `raw` jako zapas logowania | C `client.py:212-217` (`_auth_headers`) |
| domyślny czas życia tokenu 3600 s | C `client.py:177` |
| odpowiedź 429 z nagłówkiem `Retry-After`; odstęp 0,25 s między zapytaniami | C `client.py:46,134`, `request` |
| `id` w rankingu = id konta | C `README.md:157-158`, `selftest.py:110` |
| koperta listy pożyczek `data` albo `loans`; pole `transactions` w pożyczce | C `shorts.py:47-49`, `bot.py:414` |
| serwer sprawdza minimum zlecenia i minimum monety (UI sprawdza na pewno) | C `config.py:35,38` |
| platforma ucina ilości w dół do kroku | C `config.py:36`, `shorts.plan_close`; zob. Z16 (jedna anomalia) |
| strefa czasu rund = CET | M `config.py:65`, C `config.py:71`, T `konfiguracja.przyklad.toml:6-7` |
| 15% wycen łapie skok o +0,7% | `config.py` (`VALUATION_SPIKE_P`, `VALUATION_SPIKE_SIZE`), z 11 próbek |
| wycena portfela po starcie rundy może jeszcze pokazywać stan próbny (15 min przerwy) | T `konfiguracja.przyklad.toml:8-9` (`opoznienie_startu_min`) |
| `GET /api/wallet/:id/valuation?limit=1` to saldo na żywo, a nie wycena co 10 min | T `README.md:315-318` (sam autor zaznacza jako otwarte) |
| odsetki pożyczki 10% o 00:00 czasu polskiego | M `config.py:56`, zob. S01 |

## 3. Zachowania i dziwactwa platformy

Każdy wiersz: co, źródło, pewność. „Zmierzone” znaczy: policzone z L (konkurs) albo ZM (praktyka 5.12).

### 3.1 Koszty

| ID | Zachowanie | Źródło | Pewność |
|---|---|---|---|
| Z01 | **Opłata handlowa 0,10%**, wbudowana w kurs wykonania. UI liczy `fee = 0,001 × kwota` i w formularzu pokazuje „Fee 0.10%”. W konkursie 16 wypełnień kawałków kosztowało wobec Coinbase **0,078–0,136%, mediana 0,100%, 7 z 16 dokładnie 0,100%**. Stąd hipoteza: kurs wykonania = notowanie Coinbase ±0,1% opłaty. Napis „0,25% za transakcję” z komentarzy Milana **nie występuje w kodzie aplikacji** (0 trafień `0.25%`/`0.0025`) | K (`.001*` w paczce `135-…js`), Z (`trades.csv`, kolumna `detail`) | W co do 0,10%; N co do hipotezy o źródle ceny |
| Z02 | **Prowizja pożyczki 0,2%** wartości, pobierana z portfela USD przy wypłacie („Provision Fee (0.2%)”, „Deducted from USD wallet on disbursement”). Przykład z README: 901,6 USD za 10 BTC ≈ 0,2%. ZM: cztery pożyczki ok. $970k kosztowały ok. $1850 każda (0,19%), test $20 kosztował $0,04. Komentarz Milana „aplikacja pokazuje 2%” nie ma pokrycia w kodzie aplikacji. Bot odmawia otwarcia, gdy USD < prowizja (`ShortDesk.open`) | K, D, ZM | W |
| Z03 | **Pożyczka rośnie o 1% w nocy.** Pole `amount` pożyczki powiększa się dokładnie o 1% długu, gdy pożyczka jest aktywna w chwili zadań serwera. Zmierzone na 4 zamkniętych pożyczkach (załącznik A): dwie przeszły przez noc (00:26 i 00:10 PL) i obie wzrosły dokładnie ×1,0100; dwie otwarte i zamknięte w ciągu dnia (13:09–15:48, 15:48–23:40 PL) nie zmieniły się wcale. Pożyczka nr 4: 631,5108 → 637,82590785 ETH, a dług przy spłacie 637,82589285 = (631,5108 − 0,000015) × 1,01, czyli **1% naliczono od długu po odjęciu 0,000015 ETH spłaconych przez „System”** (to mój wniosek z arytmetyki: najpierw rata, potem 1%) | Z (`trades.csv`: wiersze LOAN/REPAY), N | W co do wielkości i istnienia; Ś co do godziny i mechanizmu |
| Z04 | **Godzina nocnych zadań.** Panel admina: „Loan Payments (23:50)” (`processAllLoans`, „All Loans Repayment”) i „Loan Interest (00:00)” (`applyInterestToAllLoans`); wpis „System / Loan Payoff 0,0000 ETH” użytkownika w historii konta z 10.12 00:50:39 PL. Pożyczka 00:10–23:40 PL nie przeszła ani przez 00:00, ani przez 23:50 **czasu polskiego**, a zapłaciła, więc zadania idą wg **UTC** (23:50 UTC = 00:50 PL, 00:00 UTC = 01:00 PL). Okno 1% z logów: między 00:26 a 13:09 PL (żadna pożyczka nie żyła w pozostałych godzinach), co też pasuje | K (admin), N (wpis System), Z (okno), wniosek o UTC także w cudzej notatce `aplikacja_webowa.md` | Ś–W |
| Z05 | **Rata „Facility Amortization 0,05% / day”** (pulpit) i „Daily Interest 0,05% / day, Accrued daily” (strona pożyczki). Przy pożyczce 631,5108 ETH rata = 0,3158 ETH. Z liczb pożyczki nr 4 wynika, że w nocy z 9 na 10.12 „System” spłacił tylko 0,000015 ETH (wpis „Loan Payoff 0,0000 ETH” 00:50:39 PL w historii konta [N]); przypuszczalnie tyle monety leżało wtedy w portfelu. Tu leży hipoteza H1 z sekcji 5.1 | K (UI), N | Ś |
| Z06 | **Odsetki „10% daily”** to tekst z panelu administratora („Calculate & apply 10% daily loan interest to all active loans”) i kolejka `loanInterest`. W konkursie nigdy nie zaobserwowano 10% (0 z 2 nocy), tylko 1%. Zbieżności liczbowe: 1% = 20 × 0,05% = 10% / 10 | K, Z | N (znaczenie nieznane) |
| Z07 | **Kary nie widać w rankingu**, bo żywy ranking nie odejmuje długu (Z23). Widać ją tylko w polu `amount` pożyczki i w historii konta. Wartość portfela liczona przez bota odejmuje dług z `amount − paidAmount`, więc bot ją „czuje”, ale nie ma jak jej porównać z rankingiem | Z, C `engine.load_account` | Ś |
| Z08 | **Jedna aktywna pożyczka na konto** („Policy: Max 1 active loan per account”); UI zgłasza błąd „Account already has an active loan”. Pożyczać można tylko BTC i ETH | K, ZM | W |
| Z09 | **Maksymalna pożyczka ≈ 100% wartości portfela.** W konkursie przyznano pożyczki po ok. $950–970k przy portfelu ok. $1,0 mln (626 ETH 9.12, 671 ETH 11.12). UI pisze „Collateral: 50% LTV Max, Portfolio equity backed” (spójne tylko, jeśli LTV liczyć wobec aktywów brutto po sprzedaży pożyczonej monety) | Z, K, ZM | Ś |
| Z10 | **Wielkie litery w `currencyId` pożyczki** → platforma liczyła maksymalną pożyczkę jako 0. Dlatego `create_loan` i `allowed_value` używają małych liter | ZM (`client.py:349-350`, `RESEARCH.md` §5) | W |
| Z11 | **Spłata** wymaga w portfelu całego długu w monecie (po naliczeniu 1%). Bot kupuje o 1 krok i ok. 0,2% za dużo, a nadwyżkę po spłacie sprzedaje osobno (w `trades.csv` po każdej spłacie jest osobny SELL), płacąc opłatę dwa razy. Koszt drobny (rząd 0,1–0,2% wartości nadwyżki) | Z (`trades.csv`: BUY, REPAY, SELL) | W |

### 3.2 Ceny i wykonanie

| ID | Zachowanie | Źródło | Pewność |
|---|---|---|---|
| Z12 | **Semantyka `exchangeRate` jest niejasna.** README: transakcja odrzucona, gdy bieżący kurs jest niższy niż podany (limit „najgorszego akceptowalnego”). Pomiar Milana: kupno wypełniło się 1,1% gorzej niż wysłany limit (więc limit ignorowany), a sprzedaż zbudowana z zatrzymanego kursu została odrzucona HTTP 400 `transaction/invalid/exchange_rate` „Invalid exchange rate”. W konkursie wszystkie wypełnienia mieszczą się w limicie (sprawdzone na 9 transakcjach z pełnym kursem). UI domyślnie ustawia limit na kwota/kurs × 0,999. Hipotezy w 5.1 (H5) | D, ZM, Z, K | Ś co do faktów, N co do mechanizmu |
| Z13 | **Skoki kursu platformy**: ok. +1,0–1,1% ponad rynek na mniej niż 5 s, w 11–15% próbek co 5 s (test 10 min), tylko w górę (zła strona dla kupna, dobra dla sprzedaży). `PriceGuard` czeka do 180 s na normalny kurs (`execution.py:110-154`, `max_wait_s`), duże zlecenia `Executor` dzieli na kawałki ≤ $100 tys. (`executor.py:151`) W konkursie: 16 wypełnień bez skoku (najgorsze 0,136%) | ZM (`RESEARCH.md` §5), Z | Ś (jedna sesja pomiarowa) |
| Z14 | **Zatrzymany kurs (stale quote)**: platforma pokazała ETH $1383 przy Coinbase $1298–1326, a transakcje wypełniały się po ok. $1305 (+4–6%). Skutki: złe wymiarowanie, odrzucone sprzedaże, kupno 786 ETH na dług 741 ETH. `PriceGuard.fair` traktuje odchylenie >2% jako nieaktualny kurs i **nie blokuje** (`execution.py:131-136`) | ZM (`RESEARCH.md` §8) | Ś |
| Z15 | **Brak referencji = brak ochrony**: `PriceGuard.check` zwraca `nan`, gdy Coinbase nie odpowie, a `fair()` wtedy zwraca `True` (`execution.py:121-136`). Zlecenie idzie bez kontroli, a `exchangeRate` i tak nie chroni (Z12) | C | W (z kodu) |
| Z16 | **Kroki zaokrągleń.** Kwoty docelowe mają 2 miejsca (USD), 4 (ETH), 5 (BTC). Na 9 sprawdzonych transakcjach z L osiem zgadza się z ucięciem w dół, a **jedna jest zaokrąglona w górę** (8.12 15:22 PL, kupno: iloczyn 347,8046717, platforma pokazała 347,8047). UI zaokrągla pole wejściowe do 2 miejsc (kupno) albo do kroku monety (sprzedaż). Pożyczki ETH przyjmowane z 4 miejscami | Z, K | Ś |
| Z17 | **Minimum zlecenia**: $5 i 1e-5 BTC / 1e-4 ETH; w UI blokada „Min order”. Czy serwer to egzekwuje: nieznane. Nasz bot T ma własne $10 000 (`konfiguracja.przyklad.toml:111`), to nie reguła platformy | K, A | W (UI), N (serwer) |
| Z18 | **Kurs wykonania ≈ Coinbase ±0,1%**: 7 z 16 wypełnień ma koszt dokładnie +0,100%. Hipoteza: wykonanie bierze notowanie zbliżone do Coinbase, a skoki i zatrzymania pochodzą z innego źródła (`/rates`, wycena) | Z | N |
| Z19 | **Transakcja jest synchroniczna** (`state:"done"` w odpowiedzi); brak stanów pośrednich w logu | Z | W |
| Z20 | **Limity zapytań i błędy HTTP**: dokumentacja milczy; klient obsługuje 429 przez `Retry-After` i powtarza GET przy 5xx, ale **logi nie zapisują błędów HTTP**, więc brak danych, czy 429 kiedykolwiek wystąpiło | A | N |

### 3.3 Wycena i ranking

| ID | Zachowanie | Źródło | Pewność |
|---|---|---|---|
| Z21 | **Wycena co 10 minut**: znaczniki `createdAt` o :00, :10, … UTC plus 4–11 s. 460 z 536 odstępów równo 10,0 min. Nieregularności (sprawdzone dziś): 8.12 14:20Z → 14:40Z (brak 14:30), 14:40Z → 14:58:14Z (brak 14:50), 14:58:14Z → 15:00:12Z, potem 15:10:51Z; oraz 9.12 08:50Z → 09:10Z (brak 09:00). Poza tym odstępy 10 min ±0,7 min. Zadania serwera „Valuations (10m)”, „Snapshots (10m)” | Z, K | W |
| Z22 | **Wyceny kont wpływają partiami po znaczniku**: w obrębie jednego znacznika mediana 6 różnych zapisów (do 13), w pierwszych 1–2 minutach po znaczniku wpada seria zapisów po ok. 15–20 zespołów naraz, potem pojedyncze zmiany. Między pierwszym a ostatnim zapisem tego samego znacznika zmienia się mediana 25 z ok. 65 zespołów. Wniosek: **migawka rankingu w trakcie okna miesza wyceny z dwóch znaczników** (część zespołów z ostatnich ≤10 min) | Z | Ś (interpretacja) |
| Z23 | **Ranking na żywo nie odejmuje otwartych pożyczek.** 5.12 konto Milana pokazywało ok. $1,9 mln przy realnych ok. $0,98 mln, a w nocy 10/11.12 bot widział ok. 10 rywali na 1,5–2,1 mln. Organizatorzy (Discord, 7.12, ustnie) potwierdzili, że **ranking końcowy odejmuje pożyczki**. Brak pisemnego źródła; nieznane: po jakiej cenie, z narosłym 1% czy bez | ZM (`RESEARCH.md` §8, §11), `USPRAWNIENIA.md` (pozycje 1 i 10) | W (zachowanie na żywo), N (deklaracja o końcowym) |
| Z24 | **Skoki wyceny**: 2 z 11 wycen (5.12) policzyło BTC o ok. +0,66% wyżej niż Coinbase; reszta −0,15…+0,05%. Szacunek 15% wycen na monetę jest z tej jednej próby. Wartość końcowa z takim skokiem dałaby posiadaczom monety ok. +0,7% × udział | ZM (`RESEARCH.md` §5) | Ś–N |
| Z25 | **Format wartości rankingu**: tekst o zmiennej liczbie miejsc (0 do ok. 10 miejsc po przecinku), bezczynni zawsze `"1000000"`, rzadko zdarza się `null` (na końcu listy). Kod `engine.tie_winners` porównuje kolejność z listy, a historia zapisuje wartości jako teksty, co jest kruche przy innym formatowaniu tej samej liczby (nie sprawdzałem, czy to realny problem) | Z | W |
| Z26 | **Kolejność remisów**: przy równej wartości `"1000000"` lista rankingu jest posortowana **alfabetycznie wg nazwy, rosnąco, bez rozróżniania wielkości liter** (380 z 380 próbkowanych znaczników; grupa 17–29 drużyn; w ostatnim znaczniku 17). Sprzeczne z wnioskiem Milana z 5.12 („nie wg nazwy ani id, prawdopodobnie rejestracja”). Czy ranking końcowy użyje tej samej kolejności: nieznane. Poza grupą 1 000 000 w próbce nie było remisów | Z (mój test), ZM (`RESEARCH.md` §5) | W co do listy na żywo, N co do rankingu końcowego |
| Z27 | **Timeline ma tylko top 5**, żywy ranking wszystkie drużyny; liczba drużyn rosła podczas rundy (62 → 67) | ZM, Z | W |
| Z28 | **Admin może zamrozić ranking** („Stop Valuations (Freeze Ranking)”) i **zresetować platformę** („Reset all valuations, transactions, loans, and wallet balances to initial values”). Czy i kiedy użyją: nieznane (T `README.md` zakłada, że po starcie rundy wycena może jeszcze chwilę pokazywać stan próbny) | K | W (istnienie funkcji) |
| Z29 | **Wartość po stronie bota ≠ wartość platformy.** `load_account` wycenia po Coinbase, platforma po własnym kursie (ze skokami). Dopisane jako kandydat 4 w USPRAWNIENIA.md:41-43 (uzgadnianie co godzinę) | C `engine.py:103-127` | W |

### 3.4 Czas i sesja

| ID | Zachowanie | Źródło | Pewność |
|---|---|---|---|
| Z30 | **Terminy rund**: eliminacje 7.12 00:00 – 11.12 23:59, finał 14.12 00:00 – 18.12 23:59, wyniki do 31.01.2027 (regulamin, T `README.md:25`). **Strefa czasu nie jest podana**; kod zakłada CET (UTC+1), a `ROUNDS` ma koniec 23:59:59, nasz T 23:59:00 | regulamin, A | N |
| Z31 | **Nocne zadania serwera chodzą wg UTC** (Z04). `minutes_to_midnight` w bocie liczy polską północ (`shorts.py:67-71`), więc nie trafia w zadania o 00:50 i 01:00 PL | Z, K, C | Ś |
| Z32 | **Logowanie**: Firebase (e-mail+hasło) → `idToken` → `POST /ui/api/auth/login` z surowym tokenem w `Authorization` → ciasteczko sesji, na którym jadą wszystkie dalsze wywołania (bez nagłówka autoryzacji). Przykład z README dodaje nagłówki `x-content-original`, `Cache-Control`, `Pragma`; klient Milana ich nie wysyła i działa, więc są zbędne (T je wysyła, `api.py:26-32`). Czas życia ciasteczka i skutek drugiego logowania na tym samym koncie nieznane | Z (pośrednio), D | Ś |
| Z33 | **Dwie rodziny tras**: `/api/*` (README, 2023 + próbki z 2026) i `/ui/api/*` (aplikacja). Odpowiedzi różnią się kopertą. Nasz T używa `/api`, Milan `/ui/api` | D, Z | W (różnica kształtu) |
| Z34 | **Tryb konserwacji**: aplikacja ma stronę `error/maintenance` i `GET/POST /ui/api/status {appStatus}`. Bot tego nie sprawdza; zachowanie API w konserwacji nieznane | K | N |

## 4. Sprzeczności: aplikacja, założenia w kodzie, pomiary

### 4.1 Tabela sprzeczności

| ID | Temat | Aplikacja (K) | Założenie w kodzie / docs (stary kod, który gra) | Pomiar (Z / ZM) | Skutek |
|---|---|---|---|---|---|
| S01 | **Odsetki od pożyczki** | UI 0,05%/dzień; admin 10%/dzień o 00:00 | M `config.py:56`: `LOAN_DAILY_INTEREST = 0.10`, „ASSUMPTION: charged at 00:00 (admin panel text)”. Używane w `tournament.switching_cost` (l.101) jako `min(0,10; loan_fee + 2·fee)` = 0,6%, więc 10% nigdy nie wchodzi do wyceny. C od 13:17 ma już 0,01 | 1%/noc o ok. 00:50–01:00 PL, niewidoczne w rankingu | Koszt shorta przez noc zaniżony. Zob. S02 |
| S02 | **Koszt rolowania na noc** | – | C `bellman.py:266`: `roll = log1p(-(loan_fee + 2·fee)·|e|)` = 0,6% przy `FEE`=0,2%; `tournament.py:101`; `STRATEGY.md:143-148` (reguła 6); `backtest.py:72` „2% loan fee + two 0.25% trades”; M `bot.py:96` drukuje „(2.5%)” | Realnie: prowizja 0,2% + 2 × 0,10% + 1% kary = ok. 1,4% | Bellman i optymalizator wybierają shorta przez noc, jakby kosztował 0,6%. W finale (shorty jako główna dźwignia) to ok. 0,8 pp na noc za dużo |
| S03 | **Godziny zamknięcia i otwarcia shorta** | zadania serwera: 23:50 i 00:00 (UTC wg dowodów, czyli 00:50 i 01:00 PL) | M `chase.py:24-26`: zamknięcie 20 min przed północą PL (23:40), ponowne otwarcie 10 min po północy PL (00:10); M `chase.py:110` i `autopilot.py:41`: „10% interest at 00:00”; `bellman.decide_live` (parametr `reopen_after_min`) | pożyczki otwarte 00:10 i 00:26 zapłaciły 1% | Cykl 23:40 → 00:10 PL zawsze zostawia pożyczkę żywą w chwili zadań. C (edytowana od 13:17) zamyka 20 min przed 00:50 PL (00:30) i otwiera 20 min po starcie zadań (01:10 PL), czyli poza oknem kary, o ile hipoteza UTC jest prawdziwa (nie przeglądałem reszty zmian) |
| S04 | **Opłata handlowa `FEE`** | „Fee 0.10%” (`fee = 0,001·kwota`) | C `config.py:32-34`: komentarz „web app shows 0.25%”, `FEE = 0,002`. T `konfiguracja.przyklad.toml:108`: `oplata = 0.001` (zgodne) | wypełnienia 0,078–0,136% (mediana 0,100%) | Stała 2 × za duża: `chase.lock_value` (minimum `fee+buffer` = +0,25% zamiast +0,15%), `shorts.plan_close` (nadkup), `execution.min_rate`, Bellman. Próg „lock +0,25%” wybierano w backteście przy FEE=0,2% |
| S05 | **Prowizja pożyczki `LOAN_FEE`** | „Provision Fee (0.2%)” | M `config.py:55`: 0,2% (zgodne z pomiarem), ale komentarz „web app shows 2%”, `client.py:348` „Costs a 2% fee”, `tournament.py:13,91`, `backtest.py:72`, M `bot.py:96`, `STRATEGY.md:168-184` (pytanie 10 do organizatorów) | 0,2% | Wartość liczbowa dobra, teksty i komunikaty dla użytkownika sprzeczne z kodem (wprowadzają w błąd przy ocenie kosztu) |
| S06 | **Strefa czasu rund** | etykiety zadań bez strefy | M `config.py:65`: `CET = UTC+1`; `ROUNDS` 7.12 00:00–11.12 23:59:59 PL | zadania serwera wg UTC (Z04) | Jeśli rundy też idą wg UTC, start i koniec są o 1 h późniejsze (np. koniec rundy 00:59:59 PL dnia następnego). Bot uzna rundę za zakończoną o godzinę za wcześnie (`engine.active_round`) |
| S07 | **Wycena końcowa i pożyczka** | – | docstring `chase.decide` (parametr `round_over`): „leaderboard ignores open loans, so a loan must never be open at a valuation that counts” kontra docstring `chase.roll_before`: short trzymany przez wycenę 23:50, bo „organizatorzy potwierdzili odejmowanie”. `RESEARCH.md` §8 (5.12) kontra §11 (7.12). Oba docstringi są nadal w C | deklaracja ustna 7.12 | Kod idzie za nowszą wersją (zamknięcie 23:52), ale dwa docstringi nadal głoszą przeciwne zasady. Krytyczne pytanie P3 |
| S08 | **Godzina zamknięcia ostatniej nocy** | – | `STRATEGY.md:143-148`: „15 min na ostatnią noc”; `chase.py:25`, `README.md:107-121`: 8 min (23:52) | – | Dokumentacja rozjechana z kodem (kod ma 8) |
| S09 | **Remisy** | – | `RESEARCH.md` §5, `bellman.py:27` („the platform orders equal values by registration”), `bellman.py:243-245` (short przegrywa remis), `tournament.py:49,212`: „remis przegrywa” | lista rankingu wg nazwy rosnąco, bez rozróżniania wielkości (Z26) | Model zakłada, że 17–29 bezczynnych drużyn zawsze wyprzedza nas przy remisie. `engine.tie_winners` bierze kolejność z listy, więc jest odporna; ale wniosek „nie wg nazwy” w docs jest nieaktualny |
| S10 | **Maksymalna pożyczka / LTV** | „50% LTV Max” | T `README.md:31`: „LTV do 50%”, `konfiguracja.przyklad.toml:113`: `max_ltv = 0.40`; C: „ok. 100% wartości portfela” | pożyczki po ok. 97% portfela przyznane | T ma ostrożniejszy limit niż platforma (bezpieczny kierunek), ale definicja LTV niejasna |
| S11 | **Minimalna transakcja** | $5 + 1e-5/1e-4 monety (UI) | C `config.py:35`: $5 (zgodne); T `konfiguracja.przyklad.toml:111`: $10 000 (własna reguła) | – | Brak sprzeczności z platformą; T ignoruje transakcje poniżej $10 tys. |
| S12 | **Odczyt portfeli** | UI czyta portfele z `user.accounts[].wallets` | komentarz w `engine.account_wallets`: `/ui/api/wallet` „answers 400”; T `identyfikatory.py:3-4` i `README.md:609` czytają właśnie `/ui/api/wallet` (adres „ustalił zespół 5.12”) | HTTP 400 wg komentarza | Nasz skrypt `identyfikatory` prawdopodobnie nie zadziała; trzeba czytać `/ui/api/user` |
| S13 | **Pole ilości docelowej** | UI wysyła `amountToDestinationWallet` | D i T `api.py:174`: `amountToDestWallet`; odpowiedź zwraca `amountToDestWallet` | niezmierzone (bot Milana używa tylko ilości źródłowej) | Jedno z dwóch nazw może być ciche ignorowane. Przed użyciem przetestować w praktyce |
| S14 | **Koperta transakcji** | – | T `api.py:224-236` obsługuje JSON:API i `{"transaction":[…]}` | live `/ui/api`: `{"transaction":[…]}`; README `/api`: JSON:API | Trasy `/api/*` nietestowane na żywo, więc kształt z T [A] |
| S15 | **Saldo z wyceny kontra na żywo** | – | T `api.py:140-148` czyta saldo z `GET /api/wallet/:id/valuation?limit=1` (wycena) | C czyta `balance` z `/ui/api/user` (bot Milana opiera na tym całą logikę po transakcjach) | Jeśli to wycena co 10 min, saldo bota T opóźnione do 10 min (autor zaznaczył to jako otwarte) |
| S16 | **Okno korekty pożyczek rywali** | ranking nie odejmuje długu | C `engine.build_field` (domyślnie `hours=6.0`), `exposure.correct_loans` wykrywa skok >25% w 10 min | pożyczki rywali sprzed 6 h nie są odejmowane | Zaniżone miejsce bota: P(top 20) 46% zamiast ok. 64% (`USPRAWNIENIA.md`, pozycje 1 i 10). To błąd bota wywołany cechą Z23 |
| S17 | **Pomiary próbne kontra konkursowe** | – | C `config.py:65-67` (15% skoków wycen), `RESEARCH.md` §5 (dwie sesje 5.12) | w konkursie 16 wypełnień bez skoku | Częstość skoków i zatrzymań kursu pochodzi z jednego dnia praktyki; w konkursie nikt jej nie zmierzył na surowych notowaniach |

### 4.2 Miejsca w kodzie (stary kod) z wpisaną na sztywno wartością sprzeczną z pomiarem

| Plik:linia (oryg., C) | Wartość | Pomiar | Uwagi |
|---|---|---|---|
| M `config.py:56` `LOAN_DAILY_INTEREST` | 0,10 (o 00:00 PL) | 0,01 (o ok. 00:50–01:00 PL, UTC 23:50/00:00) | używana tylko w `tournament.switching_cost`, gdzie wygrywa 0,6%; zob. S01–S02 |
| M `config.py:34` `FEE` (`TRADEM_FEE`) | 0,002 | 0,001 wbudowane w kurs | zob. S04 |
| M `config.py:55` `LOAN_FEE` (`TRADEM_LOAN_FEE`) | 0,002 | 0,002 | zgodne; teksty „2%”/„2,5%” sprzeczne (S05) |
| M `chase.py:26` `REOPEN_AFTER_MIN` | 10 min po północy PL | pożyczki otwarte 00:10 i 00:26 PL zapłaciły 1% | zob. S03; użyte w `bot.py:917` i `bellman.decide_live` |
| M `chase.py:24` `ROLL_BEFORE_MIN` | 20 min przed północą PL (23:40) | zadania o 00:50/01:00 PL | zamknięcie nie jest powiązane z godziną naliczenia |
| M `chase.py:25` `LAST_NIGHT_ROLL_BEFORE_MIN` | 8 (23:52) | – | docs mówią 15 (S08) |
| M `config.py:65` `CET`, `ROUNDS` | PL; koniec 23:59:59 | zadania UTC; T ma 23:59:00 | S06 |
| M `shorts.py:68` `minutes_to_midnight` (docstring „next 00:00 Polish time, when loan interest is charged”) | polska północ | – | steruje zamknięciem shorta; M `bot.py:560` ostrzega „interest is charged in N minutes” |
| `tournament.py:101` `per_night` | `min(0,10; loan_fee+2·fee)` | ok. 1,4% | efektywnie zawsze 0,6% |
| `bellman.py:266` koszt rolowania | `(loan_fee+2·fee)` | ok. 1,4% | S02 |
| `bellman.py:243-245`, `tournament.py:49,212` remis przegrywa | wg rejestracji | wg nazwy | S09 |
| `engine.build_field(hours=6.0)` | okno 6 h | pożyczki żyją do 24 h i dłużej | S16 |
| `ShortDesk.open`, prowizja z `LOAN_FEE` | 0,2% | 0,2% | zgodne |
| T `konfiguracja.przyklad.toml:111-113,9,13` | `min_transakcja_usd=10000`, `max_ltv=0.40`, `opoznienie_startu_min=15`, `zamknij_short_przed_polnoca_min=20` | – | reguły własne, nie platformy; ostatnia powiela błąd polskiej północy |

## 5. Otwarte pytania i hipotezy

### 5.1 Hipotezy (do sprawdzenia)

- **H1, kara za nieopłaconą ratę.** Zadanie „Loan Payments (23:50 UTC)” próbuje pobrać ratę 0,05% długu w monecie z portfela. Gdy monety brak, dolicza 1% (kara). Za tym: kara naliczona od długu po pobraniu resztki 0,000015 ETH (Z03), pożyczka z 8.12 bez wpisu „System” też dostała 1% (portfel bez ETH). Przeciw: brak testu z monetą w portfelu.
- **H2, stałe odsetki 1%/noc.** Zadanie „Loan Interest (00:00 UTC)” dolicza 1% bez względu na portfel (stawka w kodzie różna od etykiety „10%”). Wtedy moneta w portfelu niczego nie zmienia. Rozstrzyga ten sam test co H1.
- **H3, ile nocy.** Pożyczka trzymana kilka nocy płaci 1% za każdą (nikt nie trzymał pożyczki przez więcej niż jedną noc ani przez dokładnie 23:50 UTC więcej niż raz).
- **H4, bezpieczne okno.** Pożyczka otwarta po 00:00 UTC (01:00 PL) i zamknięta przed 23:50 UTC (00:50 PL) nie płaci nic. Zgodne z 2 pożyczkami dziennymi z 9.12 i z pożyczką z 11.12 01:12 PL (jeśli zamknie się przed 23:50 PL, wynik powinien być ×1,0000). Daje do 23 h 40 min ciągłego shorta za koszt tylko jednej wymiany na noc (0,2% + 2 × 0,1% = ok. 0,4%).
- **H5, semantyka limitu kursu.** Możliwości: (a) walidacja porównuje `exchangeRate` z notowaniem z `/rates`, nie z ceną wykonania, stąd wypełnienia gorsze od limitu przy skoku; (b) walidacja jest dwustronna wobec notowania (odrzuca także limit zbyt daleko powyżej), stąd „Invalid exchange rate” przy zatrzymanym kursie; (c) różne źródła dla walidacji i wykonania. Wszystkie zgodne z danymi ZM; żadna niepotwierdzona.
- **H6, źródła cen.** Wykonanie = Coinbase ±0,1%, notowanie `/rates` i wycena = drugie źródło (Polygon?) ze skokami i zatrzymaniami (Z18, Z13, Z14, Z24).
- **H7, wyceny rozłożone.** Wyceny kont liczone osobnymi zadaniami w kolejce, dlatego ranking w oknie miesza dwa znaczniki (Z22). Jeśli końcowy ranking to migawka w trakcie takiej serii, część drużyn ma wartości sprzed ≤10 min.
- **H8, remisy w rankingu końcowym** wg nazwy (jak lista na żywo) albo wg czegoś innego (czas rejestracji).

### 5.2 Co da się sprawdzić z zapisanych logów (robi to ktoś inny, ja tylko wskazuję)

| ID | Co sprawdzić | Gdzie | Czego oczekiwać |
|---|---|---|---|
| L1 | Pożyczka z 11.12 01:12:50 PL, wiersz REPAY po zamknięciu (≤23:52 PL) | `trades.csv` | Iloraz 1,0000; potwierdza H4 (nie rozstrzyga H1 vs H2) |
| L2 | Czy wartość naszej drużyny w rankingu skacze o −1% w okolicach 22:50–23:10Z (9→10.12) | `ranking_history.jsonl`, nasz `id` | Brak skoku (ranking nie odejmuje długu), potwierdza Z07 |
| L3 | Spadek wartości naszej drużyny przy otwarciu pożyczki (7.12 23:26Z, 9.12 12:09Z, 14:48Z i 23:10Z, 11.12 00:12Z; to godziny pożyczek nr 1–5 z załącznika A w UTC), po korekcie ruchu ceny | j.w. + `trades.csv` | ok. −(0,2% prowizji + 0,1% opłaty sprzedaży) × wartość pożyczki ≈ −0,3%; test Z01–Z02 w warunkach konkursu |
| L4 | Powtórzyć test kolejności remisów po końcu rundy i w finale; porównać z oficjalną tabelą końcową | `ranking_history.jsonl` | alfabetycznie wg nazwy, jeśli H8 prawdziwa |
| L5 | Znaczniki po 22:59:59Z 11.12: czy powstają kolejne (23:00Z, 23:10Z…), czy ranking zamarza; wartość ostatniego znacznika kontra tabela końcowa | j.w. | rozstrzyga, kiedy jest „wycena końcowa” (P3) |
| L6 | Pierwszy znacznik finału (13.12 23:00Z czy 14.12 00:00Z) i czy wszystkie wartości skaczą do `"1000000"` | j.w. (po 14.12) | rozstrzyga strefę czasu rund (P4) i reset kont |
| L7 | Kolejność aktualizacji kont w obrębie znacznika: czy te same drużyny aktualizują się pierwsze | j.w. (zapisy z tym samym `createdAt`) | potwierdza lub obala H7, szacuje rozrzut czasu wycen |
| L8 | Nieregularne znaczniki 8.12 14:20–15:20Z i 9.12 09:00Z: awaria platformy czy przerwa rejestratora | `ranking_history.jsonl` + logi bota (nie czytałem) | czy wartości po przerwie „skaczą” |
| L9 | Pełne odpowiedzi transakcji i pożyczek (m.in. `sourceWalletBalance`, `comment`): `append_trade_log` ucina `detail` do 300 znaków (`executor.py:138`) | `trades.csv` | w logu ich nie ma; trzeba historii konta w aplikacji (do zapisania przez użytkownika) |
| L10 | Błędy HTTP (429, 5xx, „Invalid exchange rate”) | konsola bota albo inny log (nie ma ich w `logs\`, o których wiem) | w `logs\` ich nie ma |

### 5.3 Pytania do organizatorów (kanał: Discord konkursu)

1. Jakie są naprawdę warunki pożyczki: 0,05%/dzień, 10%/dzień czy 1%/noc? O której godzinie i w jakiej strefie czasu działają zadania „Loan Payments (23:50)” i „Loan Interest (00:00)”?
2. Czy +1% doliczone do długu jest karą za nieopłaconą ratę (czy wystarczy moneta w portfelu), czy stałymi odsetkami? Czy dolicza się co noc?
3. Który znacznik wyceny jest końcowy dla rundy (23:50 czy 23:59:59)? Czy ranking końcowy odejmuje dług, po jakiej cenie i z narosłymi odsetkami?
4. W jakiej strefie czasu są granice rund (start 14.12 00:00, koniec 18.12 23:59)? Czy finał resetuje konta do 1 mln i zamyka pożyczki?
5. Jak rozstrzygane są remisy w rankingu końcowym?
6. Jak działa `exchangeRate` (kiedy odrzuca, dlaczego wypełnienia bywają gorsze od limitu)? Z jakiego źródła pochodzi kurs wykonania, a z jakiego `/rates` i wycena? Skąd skoki +1% i zatrzymane kursy?
7. Limity zapytań, czas życia ciasteczka, czy drugie logowanie kończy pierwszą sesję?
8. Czy minimum zlecenia ($5, 1e-5 BTC, 1e-4 ETH) jest sprawdzane po stronie serwera? Jaka jest dokładna reguła maksymalnej pożyczki („50% LTV”)?
9. Czy trasy `/api/*` i `/ui/api/*` są równoważne? Czy nazwa pola ilości docelowej to `amountToDestWallet` czy `amountToDestinationWallet`?
10. Czy admin może zamrozić ranking i kiedy planowana jest konserwacja (`/ui/api/status`)?

### 5.4 Eksperymenty, które wymagają zgody użytkownika (nie wykonywałem)

- **Okno bez wpływu na wynik (do potwierdzenia, czy konta są wtedy w stanie próbnym):** 12–13.12, między rundami. Test dwóch nocy pożyczką ok. $15 (np. 0,01 ETH): noc A z monetą w portfelu ≥ 0,06% długu przez 23:50 UTC (00:50 PL), noc B bez monety. Wynik: iloraz `amount` po nocy rozstrzyga H1 kontra H2.
- **Zagrożenie dla bota zespołu:** bot czyta pożyczki przez `active_loan` i uzna cudzą pożyczkę testową za swojego shorta. Test tylko przy zatrzymanym handlu albo w oknie praktycznym; konto jest wspólne, a bot Milana nie może przestać działać.
- Test semantyki `exchangeRate` w praktyce: transakcja z limitem celowo powyżej i poniżej bieżącego kursu (kwoty ≥ $5). Podobne zastrzeżenie (konto wspólne).
- Test kroków zaokrągleń i pola ilości docelowej na kilku małych transakcjach.

## Załącznik A. Pożyczki bota zespołu z `trades.csv` (czas polski)

| # | Otwarta | Zamknięta | Aktywna o 00:50 PL (23:50 UTC)? | `amount` przy otwarciu (ETH) | Dług przy spłacie (ETH) | Iloraz |
|---|---|---|---|---|---|---|
| 1 | 8.12 00:26:47 | 8.12 16:22:38 | tak | 343,3185 | 346,751685 | 1,0100 (dokładnie) |
| 2 | 9.12 13:09:16 | 9.12 15:48:26 | nie | 349,8497 | 349,8497 | 1,0000 |
| 3 | 9.12 15:48:30 | 9.12 23:40:45 | nie | 626,1317 | 626,1317 | 1,0000 |
| 4 | 10.12 00:10:53 | 10.12 23:40:52 | tak | 631,5108 | 637,82589285 (pole `amount` 637,82590785, `paidAmount` 0,000015 przed spłatą) | 1,0100 od długu po odjęciu 0,000015 |
| 5 | 11.12 01:12:50 | w momencie analizy otwarta | nie (otwarta po zadaniach) | 670,9487 | – | oczekiwane 1,0000 przy zamknięciu przed 23:50 PL |

Żadna pożyczka nie była otwarta o 00:00 czasu polskiego, więc nie wiadomo, czy coś pobiera się o tej porze. Pożyczki 1 i 4 przeszły przez 23:50 i 00:00 UTC, pożyczki 2 i 3 nie.

## Załącznik B. Wypełnienia w konkursie (16 kawałków z kosztem wobec Coinbase)

Kupno (6): 0,078; 0,087; 0,100; 0,100; 0,100; 0,119%. Sprzedaż (10): 0,094; 0,100; 0,100; 0,100; 0,100; 0,119; 0,120; 0,127; 0,136; 0,136%. Minimum 0,078%, mediana 0,100%, maksimum 0,136%. Żadne wypełnienie nie przekroczyło progu 0,5% „bad fill” (`executor.py:214`). Pozostałe zlecenia nie mają zapisanego kosztu (brak referencji lub brak pola).
