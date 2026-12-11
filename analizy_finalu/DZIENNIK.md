# Finał Trade'm (14–18.12.2026): testy pod szansę na top 3

Dziennik eksperymentów (od 11.12.2026). Skrypty, dane i wyniki leżą obok (`hourly_1460d.npz`: godzinowe ceny
Coinbase BTC i ETH z 4 lat, `wyniki\*.jsonl`: rundy ligi, `liga.py raport` je podsumowuje). Skrypty: `liga.py` (liga na historycznych rundach, pole symulowane),
`kalibracja.py` (próg 1./3./10. miejsca w polu wobec ruchu ETH), `profil_druzyn.py` (profil każdej drużyny
z eliminacji), `skoki.py` i `cykl.py` (skoki wartości drużyn wobec cen Coinbase). Tylko offline: log rankingu
bota zespołu (odczyt), publiczne ceny Coinbase; nic nie handluje i nie loguje się na platformę.

Stan wyjściowy bota na finał: `config.ROUNDS["final"]["goal_rank"] = 1` (Bellman gra o 1. miejsce,
`docs\STRATEGY.md`: „only 1st place counts for us”), menu pozycji ETH `[-0,97; -0,5; 0; 0,5; 1]`.
Wcześniejsze testy (`docs\RESEARCH.md`) zakładały finał 20 drużyn; po anulowaniu eliminacji w finale grają
wszystkie zarejestrowane (w eliminacjach 67, w tym 17 bez żadnej transakcji).

## 1. Kalibracja pola (11.12)

**Hipoteza:** pola z backtestu (`IDLE/FIELD/COMPETITIVE/SHORTING_MIX`) oddają rozrzut wyników prawdziwego pola.
**Wynik:** w eliminacjach ETH stał w miejscu (+0,5% od 7.12 00:00 do 11.12 08:00 UTC, zmienność 3,8%/dzień),
a prawdziwy ranking (z odjętymi pożyczkami) miał 1. +27,0%, 3. +9,9%, 10. +3,1%. Pola z backtestu przy podobnym
ruchu ETH (118 rund historycznych): 1. +3,4–3,7%, 3. +2,4–2,8%, 10. +1,1–1,4%. Pole z „flipperami” (losowa pełna
pozycja co 3–12 h): 1. +5,3%, 3. +3,1% (koszty częstych zmian zjadają wynik).
Pole z profili prawdziwych drużyn (każdy rywal = profil jednej drużyny z eliminacji: zmienność/ETH, beta
z losowym znakiem, połowa nadwyżki zwrotu z eliminacji jako dryf): 1. +22,0%, 3. +9,7%, 10. +2,6%.
**Wniosek:** pola z backtestu zaniżają próg podium mniej więcej czterokrotnie. Prawdziwa czołówka nie zależy
od tego, gdzie ETH skończy. Dalsze testy na polu z profili (`--mix real`).

## 2. Profil drużyn z eliminacji (11.12)

48 z 67 drużyn handlowało; zmienność wartości względem ETH: mediana 0,72, kwartyle 0,42–1,07, 20 drużyn ≥ 0,8,
7 drużyn ≥ 1,2. Wiele drużyn z wysoką zmiennością ma niską korelację z ETH (zmieniają kierunek).

**Anomalie (do decyzji użytkownika, nie do testowania zleceniami bez zgody):**
- TrenchGoys (+27%): dwa cykle pożyczki. 8.12 08:00–16:20 UTC wartość rosła stale o 5–17 tys. co 10 min
  (+132 tys. w 8 h na ok. 2 mln), także gdy ETH spadał. 9.12 08:00–08:50 UTC: przy płaskim ETH (1431–1442)
  +89 tys. w jednym odstępie, spłata kosztowała 11,5 tys. mniej niż pożyczka; netto +96 tys. (+8,2%) w 50 min.
  Ruch rynku tego nie wyjaśnia. Możliwe przyczyny: sprzedaż w skoki kursu platformy (5.12: +1% przez kilka
  sekund w 11–15% próbek; nasze kupno wypełniło się 1,1% gorzej niż limit, więc wypełnienia po kursie skoku
  się zdarzają), opóźniony kurs albo błąd rozliczenia pożyczki.
- GBAH: wartość rośnie przy 91% odczytów (agent od logów, `analizy_api\anomalie.md`).
- KNFO1, TheJengar i inni: pożyczki mniejsze niż 25% portfela; korekta ich nie widziała (KNFO1 liczony jako +9,3%,
  naprawdę ok. 0%). **Poprawione 11.12** w `exposure.correct_loans` (skok przy wartości stojącej przed i po).

## 3. Cel Bellmana i menu pozycji (11.12, w toku)

