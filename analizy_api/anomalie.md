# Trade'm: anomalie i dziwactwa platformy widoczne w danych bota (7–11.12.2026)

Dane: `Monte-Carlo-Casino\logs\trades.csv` (34 wiersze: 5 pożyczek, 10 kupien, 15 sprzedazy, 4 splaty), `ranking_history.jsonl` (3800 linii, 536 znaczników `createdAt`, 18:30 UTC 7.12 – 12:00 UTC 11.12) i swiece minutowe Coinbase ETH-USD i BTC-USD (pobrane do `cb_*.json`). Czasy: UTC, chyba ze napisano inaczej (PL = UTC+1). Bez logowania na platforme, bez gita, bez .env. Identyfikatorow kont i portfeli tu nie ma.

## 0. Ograniczenia danych (wazne dla wiarygodnosci)

- `detail` w trades.csv jest obciety do 300 znakow. Dla zleceni w kawalkach (przedrostek „chunk i/6 | fill …”) nie ma `exchangeRate`, a dla zadnego zlecenia nie ma `createdAt` transakcji. Kurs liczylem wiec z `amountToDest / amountFrom` (to samo co `exchangeRate`, sprawdzone na 9 zleceniach z pelnym kursem).
- Wiersze rankingu nie maja czasu odpytania. Znacznik `createdAt` to czas migawki platformy, a wiersze z tym samym znacznikiem to kolejne odpytania bota (co ok. 55–60 s, zapis tylko gdy cos sie zmienilo). Czas wiersza w srodku okna znam z dokladnoscia ok. ±30 s.
- Wszystkie moje transakcje dotycza ETH. BTC nie handlowalismy, wiec o BTC (pozyczki, kursy fill) nic nie wiem.
- Wiele wnioskow o cudzych druzynach to wnioski posrednie (nie widac ich pozycji ani walut pozyczek). Oznaczone pewnoscia.

## 1. Najwazniejsze znaleziska (od najwazniejszego)

