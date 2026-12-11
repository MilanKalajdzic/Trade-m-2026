# Kopia robocza bota zespołu: nasze usprawnienia

Kopia repozytorium Milana (`..\Monte-Carlo-Casino`), założona 11.12.2026 na prośbę użytkownika, żeby wprowadzać
tu usprawnienia bez ruszania kodu, który gra na koncie zespołu.

- Gałąź `main` to kod Milana z chwili kopii (commit `0c7c3ce`, ten sam, który gra od 7.12 22:06). Nasze zmiany idą
  na gałąź `usprawnienia`; `git diff main` pokazuje wszystko, co zmieniliśmy.
- `origin` to lokalny folder `..\Monte-Carlo-Casino` (tylko pobieranie; wysyłanie zablokowane adresem `BRAK_PUSHA`).
  Nowe wersje Milana: najpierw użytkownik robi `pull` w jego folderze, potem tu `git fetch origin` i scalenie
  `origin/main` do `usprawnienia`. Commity i push robi IWiszejko.
- Własne `.venv` (Python 3.13, `requirements.txt`). Testy: `.venv\Scripts\python.exe -m pytest -q`
  (11.12.2026: 275 przeszło).

## Zasady bezpieczeństwa

- **Bot zespołu nie może przestać działać.** Ta kopia niczego w nim nie zmienia; jego procesu, folderu, `.env`,
  `logs\` i pliku `STOP` nie ruszamy.
- **Bez handlu z tej kopii.** Konto zespołu jest wspólne, więc dwa boty naraz to podwójne zlecenia. W kopii nie ma
  `.env` (celowo: bez danych logowania nic nie wyśle). Uruchomienie z `--live` tylko na wyraźną decyzję
  użytkownika i tylko zamiast bota zespołu, nie obok niego.
- Bez logowania na platformę z kopii (drugie logowanie mogłoby zerwać sesję bota). Analizy offline: zapisane logi
  `..\Monte-Carlo-Casino\logs\` (tylko odczyt), publiczne ceny Coinbase, testy jednostkowe.
- Nowa blokada albo automatyczne zamykanie startuje w trybie obserwacji (tylko zapis decyzji); tryb wykonawczy
  włącza użytkownik po przejrzeniu zapisów.

## Lista usprawnień (kandydaci, stan 11.12.2026)

Z analizy rundy eliminacyjnej:

1. **Korekta pożyczek rywali z całej rundy. ZROBIONE 11.12** (`engine.build_field`, `exposure.correct_loans`):
   pożyczki wykrywane z zapisanej historii od startu rundy, ekspozycje nadal z 6 h; drużyna widziana pierwszy raz
   powyżej 1,35 mln ma dług od nadwyżki; resztka długu po spłacie (< 5%) zerowana; starsze ceny ze świec 5-min.
   Sprawdzenie na logu eliminacji (11.12 08:40 UTC): drużyn powyżej 1,35 mln 10 → 0, 20. miejsce
   1 015 801 → 1 002 101. Uwaga na finał: rejestrator (`watch` albo `record`) musi działać od startu rundy.
2. **Odsetki od pożyczki przez noc. ZROBIONE 11.12** (`config`, `shorts.next_loan_charge`, `chase`, `bellman`,
   `engine.midnights_between`): z historii konta i kodu aplikacji (lokalne pliki robocze, poza repozytorium):
   serwer robi zadania w UTC, „Loan Payments (23:50)” (pobiera monetę z portfela na poczet długu) i
   „Loan Interest (00:00)” (dopisuje do długu 1% kwoty pożyczki), czyli 00:50 i 01:00 czasu polskiego. Strona
   pisze 0,05%/dzień, panel admina 10%/dzień, pomiar: 1%. Bot zamykał o 23:52 i otwierał o 00:10, więc płacił i
   koszt zamknięcia z otwarciem, i 1%. Teraz: zamknięcie o 00:30, otwarcie po 01:10, ostatnia noc rundy jak
   dawniej 23:52, `LOAN_DAILY_INTEREST` = 1%. Hipoteza „ETH w portfelu chroni przed karą” upada: 1% to zwykłe
   odsetki zadania o 00:00 UTC (pożyczka z 8.12 miała 0 ETH w portfelu i dostała dokładnie 1%, z 10.12 miała
   resztkę 0,000015 ETH, którą zadanie spłat zabrało o 00:50:39, i też dostała 1%).
3. **Koszt transakcji w modelu. ZROBIONE 11.12:** `FEE` = 0,1% (jeden kierunek). Pomiar na 25 wypełnieniach
   (7,8 mln USD): średnio 0,095% od Coinbase, spread platformy dokładnie 0,1% w każdą stronę, bez wpływu wielkości
   zlecenia do ok. 1 mln (dzielenie na kawałki nic nie daje). Dawne 0,2% to koszt pętli kup+sprzedaj, więc model
   liczył każdą zmianę pozycji podwójnie. Limity zleceń (`min_rate`), kwota odkupu przed spłatą i gotówka planowana
   ze sprzedaży zostają na zapasie 0,2% (`config.ORDER_FEE`), bo w szybkiej minucie wypełnienie kosztowało 0,35%.
   Uwaga: `TRADEM_FEE` w `.env` nadpisuje wartość domyślną (wzór `.env.example` ma ją zakomentowaną).
4. **Uzgadnianie wartości z platformą.** Wartość z linii bota porównywać co godzinę z rankingiem platformy
   i alarmować przy różnicy (lekcja RITC: log zawyżył wynik o 33%; u nas nieznana kara 1%).
   **Częściowo ZROBIONE 11.12:** `watch` (Bellman) zgłasza raz na zmianę, gdy platforma dopisze coś do otwartej
   pożyczki (`Loan.added` = kwota pożyczki − wypłata z transakcji „Loan disbursement”; `bot._check_loan_growth`).
   Przy okazji: błąd odczytu pożyczek nie oznacza już „brak długu” (wcześniej bot zakładał zero i widział short
   jako gotówkę); `load_account` bierze wtedy ostatni udany odczyt.
   **Reszta ZROBIONA 11.12** (`bot._check_value_gap`): przy każdym przeplanowaniu (co 15 min) bot porównuje swoją
   wartość z wartością platformy (nasz wiersz rankingu minus otwarta pożyczka po bieżącej cenie, bo ranking długu
   nie odejmuje). Dwa razy z rzędu różnica ponad 1% w tę samą stronę: alarm na Discord (najwyżej co 6 h). Zapis
   co godzinę w `logs\value_gap.jsonl`. Próg 1%, bo ranking bywa sprzed 10 min, a short 0,97 rusza się z ETH.
   Przez 20 min po naszym zleceniu porównanie się nie liczy (ranking pokazuje jeszcze starą pozycję).

Z przeglądu RITC (`studia\RITC\LEKCJE_2027.md`, case 2 `TRYB_BEZPIECZNY.md`):

5. Wyłącznik straty kalibrowany na katastrofę, nie na szum; reakcja łagodna (ograniczenie), bo wyłączony bot to
   prawie ostatnie miejsce. **ZROBIONE 11.12** (`guards.TradeBreaker`, `bot._LoopGuards`): po każdym zleceniu
   bot liczy wartość przed i po. Zlecenie „złe” to strata ponad 1% wartości ponad oczekiwany koszt (0,3% obrotu).
   Wyłącznik działa przy jednym złym zleceniu ponad 3%, przy dwóch złych w 24 h albo przy 5 zmianach pozycji
   w 2 h (rozchwiany plan). Reakcja: przez godzinę bez nowego ryzyka; zmniejszanie pozycji i nocne zamknięcie
   zostają. Nowe ryzyko to większa pozycja albo zmiana znaku (long → short bierze nową pożyczkę; `bot._adds_risk`,
   tak samo dla 5-minutowej przerwy po błędzie).
6. Ten sam błąd 3 razy: wyłączenie modułu; najwyżej 5 restartów na godzinę; blokada drugiej instancji.
   **ZROBIONE 11.12** (`tradem\guards.py`):
   - ten sam błąd (bez liczb w treści) w 3 osobnych próbach w 30 min: 2 h bez nowego ryzyka. Próby oddziela
     udany obieg (odczyt konta), więc awaria API przez kilka obiegów to jedna próba. Celowe odmowy (plik `STOP`,
     budżet dzienny, wstrzymanie przy skoku ceny) się nie liczą (`guards.DELIBERATE`);
   - `logs\starts.jsonl` liczy starty `watch --auto --live`; szósty w godzinie nie czeka (bot uśpiony nie
     zamknąłby shorta przed nocnymi odsetkami), tylko daje alarm i do końca okna wstrzymuje nowe ryzyko;
   - `logs\bot.lock` to blokada pliku przez system (zwalnia się sama, gdy proces padnie): druga kopia
     `watch --auto --live` z tego samego folderu nie startuje.

   Przy 429 klient już wcześniej czekał według `Retry-After` (najwyżej 4 razy).
7. Wykrywanie zamrożonej ceny z API. **ZROBIONE 11.12:** `client.rate_snapshot` czyta z `/rates` także czas
   (`lastTrade.t`) i giełdę (`lastTrade.x`) ostatniej transakcji. `PriceGuard` zgłasza kurs, którego ostatnia
   transakcja ma ponad 120 s (pomiar 11.12: zwykle poniżej 3 s), a w trybie wykonawczym wstrzymuje zlecenie jak
   przy skoku ceny. Wiek liczy się od najmniejszego wieku widzianego w tym procesie, więc zegar komputera
   przestawiony o kilka minut nie robi z każdego kursu „zamrożonego”; pierwszy kurs po starcie nie może więc
   wyglądać na zamrożony.

**Tryb obserwacji i wykonawczy (punkty 5-7).** Domyślnie wszystkie te zabezpieczenia tylko zapisują decyzję
w `logs\guards.jsonl`, piszą na konsolę i wysyłają jeden alarm na Discord („observation only, nothing blocked”).
Niczego nie blokują. Tryb wykonawczy włącza użytkownik po przejrzeniu zapisów: `watch ... --guards enforce` albo
`TRADEM_GUARDS=enforce` w `.env`. W trybie wykonawczym:
- wyłącznik i powtarzające się błędy wstrzymują tylko zwiększanie pozycji (np. gotówka → short), a zmniejszanie
  i zamykanie zostają;
- limit restartów wstrzymuje nowe ryzyko do końca godzinnego okna (bez czekania ze startem);
- druga kopia kończy się kodem 2;
- zamrożony kurs wstrzymuje zlecenie najwyżej na 180 s, jak przy skoku ceny.

Wyłącznik i błędy działają tylko w strategii `bellman` (domyślnej). Limit startów i blokada drugiej kopii działają
we wszystkich strategiach `watch`.

Badania offline (`D:\Kariera\trading\rl_turniej\`, `tradem\wyniki\hfd_2026-12-11.md`):

8. Polityka PPO jako pretendent do kontrolera Bellmana: odrzucona (11.12). W symulatorze Bellman wygrywa z PPO
   o 4–10 p.p. (finał) i 5–10 p.p. (eliminacje); szczegóły `D:\Kariera\trading\rl_turniej\README.md`.
9. Filtr tygodniowego trendu (podwójne wybicie SMA168, wejście +2 SD, wyjście +1 SD) jako opcja na finał.

Z analizy pola w noc 10/11.12 (skrypty lokalne, poza repozytorium):

10. **Korekta pożyczek z całej rundy, nie z 6 h** (ZROBIONE 11.12, punkt 1). `build_field(hours=6)` widzi pożyczki tylko z ostatnich 6 h,
    więc drużyny z shortem sprzed 6 h (Team WNEK, QuantSzpont, T=M itd., ok. 2 mln w rankingu) liczy jako
    rywali na 2 mln. 11.12 o 01:00 bot widział nas na 22. miejscu, a po korekcie z całego logu byliśmy 17.–21.
    Do zmiany: korekta z `logs\ranking_history.jsonl` od startu rundy, dług sprzed logu z ceny ETH na starcie,
    resztki po spłacie (poniżej 5% pożyczki) zerowane.
11. **Siatka solvera zakotwiczona na 1 mln. ZROBIONE 11.12:** `bellman.solve(..., wall=value)` w `watch` i w
    backteście (`BellmanPolicy(anchor_on_value=True)`, stara siatka: `anchor_on_value=False`, w lidze polityka
    `A3`). Test: przy 1 000 108 $ stara siatka grała (0,5 ETH), nowa trzyma gotówkę (szansa 100%). Liga (285 rund,
    pary): nowa − stara = −0,7 ± 0,9 p.p. na polu `real0` i na `elim`, czyli bez istotnej różnicy; w finale próg
    podium leży daleko nad 1 mln (`analizy_finalu\DZIENNIK.md`, sekcja 7).
    Przy `dx` = 0,1% wartość 1 000 108 $ wpada w punkt 1 000 000,
    czyli w remis z bezczynnymi drużynami, liczony jako przegrana. Solver zaniża wtedy gotówkę i pod koniec rundy
    gra niepotrzebnie (symulacja: start polityki po 20 h dawał 49% zamiast 61%). Do zmiany: `wall` = nasza
    wartość albo dokładna ocena końcowa progu.
    Symulacja 11.12 01:00 (P top 20 na polu poprawionym): bot od razu 63–64%, bot od rana 60–61%, STOP do końca
    35–57%, bot z poprawkami 10–11 66–70%.

## Z przeglądu API i logów (11.12.2026)

Notatki w `analizy_api\`: `aplikacja_webowa.md` (kod aplikacji webowej: zadania serwera, oprocentowanie, opłaty),
`katalog_api.md` (endpointy, zachowania, sprzeczności z kodem, pytania do organizatorów), `anomalie.md` (pomiary
na logach eliminacji). Bez identyfikatorów kont.

Zrobione 11.12 (poza punktami 1-3):

12. **Wycena w rankingu = Coinbase ok. 60 s po `createdAt`, razy 0,999** (272 wyceny, odchylenie 0,026%).
    `build_field` bierze ceny z `createdAt` + `VALUATION_LAG_S`; model Bellmana liczy long trzymany do końca rundy
    po 0,999 (`VALUATION_HAIRCUT`), czyli tak jak sprzedaż.
13. **Dług rywala z kosztami i odsetkami** (`correct_loans`): monety = skok / (1 − 0,3%) / cena, +1% za każde
    00:00 UTC. Sprawdzenie na nas (11.12 08:41 UTC): prawdziwa wartość 998 205, szacunek z rankingu 1 000 132
    (wcześniej 1 003 105). Od 11.12 korekta łapie też małe pożyczki i spłaty (skok > 2% przy wartości stojącej
    przed i po, czyli w USD): KNFO1 był liczony jako +9,3%, naprawdę ok. 0%. Także druga pożyczka dobrana do
    reszty limitu (po skoku wartość rusza się o mniej niż 0,2%): TrenchGoys +27,0% → +15,6%.
14. **Skoki wyceny rzadkie:** `VALUATION_SPIKE_P` 0,15 → 0,0025 (5.12: 2 z 11; 7-11.12: 0 z 272 naszych,
    0,24% z 3734 wycen siedmiu drużyn krypto, głównie 8.12 14:40-15:10).
15. **Remisy:** ranking na żywo porządkuje równe wartości alfabetycznie po nazwie (380 z 380 znaczników), nie wg
    rejestracji; kod i tak liczy remis jako przegraną (poprawione komentarze).

Kandydaci:

16. **Cena rynkowa bez Coinbase. ZROBIONE 11.12:** `market.MarketReference` bierze Coinbase, a gdy nie odpowiada,
    Kraken (sprawdzone 11.12: różnica 0,003%). Używają go kontrola ceny (`bot._guard`) i wycena konta
    (`bot._market_price`). Gdy nie ma żadnej ceny, `PriceGuard` pisze i wysyła na Discord „no market price … has no
    price check” i w trybie obserwacji puszcza zlecenie jak dawniej; flaga `--block-without-price` (tryb
    wykonawczy, włącza użytkownik) wstrzymuje je jak przy skoku ceny. Powód: `exchangeRate` platformy nie chroni
    (kupno wypełniło się 1,1% gorzej niż limit).
17. **Pełny log. ZROBIONE 11.12:** każdy wiersz `trades.csv` trafia też do `logs\trades_full.jsonl` z całą odpowiedzią
    platformy (CSV ucina ją do 300 znaków) i z ostatnią kontrolą ceny (kurs platformy, rynek, odchylenie, źródło).
    Stan pożyczki (`amount`, `paid`, wypłata, dopisane odsetki, `updatedAt`) przy każdej zmianie idzie do
    `logs\loans.jsonl` (tylko `watch` z Bellmanem).
18. **Alarm luki w wycenach. ZROBIONE 11.12:** pętla `watch` co minutę sprawdza najnowszy znacznik wyceny platformy
    (`RankingRecorder.platform_stamp`); po 12 min bez nowego pisze i wysyła alarm raz, a po powrocie wycen drugi
    komunikat. Alarm włącza się też, gdy to my nie możemy odczytać rankingu (wtedy pole też się starzeje).
19. **Odkup przed spłatą bez nadwyżki:** bot kupuje ok. 1-2 ETH za dużo i sprzedaje resztę osobno (ok. 6 USD i
    2 zlecenia na zamknięcie). Do rozważenia `amountToDestinationWallet` (aplikacja webowa wysyła tę nazwę, README
    podaje `amountToDestWallet`).
    **ZROBIONE 11.12, domyślnie wyłączone:** flaga `--exact-buyback` (`client.create_transaction_to_dest`,
    `ShortDesk._buy_exact`). Bot najpierw kupuje dokładnie brakujące monety, a gdy platforma odrzuci zlecenie,
    kupuje jak dawniej (z zapasem i dokupieniem). Gdy odpowiedź nie wróci (np. przekroczony czas), bot najpierw
    czyta saldo, bo zlecenie mogło przejść; bez odczytu salda przerywa, zamiast kupić drugi raz. Nie było
    sprawdzane na platformie. Przed włączeniem trzeba je sprawdzić małym shortem; to zlecenie, więc decyduje
    użytkownik.
20. `checks.implied_prices` i porównania z Coinbase nadal biorą cenę z `createdAt` i bez mnożnika 0,999
    (stałe odchylenie −0,10%). **ZROBIONE 11.12:** `implied_prices(..., lag_s, haircut)` liczy cenę rynkową
    z `createdAt` + 60 s i dzieli przez 0,999 (`valuationcheck`).

Pytania do organizatorów (szczegóły: `analizy_api\katalog_api.md`, 5.3): czy ranking końcowy odejmuje dług i po
jakiej cenie; który znacznik wyceny jest końcowy (koniec eliminacji 22:59:59 UTC, znacznik 23:00 wycenia 20-140 s
później); jakie oprocentowanie obowiązuje (strona 0,05%/dzień, panel admina 10%, pomiar 1%); jak rozstrzyga się
remisy; w jakiej strefie czasowej są godziny rundy finału.

21. **Sprzedaż i kupno zależnie od giełdy ostatniej transakcji. ZROBIONE 11.12** (`PriceGuard._prefer_venue`,
    flaga `--venue-wait`, **domyślnie 0, czyli wyłączone**, bo nie było próbowane na żywo; np. `--venue-wait 15`).
    Kurs platformy to ostatnia transakcja ze strumienia Polygon
    (`lastTrade.x`: 1 = jak Coinbase, 23 = jak Kraken, 2 = stale ok. +0,09%, 6). Gdy cena jest uczciwa:
    - kupno przy kursie ponad +0,05% nad rynkiem czeka do 15 s (sprawdzenie co 1 s) na tańszą transakcję;
    - sprzedaż czeka do 15 s na droższą (od +0,05%).

    Po 15 s zlecenie idzie i tak, chyba że w tym czasie cena odskoczyła od rynku: wtedy czeka jak przy każdym
    skoku. Sprzedaż czeka prawie zawsze pełne 15 s, bo x=2 to tylko 6–9% transakcji, a wypełnienie zależy od
    transakcji w chwili wykonania, więc zysk jest niepewny. Dotyczy każdego kawałka zlecenia (do 100 tys. USD), więc duże przełączenie może
    potrwać do ok. 2,5 min dłużej. Zapytania co 1 s: tyle samo, co pomiar z 11.12 (1800 próbek, 0 błędów). Giełda
    i czas czekania trafiają do `trades_full.jsonl` (`guard.venue`, `guard.venue_wait_s`). Pomiar:
    `analizy_finalu\DZIENNIK.md`, sekcja 5.

## Zmiany pod finał (11.12.2026, po odwołaniu eliminacji)

22. **Czy konta wyzerowano na start finału** (`engine.round_start`, `bot._round_start_info`). Regulamin mówi
    o starcie finału od 1 mln, ale eliminacje odwołano i wszyscy grają w finale, więc salda mogą przejść dalej
    (z otwartymi pożyczkami). Bot patrzy w zapisanej historii na drużyny, które tuż przed startem nie stały na
    1 mln (bezczynne stoją tam zawsze, więc nic nie mówią):
    - co najmniej połowa z nich widziana w pierwszych 40 min dokładnie na 1 mln: zerowanie;
    - najwyżej 10% i co najmniej 25 min zapisanej rundy: kont nie wyzerowano;
    - inaczej: jeszcze nie wiadomo, bot sprawdza przy kolejnym planie.

    Pierwsze kopie wyceny są niepełne (przegląd: w pierwszej kopii nowa wycena ma medianowo 26% drużyn), dlatego
    odpowiedź „nie” czeka 25 min. Ręcznie: `TRADEM_ROUND_RESET=yes` albo `no` w `.env` (np. po odpowiedzi
    organizatorów). Wynik bot pisze raz na konsolę, do `logs\round_start.jsonl` i na Discord. Gdy kont nie
    wyzerowano:
    - pożyczki rywali śledzi od startu eliminacji (`build_field(loan_since=...)`), bo te z eliminacji są otwarte;
    - drużyna bezczynna to ta, która stoi na swojej wartości sprzed startu finału, a nie na 1 mln.

    Gdy po 45 min nadal nie wiadomo (np. bot nie zapisywał rankingu przed startem), bot pisze to raz i liczy pole
    jak po zerowaniu. Sprawdzenie na logu eliminacji (9.12 00:00, 10.12 00:00 i 00:12, 11.12 00:00, czyli bez
    zerowania): za każdym razem 0% drużyn na 1 mln, „nie wyzerowane”.
    Warunek: historia rankingu (`logs\ranking_history.jsonl`) z eliminacji musi być w folderze, z którego gra bot.
    Cel Bellmana to miejsce, nie zysk, więc nie zależy od wartości startowej. Wiadomości o statusie
    i strategia `lockin` nadal liczą zysk od 1 mln.
23. **Pole na finał: 67 drużyn** w `league --round final` i `backtest --round final` (wcześniej 20).

## Testy pod finał (11.12.2026)

Dziennik eksperymentów: `analizy_finalu\DZIENNIK.md` (kalibracja pola na eliminacjach, cel top 3 kontra 1.,
long z dźwignią, profile rywali, ETH kontra BTC, źródło zysków TrenchGoys). Skrót: pola z backtestu zaniżają
próg podium ok. 4 razy; na polu z profili prawdziwych drużyn szansa na podium to 4–8%; ETH zostaje lepszy od BTC;
long z dźwignią i model rywali z dryfem z eliminacji nie dają pewnej poprawy, więc kod bota bez zmian.

## Niezależny przegląd zmian (11.12.2026)

Sześć uwag, wszystkie poprawione (testy w `tests\test_guards.py` i `tests\test_final_prep.py`):

1. Start finału rozstrzygany z niepełnej pierwszej kopii wyceny i zapamiętany na całą rundę. Teraz rozstrzyga
   inne kryterium, opisane w punkcie 22.
2. Dokładny odkup: przekroczony czas po wykonanym zleceniu dawał podwójny odkup (ok. 1 mln USD longa). Teraz bot
   najpierw czyta saldo.
3. Licznik błędów liczył jedną awarię jako trzy i liczył celowe odmowy (`STOP`). Teraz liczy osobne próby.
4. „Bez nowego ryzyka” przepuszczało odwrócenie long → short. Teraz zmiana znaku też jest nowym ryzykiem.
5. Limit restartów usypiał bota nawet przed nocnym zamknięciem shorta, bez alarmu. Teraz wstrzymuje tylko nowe
   ryzyko, z alarmem, i liczy tylko starty live.
6. Po czekaniu na giełdę zlecenie mogło pójść w skok ceny. Teraz przechodzi ponowną kontrolę.

Przy okazji `--venue-wait` jest domyślnie wyłączone, a wiek kursu nie zależy od zegara komputera.

Czego nie dało się sprawdzić offline:
- kiedy i jak platforma zeruje konta;
- jak traktuje `amountToDestinationWallet`;
- realny zysk z czekania na giełdę;
- częstość błędów API;
- blokada pliku w folderze synchronizowanym Syncthingiem.