**Hipoteza A:** cel „top 3” (`goal_rank = 3`) daje wyraźnie większą szansę na podium niż cel „1. miejsce”.
**Hipoteza B:** long z dźwignią (pożyczka BTC 0,97 sprzedana, ETH 1,97) podnosi szansę na podium.
**Hipoteza C:** Bellman, który zna profile rywali z eliminacji (zmienność własną i dryf), nie zamyka pozycji
za wcześnie i ma większą szansę na podium niż obecny model rywali (wagi razy ruch rynku).
Wyniki: sekcja 4.

## 4. Wyniki (11.12, 285 rund historycznych co 120 h z 4 lat, 66–69 rywali + my)

Szansa na podium (P(top 3)) i na 1. miejsce; różnice w parach (te same rundy i pola) ± jeden błąd standardowy.

Pola z backtestu (za łagodne, sekcja 1):

| Pole | B1 (cel 1.) | B3 (cel top 3) | L3 (B3 + long z dźwignią) |
|---|---|---|---|
| podobne do eliminacji (`elim`) | 30,9% / 26,0% | **33,0%** / 22,5% | 22,5% / 14,0% |
| z shortami (`shorting`) | 24,9% / 17,9% | **28,4%** / 15,8% | 22,8% / 13,0% |

B3 − B1: +2,1 ± 2,2 i +3,5 ± 2,7 p.p. podium, kosztem 2–3,5 p.p. szansy na 1. miejsce. L3 − B3: −10,5 ± 3,8
i −5,6 ± 3,4 p.p. (pola `default`, `competitive` przerwane po 82–83 rundach, ten sam obraz).
**Wniosek B:** long z dźwignią odrzucony (droga pożyczka BTC co noc, a Bellman widzi go jako czysty ETH).

Pole z profili prawdziwych drużyn (`real`, rywale z dryfem = połowa nadwyżki z eliminacji):

| Wariant | P(top 3) | P(1.) | śr. zwrot | transakcje |
|---|---|---|---|---|
| B1 | 4,6% | 0,0% | −1,16% | 1,5 |
| B3 | 3,9% | 0,0% | −0,99% | 2,0 |
| **P3** (B3 + profile rywali: zmienność własna i dryf z eliminacji) | **6,7%** | 0,7% | −0,27% | 1,2 |
| Q3 (B3 + sama zmienność własna) | 4,6% | 1,1% | −0,85% | 1,6 |
| cały czas long ETH | 5,6% | 0,4% | +0,18% | 1 |
| cały czas short ETH | 0,0% | 0,0% | −2,60% | 1 |
| pełna pozycja za trendem 72 h | 3,5% | 0,4% | −1,21% | 1 |

P3 − B3: +2,8 ± 1,7 p.p.; Q3 − B3: +0,7 ± 1,1; B1 − B3: +0,7 ± 1,5.
**Wniosek A:** na realistycznym polu cel 1. czy top 3 nie robi różnicy (w łagodnych polach top 3 lepszy o 2–3 p.p.).
**Wniosek C (wstępny):** profile rywali pomagają, głównie przez dryf (rywale, którzy w eliminacjach zarabiali
stale, podnoszą próg i bot nie zamyka pozycji za wcześnie). Realna szansa na podium bez przewagi rynkowej:
ok. 4–7%.

Bez dryfu rywali (`real0`, nadwyżka z eliminacji uznana za szczęście): B3 8,1%, P3 6,7%, Q3 8,1%, long 6,0%;
P3 − B3: −1,4 ± 1,7 p.p. **Wniosek C:** przewaga P3 zależy od tego, czy rywale powtórzą zyski z eliminacji;
nie wdrażam. Q3 (sama zmienność własna rywali) jest obojętny w obu polach.

## 5. Skąd zysk TrenchGoys i GBAH (11.12)

Decyzja użytkownika: nie zgłaszamy, najpierw ustalamy źródło. Skrypty: `usd_skoki.py`, `przewaga.py`, `latencja.py`.

**Regresja zmian wartości co 10 min na zwroty BTC i ETH (stała = zysk, którego rynek nie tłumaczy):**
TrenchGoys +10,1% (t = 2,2), GBAH +5,1% (t = 1,9; przy stojącym rynku 70 odstępów na plus, 38 na minus),
acc2 +1,5% (t = 3,3, drobne kwoty). Pozostałe drużyny bez istotnej stałej (przy 48 drużynach t ≈ 2 bywa
przypadkiem, więc liczy się wzorzec poniżej, nie samo t).