| # | Znalezisko | Liczby | Pewnosc | Co zmienic |
|---|---|---|---|---|
| 1 | Ranking wycenia ETH po kursie z ok. +50..60 s po `createdAt` i pomniejszonym o 0,1% (wartosc likwidacyjna). Zrzut nie jest jedna chwila: kazda druzyna jest wyceniana w swoim momencie 20–140 s po znaczniku. | mediana −0,101%, odch. 0,026% (robust) na 272 wycenach; R² regresji ekspozycji druzyn rosnie z 0,58–0,81 (kurs w chwili znacznika) do 0,86–0,95 (kurs +60..120 s) | wysoka (nasze), srednia (cudze) | `exposure.py`/`checks.py`: porownuj z kursem Coinbase w `createdAt + 60 s` (ewentualnie +80 s dla cudzych druzyn) i z mnoznikiem 0,999 |
| 2 | Kurs platformy to kurs Coinbase z odch. ok. 0,07%, bez poslizgu od wielkosci. Spread to dokladnie 0,1% w kazda strone (kupno po P×1,001, sprzedaz po P×0,999). Zlecenie 950 tys. USD kosztuje tyle samo co 84 tys. | 25 fill-i: P/Coinbase srednio +0,013%, odch. 0,067%; koszt wzgledem Coinbase srednio 0,095% | wysoka | `FEE` = 0,001 zamiast 0,002 (0,002 to koszt petli kup+sprzedaj); sprawdzic uzycie w `backtest.py` i `bellman.switch_cost`. Dzielenie na 6 kawalkow nic nie daje (patrz 2.1) |
| 3 | Oplata za pozyczke to dokladnie 0,2% wartosci sprzedazy, pobierana w USD przy otwarciu (widac w skoku wartosci w rankingu). | 5 pozyczek: 1000,43 / 1007,57 / 1897,73 / 1901,12 / 1938,55 USD, razem 7745,40 USD (0,77% kapitalu) | wysoka | `LOAN_FEE` 0,002 jest dobre; koszt otwarcia shorta to 0,2% oplaty + 0,1% spreadu = 0,3% |
| 4 | Odsetki: 1,0000% kwoty nieoplaconej raz na noc, a nocne zadanie „splaty” zabiera monety z portfela na poczet dlugu przed odsetkami. | pozyczka 343,3185 → 346,751685 (+1,0000%); 631,5108 → 637,82590785 = (631,5108 − 0,000015)×1,01 | wysoka | `LOAN_DAILY_INTEREST` = 0,01 (juz jest). Dopisac: podstawa odsetek to kwota minus `paidAmount`; monety w portfelu przy otwartej pozyczce przepadaja na splate o 23:50 UTC |
| 5 | Wartosc przy „samych USD” zmienia sie na 4. miejscu po przecinku, bo w portfelu zostaje pyl ETH (0,000015 → 0,00000715) wyceniany po biezacym kursie. Pyl daje bardzo dokladny odczyt ceny wyceny. | 0,000015 ETH × 1415 USD = 0,0212 USD; zmiana 1e-4 USD na 0,5% ruchu | wysoka | brak strat; `floor_coin` do 4 miejsc zostawia reszte. Mozna wykorzystac do kontroli ceny wyceny |
| 6 | Wartosc `latestBaseCurrencyBalance` jest `null` dla nowych druzyn przez 1–13 odpytan, a jedna druzyna pojawila sie w 1 linii (null) i zniknela. | 28 linii z null, 6 druzyn | wysoka | kod juz lapie TypeError; sprawdz `float(None)` we wszystkich nowych miejscach |
| 7 | Ranking nie odejmuje pozyczek, a nasza `correct_loans` niedoszacowuje dlug o ok. 0,3% przy otwarciu i o 1% za kazda noc. | skok 499 215 USD / kurs 1457,4 = 342,5 ETH wobec 343,3185 ETH (−0,23%); po nocy 346,75 ETH | wysoka | w `correct_loans` dodaj 0,3% do dlugu i +1% po 23:50 UTC (zamiast stalego dlugu w ETH) |
| 8 | 8.12 miedzy 14:20 a 15:10 UTC wyceny druzyn byly przeterminowane i nieregularne: brakuje znacznikow 14:30 i 14:50, sa znaczniki poza siatka (14:58:14, 15:10:51), a wiele druzyn zmienilo wartosc jednoczesnie w jednej linii. To jedyny okres z duzym bledem wyceny w 535 znacznikach. | mediana bledu kursu implikowanego z 7 druzyn: +0,70, +0,95, −0,65, −0,62% przy czterech kolejnych znacznikach | srednia (czesc luk moze byc przerwa naszego rejestratora, ale znaczniki poza siatka pochodza z platformy) | alert na luke znacznikow >12 min; nie podejmowac decyzji progowych na wycenie z takiego okresu |
| 9 | Zalozenie o skokach wyceny +0,7% z prawdopodobienstwem 15% nie ma potwierdzenia: w 272 naszych wycenach 0 skokow ponad +0,12% mediany, w 3734 wycenach 7 druzyn krypto 0,24% przypadkow >+0,7% (glownie okres z p. 8 i zlecenia druzyn). | patrz 3.2 | wysoka dla okresu 7–11.12 | `VALUATION_SPIKE_P` do ok. 0,005 albo 0 |
| 10 | Na koniec danych 17 druzyn ma dokladnie 1 000 000 (miejsca 25–41), posortowane alfabetycznie po nazwie. Gotowka na 1 000 000 nie daje miejsca w top 20. | 17–28 druzyn w calej probie | wysoka | `tie_order` juz to sprawdza (A–Z po nazwie) |

## 2. Koszt transakcji (pytanie 1)

### 2.1 Wyniki

Metoda: kurs efektywny = `amountToDest/amountFrom` (SELL) albo `amountFrom/amountToDest` (BUY). Cena odniesienia = swieca minutowa Coinbase, interpolowana otwarcie→zamkniecie po sekundach (czas wiersza minus 0,4 s). Koszt BUY = kurs/ref − 1, SELL = 1 − kurs/ref. Dalej koszt wzgledem „ceny platformy” P (wyliczanej z kursu fill-a jako P = kurs/1,001 dla BUY i kurs/0,999 dla SELL; dla 5 pelnych zlecen P jest liczba z 2 miejscami, np. 1458,46, co potwierdza wzor).

