# Aplikacja webowa Trade'm: co mówi kod strony (pobrany 11.12.2026 ok. 13:30, bez logowania)

Źródło: publiczne pliki JS z https://platform.tradem.online (Next.js, build `jHFZ4_uGycPYBk5kisneO`, 43 pliki, 2,3 MB),
w `webapp\js\`. Oficjalne README API (github.com/tradem-competition/tradem-client-api, ostatni commit 5.12.2026)
opisuje stare trasy `/api/...` i nie mówi nic o odsetkach. Do odczytu: `szukaj_js.py <folder> <regex>`.

## Harmonogram zadań serwera (panel administratora, pg-boss)

- Kolejki: `loanInterest`, `loanPayment`, `valuation`, `valuationsSnapshot`.
- Etykiety: „Loan Interest (00:00)”, „Loan Payments (23:50)”, „Valuations (10m)”, „Snapshots (10m)”,
  „Auto: valuations (10m), interest (00:00)”.
- Przycisk „Trigger Loan Interest Now”: „Calculate & apply 10% daily loan interest to all active loans right now”.
- Zadanie spłat: „All Loans Repayment” (`processAllLoans`), odsetki: „All Active Loans” (`applyInterestToAllLoans`).
- Admin może zamrozić ranking („Stop Valuations (Freeze Ranking)”) i zresetować platformę („Reset all valuations,
  transactions, loans, and wallet balances to initial values”).

**Wniosek o czasie:** godziny są w czasie serwera. Pożyczka z 9.12 23:10 UTC (00:10 PL) spłacona 10.12 22:40 UTC
(23:40 PL) nie przeszła ani przez 00:00, ani przez 23:50 czasu polskiego, a dostała 1%. Przeszła natomiast przez
23:50 i 00:00 UTC. Serwer liczy więc w UTC: spłata raty o 00:50 PL (zgadza się z wpisem System „Loan Payoff”
10.12 00:50:39), odsetki o 01:00 PL. Bot Milana zamyka short o 23:52 PL i otwiera o 00:10 PL, czyli płaci koszt
zamknięcia i otwarcia, a karę i tak dostaje.

## Trzy różne stawki odsetek

- Strona pożyczki: „Daily Interest 0.05% / day, Accrued daily”, pulpit: „Facility Amortization 0.05% / day”.
- Panel admina: „10% daily loan interest”.
- Pomiar (10.12): +1% kwoty pożyczki w monecie za noc.

## Pożyczki

- „Provision Fee (0.2%)… Deducted from USD wallet on disbursement” (zgodne z `LOAN_FEE` 0,2%).
- „Collateral Policy: 50% LTV Max, Portfolio equity backed”; limit z `/allowed_value`.
- „Policy: Max 1 active loan per account”.
- „Repayment Terms: Flexible, Payoff anytime · No lockup”.

## Handel (formularz kupna/sprzedaży)

- „Fee · 0.10%” (`fee = 0.001 × kwota`), „Slippage tolerance 0.50% max”.
- Domyślny minimalny kurs w formularzu: kwota/kurs × 0,999.
- Wyświetlany spread 0,02% jest kosmetyczny (bid/ask = kurs ± 0,01%), „hasL2Depth: false”.
- Minimalne zlecenie: `MIN_TRANSACTION_USD` i minimalna ilość monety (`getMinAmountForCurrency`).
- `createTransaction` przyjmuje albo `amountFromSourceWallet`, albo `amountToDestinationWallet` (kwotę docelową).
  Bot używa tylko pierwszego; drugie pozwala kupić dokładną ilość ETH do spłaty pożyczki.
- `getTransactions` ma parametry `from`, `to`, `offset`, `limit`.

## Trasy API używane przez stronę (`/ui/api/...`)

user, user/verifyEmail, auth/login|logout|signUp, wallet, wallet/{id}, wallet/{id}/states, wallet/{id}/valuation,
wallet/{id}/user/{uid}, accounts, accounts/{id}, accounts/{id}/user, accounts/{id}/userConfirm,
accounts/{id}/valuation, accounts/valuation, accounts/{id}/loans (GET z offset/limit/status, POST, PATCH ?loanId=),
accounts/{id}/loans/{coin}/allowed_value, transactions (GET, POST), ranking, ranking/timeline, rates, status.
Trasy administratora (`/ui/api/admin/...`: users, telemetry, rates/reconnect, jobs/trigger, reset,
resend-verification, users/{id}/portfolio) tylko odnotowane: nie wywołujemy ich.