**Wzorzec TrenchGoys (8.12 08:00–16:20 UTC, pożyczka BTC ok. 0,93 mln otwarta):**
- przy prawie każdym znaczniku wyceny same USD (wartość stoi co do dolara, choć ETH i BTC się ruszają);
- między znacznikami 28 skoków wartości: 26 na plus (+0,06% do +0,81% całej wartości, razem ok. +132 tys.),
  2 na minus (−0,64% i −0,82%, 15:00 i 15:10, w czasie spadku ETH o 1,5%);
- korelacja zysku z ruchem rynku w odstępie ok. 0 (netto ETH −0,06, BTC −0,22, największy ruch 1-min ok. −0,1);
  w aktywnych odstępach rynek nie był bardziej zmienny niż w spokojnych (ścieżka 1-min ETH 0,63% wobec 0,71%);
- przykład 13:50: +0,81% (+16,7 tys.) przy ETH najwyżej +0,13% w ciągu minuty: z rynku nie do wyciągnięcia;
- sama pożyczka to zwykły short BTC: +23,8 tys. przy spadku BTC o 2,5%.
- 9.12 08:00–08:50: pożyczka +1,075 mln, o 08:20 +89 tys. (+4,0% całej wartości) przy ETH +0,13%,
  spłata o 08:50 tańsza o ok. 1,6% od ruchu rynku (BTC i ETH +0,5%).

**Mechanizm (hipoteza, zgodna ze wszystkimi danymi):** kurs platformy to migawka Polygon
(`/ui/api/rates`: `X:ETHUSD`, `lastTrade.p` = cena ostatniej transakcji z dowolnej giełdy w zbiorczym
strumieniu, pole `x` = numer giełdy; w zrzucie z 11.12 transakcja 0,006 ETH z giełdy nr 23). Jedna drobna
transakcja na giełdzie z inną ceną przestawia kurs platformy, a transakcje drużyn wykonują się po tym kursie
(5.12: kupno 1,1% gorzej od limitu w czasie skoku). Skoki +1,0–1,1% w 11–15% próbek co 5 s (5.12) i zatrzymany
kurs +4–6% (Z14) to właśnie takie wydruki. Kto co sekundę czyta `/rates` i porównuje z Coinbase, kupuje po
kursie normalnym i sprzedaje w skoku (albo odwrotnie przy wydruku poniżej rynku): zysk ok. 1% − 2 × 0,1% = 0,8%
na obrocie. Największy zysk TrenchGoys w odstępie (0,81% całej wartości) to dokładnie ta wielkość; +4% z 9.12
pasuje do zatrzymanego kursu. Dwie straty 8.12 o 15:00 i 15:10 pasują do pomyłki przy prawdziwym spadku rynku.
GBAH: część zysku z ekspozycji na rynek (korelacja +0,4), stała dodatnia, ale mniejsza i bez wyraźnego wzorca.