| Zbior | n | srednia | mediana | min | max |
|---|---|---|---|---|---|
| BUY wzgledem Coinbase | 10 | +0,111% | +0,086% | +0,056% | +0,345% |
| SELL wzgledem Coinbase | 15 | +0,085% | +0,114% | −0,051% | +0,153% |
| wszystkie | 25 | +0,095% | +0,099% | | |
| pojedyncze zlecenia 0,5–0,97 mln USD (bez minuty szybkiego rynku) | 8 | +0,069% | | | |
| zlecenia ≤100 tys. USD (w tym kawalki po 84 tys.) | 16 | +0,093% | | | |
| P platformy wobec Coinbase | 25 | +0,013% (odch. 0,067%) | −0,014% | −0,053% | +0,245% |

- Razem 7,80 mln USD obrotu; koszt wzgledem Coinbase ok. 7 084 USD (0,091%); sam spread 0,1% to 7 799 USD.
- Kolumna „cost vs market” bota (16 wpisow, tylko zlecenia z przedrostkiem „fill”): srednio +0,107%, typowo dokladnie +0,100%, a odchylenia 0,078–0,153% to ruch ceny platformy miedzy odczytem a wykonaniem (cena platformy zmienia sie co ok. 4–5 s: 4 kolejne kawalki o 00:15:01–03 mialy P = 1431,21, potem 1431,81). Referencja bota to wiec cena platformy, nie Coinbase.
- Zalozenie `FEE` = 0,2%: jest 2× wyzsze od kosztu jednego kierunku (0,1%) i rowne kosztowi petli kup+sprzedaj. `FEE` wchodzi do `backtest.py` (`FEE*turnover*v` i `(LOAN_FEE + 2*FEE)*short_usd` przy otwarciu shorta) oraz do `switch_cost` w `bellman.py`, wiec zawyza koszt kazdej zmiany pozycji o 0,1% i wypycha progi blokady zysku w gore. Na krotkim shorcie realny koszt otwarcia i zamkniecia to 0,2% oplaty pozyczki + 0,1% (sprzedaz) + 0,1% (kupno), czyli 0,4%, a model liczy 0,2% + 2×0,2% = 0,6%.
- Najgorszy fill: 9.12 14:48:25 BUY 533 908 USD po P = 1518,70 wobec Coinbase ok. 1515,0 (+0,245% ponad P Coinbase; razem +0,345%), minuta o rozpietosci 0,43% (1513,4–1520,0). Nadwyzka nad 0,1% to ok. 1 300 USD. Dwie sekundy pozniej SELL poszedl po P = 1517,07–1517,33 (+0,13..0,15% ponad Coinbase), czyli to chwilowe odchylenie ceny platformy w szybkim rynku, a nie poslizg od wielkosci.
- Dzielenie na kawalki nie obniza kosztu: 6 kawalkow po 84 tys. USD kosztowalo +0,08..+0,12%, pojedyncze zlecenia 0,5–0,97 mln +0,03..+0,13% (poza ww. szybka minuta). Zero wplywu wielkosci na cene w badanym zakresie (do ok. 1 mln USD). Pewnosc wysoka dla zakresu <1 mln USD.

### 2.2 Zaokraglenia

- Kupno: ETH przyznawane z zaokragleniem do 4 miejsc. Roznica (przyznano − dokladnie): +0,0000283, −0,0000918, −0,0000210, −0,0000214 ETH (+0,04, −0,14, −0,03, −0,03 USD). Zaokraglenie raz idzie w gore, raz w dol, wiec to nie jest czyste obcinanie. Pewnosc srednia (4 obserwacje).
- Sprzedaz: USD przyznane obciete do centow (−0,0006 … −0,009 USD).
- Skutek: reszta ETH ponizej kroku 0,0001 zostaje w portfelu (pyl, p. 3.1 i znalezisko 5).

## 3. Wycena druzyny (pytanie 3)

### 3.1 Metoda