**Pomiar kursu platformy (11.12, 14:34–15:04 UTC, jedno logowanie za zgodą użytkownika, tylko GET):**
skrypty `kursy_platformy.py`, `swiece.py`, `probki.py`, dane w `kursy\`.
- Kurs platformy to `lastTrade.p` ze strumienia Polygon, czyli ostatnia transakcja z jednej z czterech giełd:
  x=1 (71–78% próbek, równa Coinbase), x=23 (10–16%, równa Kraken), x=2 (6–9%, stale +0,09% nad Coinbase,
  najwyżej +0,16%), x=6 (4–5%, ok. Coinbase). Transakcja ma zwykle ułamek sekundy, rozmiar od 0,0001 do 2 ETH.
- 1800 próbek co 1 s: żadnego odchylenia ponad 0,2%, nic w dół. Skoków +1% z 5.12 teraz nie ma.
- Świece 1-min platformy z całych eliminacji (wszystkie giełdy) wobec Coinbase: maksimum minuty wyżej
  o medianę +0,22%, w 20% minut ponad +0,3%, nigdy ponad +0,42%; minimum jak na Coinbase. W eliminacjach też
  ani jednego skoku +0,5% i więcej.
- W odstępach, w których TrenchGoys zarabiali, odchylenia były takie jak w pozostałych (+0,23% wobec +0,24%,
  korelacja zysku z odchyleniem +0,09).

**Wnioski (11.12):**
1. **9.12 +89 tys. to druga pożyczka, nie zysk** (pewność wysoka). Platforma liczy limit łącznie dla obu monet
   (`allowed_value`: dozwolone i wzięte, u nas przy otwartej pożyczce zostało 1,7% wolnego limitu). Pierwsza
   pożyczka TrenchGoys to 91,6% ich wartości (tak samo 8.12), skok o 08:20 to 90,9% pozostałego limitu, czyli
   ta sama proporcja. Wartość stoi potem do końca rundy, więc dług nie został spłacony. Interfejs pisze
   „Max 1 active loan per account”, a platforma najwyraźniej przyjęła drugą. Korekta w kopii łapie to od 11.12
   (`settle` w `correct_loans`, test `test_a_second_loan_on_the_rest_of_the_limit_is_caught`, 246 testów).
   Po poprawce TrenchGoys mają +15,6% zamiast +27,0%; podium eliminacji: +15,6%, +11,7%, +9,9%.
2. **8.12 +132 tys. (26 zysków na 28 odstępów, niezależnych od rynku) nie jest wyjaśnione do końca.** Różnica
   kursu między giełdami w strumieniu daje na jednej transakcji najwyżej ok. 0,42% − 2 × 0,1% = 0,2%, a dziś
   mniej niż koszty. Zysk +0,81% w 10 min wymagałby kilku pełnych obrotów całym portfelem w najlepszych
   chwilach. Dla szybkiego bota to możliwe, ale dane tego nie potwierdzają.
3. **Dla nas:** wykorzystać dziś się tego nie da (premia x=2 ok. 0,09% < koszt obrotu 0,2%). Wykonanie może
   zyskać do 0,1% obrotu: sprzedawać, gdy ostatnia transakcja jest z x=2, kupować, gdy z x=1/x=23. Kandydat 21
   w `USPRAWNIENIA.md`. Druga pożyczka zawyża tylko ranking na żywo; zespół przy pierwszym takim błędzie
   zdecydował „zgłoszony organizatorom, nie wykorzystywać”.

## 6. ETH czy BTC na finał (11.12)

**Hipoteza:** ETH stracił przewagę nad BTC (zmienność ETH/BTC z 7 i 30 dni 1,06, a z 4 lat 1,31; z roku 1,27,
z 90 dni 1,14). **Test:** ten sam Bellman (cel top 3, to samo menu pozycji) grający ETH (E3, wyniki identyczne
z B3, więc kod porównania jest zgodny z botem) albo BTC (C3), 285 rund, dwa pola z profili: rywale z betą ETH
(`real0`) i rywale z betą na BTC i ETH z regresji na obie monety (`real2`; pole w eliminacjach było bardziej
w BTC: średnia beta BTC +0,16, ETH +0,09).

| Pole | E3 (ETH) | C3 (BTC) | E3 − C3 | long ETH | long BTC |
|---|---|---|---|---|---|
| `real0` | 8,1% | 4,2% | +3,9 ± 1,7 | 6,0% | 4,2% |
| `real2` | 4,6% | 2,1% | +2,5 ± 1,2 | 6,7% | 3,9% |

Podział rund wg stosunku zmienności ETH/BTC: przed rundą < 1,15 (jak teraz) E3 − C3 = +3,6 ± 3,1 i +1,2 ± 2,1;
w rundzie < 1,35 remis (−2,2 ± 2,2, 0,0 ± 1,6); w rundzie > 1,35 ETH wyraźnie lepszy (+9,5 ± 3,2, +6,7 ± 2,4).
Na 5 dni |ruch| > 10% zdarza się ETH w 13,7% okien, BTC w 8,2%.
**Wniosek:** ETH zostaje. Przy podobnej zmienności to remis, a gdy ETH rusza mocniej, daje dużo większą szansę
na podium; BTC nie wygrał istotnie w żadnym podziale. Gra ETH dodatkowo odróżnia nas od pola trzymającego BTC.

## 7. Siatka Bellmana zakotwiczona na naszej wartości (11.12)

**Hipoteza:** stara siatka (punkt 1 mln, krok 0,1%) wrzuca wartości 999 500–1 000 500 $ w remis z bezczynnymi
drużynami, liczony jako przegrana; kotwica na naszej wartości (`wall=value`) poprawi decyzje przy 1 mln.
Test jednostkowy to potwierdza: przy 1 000 108 $ stara siatka gra 0,5 ETH, nowa trzyma gotówkę.
**Test w lidze:** ta sama polityka z nową siatką (B) i starą (A, `anchor_on_value=False`), 285 rund, pary.

| Pole | nowa | stara | nowa − stara (P top 3) |
|---|---|---|---|
| `real0`, cel top 3 | 7,7% | 8,4% | −0,7 ± 0,9 |
| `elim`, cel 1. miejsce | 30,2% | 30,9% | −0,7 ± 0,9 |

**Wniosek:** w lidze bez istotnej różnicy (oba pola −0,7 ± 0,9 p.p., razem ok. −0,7 ± 0,6). Próg podium
w finale leży daleko nad 1 mln, więc kotwica prawie nie gra roli. Poprawka zostaje jako zgodność z ideą solvera
(bot na żywo przelicza plan co 15 min, backtest co 24 h), ale nie daje szans na podium. Gdyby zespół wolał
stare zachowanie: `wall=START_VALUE` w `bot._bellman_solve`.