W okresach, gdy nie mielismy ETH poza pylem (0,000015 ETH, a po 10.12 0,00000715 ETH), wartosc w rankingu = USD + pyl × cena. Gotowke odtworzylem z logu transakcji co do centa (np. 1 008 406,79 / 1 008 777,64 / 1 511 556,62 / 1 926 740,46 / 980 944,61 / 1 929 601,93 / 1 000 107,83 / 1 967 444,53 USD; kazda zgadza sie z lancuchem BUY/SELL + 0,2% oplat). Pyl potwierdzilem regresja zmian wartosci na zmiany kursu Coinbase (wspolczynnik 1,52e-5 w okresie 8.12 i 7,0e-6 po 11.12, zgodne z lancuchem; w okresach posrednich 1,2e-5, bo szum czasu oslabia nachylenie). Cene wyceny = (wartosc − gotowka)/pyl, z rozdzielczoscia ok. 1e-5 USD. Dodatkowo okres 8.12 23:52 – 9.12 00:15 (352,85 ETH) jako niezalezny test.

### 3.2 Wynik

- Cena wyceny = kurs Coinbase z chwili `createdAt` + ok. 50–60 s, razy 0,999. Skan opoznienia: odch. (robust) 0,073% przy +0 s, 0,018–0,026% przy +50..60 s, 0,054% przy +90 s. Mediana odchylenia −0,1014%.
- Zatem wycena = cena platformy × (1 − 0,1%): wartosc likwidacyjna po spreadzie. Skutek natychmiastowy: kupno ETH za 504 203 USD (8.12 23:52) obnizylo nasza wartosc w rankingu o 936,92 USD (−0,186%), czyli otwarcie pozycji kosztuje w rankingu ok. 0,2% od razu, a zamkniecie zwraca ok. 0,1%.
- Wycena aktualizuje sie raz na znacznik, nie ciagle: w oknie 10 min nasza wartosc (przy pyle) jest stala, zmienia sie tylko w 1. lub 2. linii okna (pierwsza linia pokazuje jeszcze poprzednia wycene).
- Okres 4 dni, 272 grupy (znaczniki z pylem lub ETH w portfelu): 265 wynikow w ±0,12% od mediany, 2 prawdziwe odstepstwa: 9.12 10:20 (−0,16% ponizej mediany) i 10.12 23:00 (−0,22%). Pozostalych 5 to artefakty na granicach miedzy transakcjami a zrzutem (zle przypisana gotowka), nie ceny.
- Skoki +0,7%: brak. Naszych: 0/272 powyzej +0,12% mediany. Siedem druzyn o mocnej ekspozycji (R² > 0,85): 3734 wycen, reszta (jako % ekspozycji) powyzej +0,4% w 0,37%, powyzej +0,7% w 0,24% przypadkow, glownie w oknie 8.12 14:40–15:10 i przy transakcjach tych druzyn. Pewnosc wysoka, ale dotyczy tylko 7–11.12 (5.12 mierzono inaczej).
- „Przeterminowane ceny”: poza oknem 8.12 14:20–15:10 zero (kazda kolejna wycena zmienia nasza wartosc). W tym oknie: brak znacznikow 14:30 i 14:50, znacznik 14:58:14 (przesuniety), 15:00:12 (118 s po poprzednim), 15:10:51; liczba teamow, ktore nie zmienily wartosci przy znaczniku, wynosila 5–7 z 12.
- Moment wyceny zalezy od druzyny: najlepsze opoznienie wzgledem znacznika: 20 s (QuantBaret), 60 (WislaKrakow, Giełda ziemniaczana), 80 (Challenge, Rob), 100 (FMU), 120 (FCKBTCQuantFund). Przesuniecie 0→optimum zmienia R²: WislaKrakow 0,75→0,95, FMU 0,58→0,90, Challenge 0,65→0,90, Giełda 0,68→0,88, Rob 0,63→0,87, QuantBaret 0,81→0,86. W jednym oknie 10 min miedzy 1. a 2. linia zmienia wartosc srednio 8,9 druzyn (mediana 12), miedzy 3. a 4. srednio 5,7 (kolejka wycen trwa kilka minut).

### 3.3 Znaczenie dla bota

1. `exposure.parse_timeline`/`checks.implied_prices`/`compare_with_market` biora cene w chwili `createdAt`. Zmiana na `createdAt + 60 s` (nasza druzyna) albo +80 s (typowa cudza) poprawia dopasowanie, a w estymacji ekspozycji znaczaco zmniejsza szum.
2. Porownanie ceny wyceny z Coinbase uwzglednic mnoznik 0,999, bo bez niego „odchylenie” to stale −0,10%.
3. `spiked_intervals` i `VALUATION_SPIKE_*`: dane tego nie potwierdzaja.
4. Przy porownywaniu ze soba druzyn w jednym zrzucie pamietac, ze pierwsza linia po znaczniku to jeszcze poprzednie wartosci wiekszosci druzyn; ostatnia linia okna to wartosci ustalone (to juz robi `parse_timeline`, bo wiersze z tym samym czasem nadpisuja sie).

## 4. Pozyczki (pytanie 2)

| # | Otwarcie (UTC) | ETH | Wplyw ze sprzedazy | Oplata z rankingu | Oplata/wplyw | Splata | Kwota splaty |
|---|---|---|---|---|---|---|---|
| 1 | 7.12 23:26:45 | 343,3185 | 500 215,58 | 1 000,43 | 0,2000% | 8.12 15:22 (przez noc) | 346,751685 (+1,0000%) |
| 2 | 9.12 12:09:16 | 349,8497 | 503 786,55 | 1 007,57 | 0,2000% | 9.12 14:48 (ten sam dzien) | 349,8497 (0%) |
| 3 | 9.12 14:48:30 | 626,1317 | 948 935,73 | 1 897,73 | 0,19998% | 9.12 22:40 (ten sam dzien) | 626,1317 (0%) |
| 4 | 9.12 23:10:53 | 631,5108 | 950 558,44 | 1 901,12 | 0,2000% | 10.12 22:40 (przez noc) | 637,82590785 |
| 5 | 11.12 00:12:49 | 670,9487 | 969 275,25 | 1 938,55 | 0,2000% | otwarta na koniec danych | – |

Metoda oplaty: skok naszej wartosci w rankingu przy otwarciu minus wplyw ze sprzedazy. Przed pozyczka bylismy w samych USD (plus pyl), po niej tez, wiec cena nie wplywa. Dla pozyczki 1: 1 500 386,90 − 1 001 171,75 = 499 215,15 = 500 215,58 − 1 000,43. Zgodne w 5 z 5 przypadkow co do centa. Oplata = 0,2% × ilosc × kurs sprzedazy z chwili otwarcia pozyczki (po spreadzie 0,1%): przy pozyczce 3 cena z chwili otwarcia byla nizsza o 0,0075% niz cena sprzedazy 0,6 s pozniej (szybka minuta), stad 1 897,73 zamiast 1 897,87. Pewnosc wysoka.

Odsetki:
- Dlug rosnie o 1,0000% tylko tam, gdzie pozyczka przeszla przez noc (2 z 2), a w 3 pozyczkach z jednego dnia nie rosnie wcale. Kwota dlugu rosnie w polu `amount`, `paidAmount` zostaje.
- Okno czasu zdarzenia: dla naszych pozyczek wynika z danych, ze zadanie biegnie miedzy 23:26:45 a 12:09:16 UTC nastepnego dnia, a 23:00 UTC (00:00 PL) jest wykluczone (pozyczka 4 otwarta o 23:10 UTC wzrosla). Dokladniej pokazuje to pyl: 9.12 w znaczniku 23:50:04 pierwsza linia ma jeszcze wartosc z pylem (1 929 601,95268729), druga juz dokladnie 1 929 601,93. To zgadza sie z „Loan Payments (23:50)”: zabranie 0,000015 ETH z portfela na poczet dlugu. Kolejnosc (splata z portfela, potem odsetki) wynika z kwoty dlugu (zob. nizej); samego momentu naliczenia odsetek w rankingu nie widac, bo ranking nie odejmuje pozyczek.
- Podstawa odsetek = kwota po splacie z portfela: (631,5108 − 0,000015) × 1,01 = 637,82590785, dokladnie tyle ma API (rozbieznosc z 631,5108 × 1,01 = 637,825908 wynosi 1,5e-7). `paidAmount` to 0,000015, wiec do splaty zostaje 637,82589285, i tyle bot wpisal w kolumnie REPAY (bot odczytal to z listy pozyczek). `PATCH /loans` nie bierze kwoty, wiec kolumna to tylko szacunek bota.
- Wniosek praktyczny: ETH trzymane w portfelu przy otwartej pozyczce ETH jest o 23:50 UTC zabierane na dlug (to samo co zamkniecie czesci shorta, ale bez wyboru momentu i ceny). Przy jednoczesnym „long ETH” i shorcie ETH na noc czesc longa zniknie z portfela. Pewnosc wysoka dla pylu 0,000015 ETH; dla duzych kwot nie sprawdzone u nas (wnioskowanie z cudzych druzyn jest slabe, p. 5.4).
- Ranking po otwarciu jest zawyzony o cala pozyczke (przy pozyczce 5: 1 967 444,54 USD, realnie okolo 1 000 108 plus wynik shorta). `correct_loans` liczy dlug jako (skok wartosci)/cena = 342,5 ETH wobec 343,3185 (−0,23%), bo skok jest po oplacie 0,2% i spreadzie 0,1%. Dlug wzrasta jeszcze o 1% po 23:50, czego funkcja nie uwzglednia.
- Pozyczka 5 (otwarta 11.12 00:12 UTC) przejdzie przez 23:50/00:00 UTC 11.12, czyli po koncu rundy (22:59:59 UTC), wiec odsetki nie wchodza w kapital rundy eliminacyjnej. W finale (14.12 00:00 PL) wchodza.

## 5. Zrzuty rankingu (pytanie 4)

### 5.1 Regularnosc i znaczniki

- 536 roznych `createdAt`, mediana odstepu 600,06 s, 530 z 535 odstepow miedzy 596 a 640 s. Przesuniecie wzgledem pelnych 10 minut ok. 3–12 s, odch. kroku 2,3 s (to czas zapisu migawki, wiec wycena zaczyna sie wczesniej niz znacznik).
- Wyjatki: odstepy 1198 s (14:20→14:40), 1086 s (14:40→14:58:14), 118 s (14:58:14→15:00:12), 20 min (9.12 08:50→09:10), znaczniki poza siatka 14:58:14 i 15:10:51. Brakuje 14:30 i 14:50 (8.12) oraz 09:00 (9.12).
- Wiersze na znacznik: 1–13 (mediana 6; 122 znaczniki maja 4 wiersze, 88 maja 11). Zapis tylko przy zmianie wartosci, wiec spokojne godziny maja 3–5 wierszy, a nie ok. 10.

### 5.2 „Ten sam zrzut zapisany kilka razy” to nieprawda

Wszystkie 3800 wierszy ma inna zawartosc; 3264 par wierszy z tym samym `createdAt` rozni sie. Wyceny druzyn aktualizuja sie w 10-minutowym oknie po kolei: miedzy 1. i 2. linia zmienia sie srednio 8,9 druzyn, miedzy 3. i 4. 5,7. Druzyna GBAH zmienia sie niemal przy kazdym odpytaniu, a acc2 okresowo (patrz 5.5).

### 5.3 Druzyny, braki, wartosci

- 68 identyfikatorow, liczba w linii 62 → 67. Dochodzace druzyny: 5 po starcie (18:40, 20:20, 20:40 ×2, 20:50 7.12) i 1 (13:10 9.12). Wartosc `null` mialo 6 druzyn (1–13 odpytan, razem 28 linii), potem 1 000 000. Jedna z nich pokazala sie w 1 linii (null) i zniknela. Zadna druzyna nie znika i wraca.
- Dwa rozne id o tej samej nazwie („Pieniadze i Samochody”: jedna aktywna, jedna stale 1 000 000). Bot trzyma druzyne po id, wiec bez skutkow; nasze imie szuka dokladnie po nazwie.
- Brak wartosci ujemnych i zerowych. Najnizsza 847 865 (Eigen Capital), najwyzsza 2 356 917 (TrenchGoys, z pozyczka).
- Lista w linii zawsze posortowana malejaco, `null` na koncu; kolejnosc ex aequo stala (3780 par kolejnych linii: 0 zmian), alfabetyczna po nazwie bez wzgledu na wielkosc liter. 17 druzyn ma na koncu danych dokladnie 1 000 000 (miejsca 25–41), w ciagu proby 17–28 (32 druzyny w jakiejs chwili); 16 druzyn nigdy sie nie ruszylo (3800 linii po 1 000 000).
- Brak rownych wartosci poza 1 000 000.
- Dokladnosc zapisu: druzyny w gotowce maja ≤2 miejsca po przecinku, druzyny z krypto 9–10 miejsc (szum float64 rzedu 1e-10).
- Skoki bez wyjasnienia: zaden przypadek przejscia gotowka → gotowka poza pozyczkami (9 przejsc, wszystkie to otwarcie/splata pozyczki albo transakcja). Jedyny maly: QuantSigmaTeam 11.12 11:50 o −0,17 USD (gotowka 1 894 572,92 → 1 894 572,75), tuz przed splata; to koszt jakiegos drobnego kroku, nie anomalia platformy.
- Duze zmiany: do 1 134 836 USD w jednej linii (spłata Alpha Wolves 9.12 23:52 UTC, p. 5.4).

### 5.4 Ślady nocy u innych druzyn

- Zamkniecia pozyczek (spadek wartosci >20% w linii) sa najczesciej tuz przed polnoca UTC: z 25 zamkniec 8 wypadlo miedzy 23:30 a 23:59 UTC, a przy rownomiernym rozkladzie w dobie spodziewane jest 0,5. Wzorzec: Vibers zamyka o ok. 23:40–23:44 i otwiera ponownie o ok. 00:00–00:08 UTC trzy noce z rzedu (8, 9, 10.12); WislaKrakow zamyka ok. 23:51 (9.12), Alpha Wolves ok. 23:52 (9.12), TungTung ok. 23:52 (10.12), T=M ok. 23:53 (7.12). Druzyny zamykaja i otwieraja ponownie, zeby ominac odsetki: kupno 0,1% + oplata pozyczki 0,2% + sprzedaz 0,1% ≈ 0,4% zamiast 1%. Pewnosc wysoka, ze to celowe i ze moment graniczny to okolice 23:50–00:00 UTC.
- Porownanie wielkosci splaty z wielkoscia pozyczki (29 par otwarcie/splata, korekta na zmiane ceny ETH lub BTC i na spread i oplate): pary, ktore przeszly przez 23:50 lub 00:00 UTC, maja iloraz ≈1,006–1,013 (np. T=M 1,0107, nasze 1,0098 i 1,0085, mlode kwantyfikatory 1,0078 jako ETH, QuantSigmaTeam 1,0132), pary bez przejscia przez noc zwykle 0,995–1,005. Czyli widac 1% nocy i nie widac zadnej dodatkowej kary ponad nia. Pewnosc srednia: nie znam waluty pozyczek, 2 z 10 par nocnych nie pasuja (FC Bezrobocie Quant, Eigen Capital przy 2 nocach).
- T=M zamknal pozyczke ok. 23:53 UTC 7.12 (przed 00:00) i splacil okolo +1,07% wiecej niz pozyczyl. To sugeruje, ze odsetki albo splata zabieraja juz o 23:50 (nie dopiero o 00:00). QuantSigmaTeam otworzyl pozyczke ok. 23:54 UTC 10.12 i po zamknieciu o 11:54 UTC zaplacil tez ok. 1%: tu odsetki musialy przyjsc o 00:00. Razem nie umiem tego pogodzic (mozliwe, ze 23:50 nalicza odsetki od pozyczek otwartych przed 23:50, a 00:00 od pozostalych, ale wtedy nasze pozyczki 1 i 4 zaplacilyby 2%, a zaplacily 1%). Pewnosc niska, 1 obserwacja.

### 5.5 GBAH

GBAH (miejsce ok. 12) zmienia wartosc niemal w kazdym odpytaniu, nie tylko przy znaczniku, i 91% zmian jest dodatnich (srednio +27 USD na zmiane, 96,6% dodatnich przy zmianach w srodku okna). Dzien po dniu: +1,28%, +4,16%, +1,84%, −1,70%. To nie jest wycena od znacznika. Ma pozyczki (7:30 +453 tys., 15:30 −430 tys., itd.). Hipotezy: bot handluje co minute albo wartosc jest odswiezana przy kazdym jego zapytaniu do API. Dla nas wniosek ostrozny: tej druzynie nie przypisywac okien 10-minutowych. Pewnosc niska.

## 6. Inne pulapki i uwagi (pytanie 5)

1. Pierwsze odczyty po transakcji pokazuja przejsciowe wartosci rozjechane o kilka groszy do kilkudziesieciu centow (np. 15:22 8.12: 0,01975 zamiast 0,02124 USD wartosci pylu; 10.12 22:40: −0,0234 zamiast +0,0104 USD, potem 1 000 107,8404). Drobne, ale nie opieraj kontroli „wartosc = gotowka” na pierwszej linii po zleceniu. Pewnosc srednia.
2. Przy splacie bot kupuje wiecej ETH, niz trzeba (10.12: kupione 639,7401, splata 637,8259, reszta 1,9142 ETH sprzedana za 2 783,71 USD; podobnie 8.12 1,053 ETH, 9.12 1,35 i 1,88 ETH): nadwyzka kosztuje 0,2% petli, czyli ok. 5,6 USD na zamkniecie, i dodaje 2 zlecenia. Mozna kupowac dlug + zapas na zaokraglenia (ok. 0,0003 ETH). Zapas wynika z zabezpieczenia przed odsetkami, ktorych nie widac w momencie decyzji, wiec to swiadomy koszt; do rozwazenia tylko, gdy `amount − paidAmount` jest znane z API tuz przed zakupem.
3. Wartosc „pylu” zniknela z rankingu po 23:50 (9.12), a wrocila po splacie (10.12 22:40) jako 0,00000715 ETH. Dla bota obojetne, dla analizy: po nocy z otwarta pozyczka ranking pokazuje czysta gotowke.
4. Zrzut rundy: koniec eliminacji to 22:59:59 UTC. Znacznik 23:00:0x UTC (00:00 PL) wycenia druzyny dopiero 20–140 s pozniej, czyli cena wyceny pochodzi z chwili 1–2,5 min po koncu rundy. Nie weryfikowalem, ktory znacznik platforma uzyje do rankingu koncowego; warto zapytac organizatorow, bo to okno kilku decyzji o pozycji na ostatnie minuty.
5. Kurs platformy ma 2 miejsca po przecinku i zmienia sie co ok. 4–5 s. `min_rate` bota byl 0,6–0,7% od ceny (np. 1447,89 przy fill 1457,00), w zadnym z 34 wpisow nie zadzialal (wszystkie `status = ok`; odrzuconych zlecen log moze nie zawierac), wiec margines mozna zawezic do 0,3%, chyba ze chodzi o rzadkie skoki.
6. Log nie ma tego, co potrzeba do kolejnych analiz: pelna odpowiedz API (`detail` obciete do 300 znakow), kurs platformy z chwili zlecenia (`client.rate`), czas odpytania wiersza rankingu, `paidAmount` i `amount` pozyczek (wymagane do sprawdzania odsetek) oraz identyfikator wyceny. Proponuje dopisac je do osobnego pliku (`trades_full.jsonl`), nie zmieniac trades.csv.

## 7. Rekomendacje (kolejnosc wg wartosci)

1. `FEE` z 0,002 na 0,001 (jeden kierunek) lub zostawic 0,002 tylko jako koszt petli; sprawdzic uzycie w `switch_cost`, `plan_open`, `chase`, `lockin`.
2. `VALUATION_SPIKE_P` z 0,15 na ok. 0 (dane z 7–11.12 nie potwierdzaja); `spiked_intervals` zostawic jako detektor okien jak 8.12 14:20–15:10.
3. Czas wyceny: `createdAt + 60 s` w `exposure.py`, `checks.py` i porownaniach z Coinbase, wartosci ×0,999 w porownaniach cen.
4. `correct_loans`: dlug = skok/(0,999×0,998×cena) i +1% po kazdym 23:50 UTC, od momentu otwarcia pozyczki.
5. Logowanie pelnych odpowiedzi i czasu odpytania (p. 6.6).
6. Zdecydowac, czy zostawiac short przez noc, czy zamykac o 23:40 i otwierac po 00:00 UTC: 1% odsetek wobec ok. 0,4% kosztu rolowania plus ryzyko ceny w oknie ok. 20 min.
7. Alert na luke znacznikow >12 min.

## 8. Pliki robocze

Skrypty i dane posrednie sa lokalnie, poza repozytorium (m.in. `g_cost.py` koszty, `i_valuation.py` i `m_price.py` wycena z pylu, `l_within.py`, `s_phase.py` opoznienia druzyn, `ah_interest_others.py` odsetki cudzych druzyn, `cb_ETH-USD.json`, `cb_BTC-USD.json`, `cost.json`, `p_group.json`).
