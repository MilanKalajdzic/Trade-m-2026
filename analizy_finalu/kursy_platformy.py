"""Pomiar kursu platformy Trade'm wobec rynku: TYLKO zapytania GET, żadnych zleceń ani pożyczek.

Cel: sprawdzić, czy kurs platformy (`/ui/api/rates`, migawka Polygon: lastTrade.p = ostatnia transakcja
z dowolnej giełdy, pole x = numer giełdy) odchyla się od Coinbase i Kraken, jak często, o ile, w którą stronę
i z której giełdy. Do tego historia świec 1-min platformy (Polygon) z eliminacji 7–11.12 do porównania
z zyskami drużyn.

Uruchamiać z folderu bota zespołu (tam jest .env z danymi logowania; skrypt go nie wypisuje):
  cd D:\\Kariera\\trading\\Monte-Carlo-Casino
  D:\\Kariera\\trading\\Monte-Carlo-Casino-usprawnienia\\.venv\\Scripts\\python.exe -X utf8 <ten plik> [minuty]
Jedno logowanie. Historia: 10 zapytań. Próbki: 1 zapytanie na sekundę na zmianę BTC/ETH przez [minuty]
(domyślnie 30). Zatrzymuje się przy pierwszym błędzie HTTP 429 albo 5xx.
Wyniki: folder kursy obok skryptu (bez identyfikatorów konta).
"""
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

sys.path.insert(0, r"D:\Kariera\trading\Monte-Carlo-Casino-usprawnienia")
from tradem import engine  # noqa: E402  (config czyta .env z bieżącego folderu)

WYJSCIE = Path(__file__).parent / "kursy"
OD = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)
DO = datetime(2026, 12, 11, 13, 0, tzinfo=timezone.utc)
CB = "https://api.exchange.coinbase.com/products/{}-USD/ticker"
KR = "https://api.kraken.com/0/public/Ticker?pair={}"
KR_PARY = {"BTC": "XXBTZUSD", "ETH": "XETHZUSD"}


class Stop(Exception):
    pass


def platforma(client, params):
    try:
        return client.request("GET", "/ui/api/rates", params=params)
    except Stop:
        raise
    except Exception as exc:
        status = exc.args[1] if len(exc.args) > 1 else None
        if status == 429 or (isinstance(status, int) and status >= 500):
            raise Stop(f"HTTP {status}")
        return {"BLAD": str(exc)[:300]}


def bez_powtorek(*_a, **_k):
    """Klient czeka i powtarza po 429 i 5xx; tu każde takie czekanie kończy pomiar."""
    raise Stop("platforma odpowiedziała 429 albo 5xx")


def rynek(sesja, coin):
    out = {}
    try:
        out["cb"] = float(sesja.get(CB.format(coin), timeout=3).json()["price"])
    except Exception:
        out["cb"] = None
    try:
        r = sesja.get(KR.format(KR_PARY[coin]), timeout=3).json()["result"]
        out["kr"] = float(next(iter(r.values()))["c"][0])
    except Exception:
        out["kr"] = None
    return out


def main():
    minuty = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0
    WYJSCIE.mkdir(parents=True, exist_ok=True)
    client = engine.make_client()
    client.login()
    client.min_interval = 0.0          # odstępy pilnuje pętla niżej (1 zapytanie na sekundę)
    client._sleep = bez_powtorek
    sesja = requests.Session()
    try:
        for coin in ("BTC", "ETH"):
            t = OD
            while t < DO:
                t1 = min(t + timedelta(days=1), DO)
                time.sleep(0.5)
                dane = platforma(client, {"currencyId": coin, "type": "history", "from": int(t.timestamp() * 1000),
                                          "to": int(t1.timestamp() * 1000), "multiplier": 1, "timespan": "minute"})
                (WYJSCIE / f"historia_{coin}_{t:%m%d}.json").write_text(json.dumps(dane), encoding="utf-8")
                print(f"historia {coin} {t:%d.%m}: {len(json.dumps(dane))} znaków")
                t = t1
        koniec = time.time() + minuty * 60
        n = 0
        with open(WYJSCIE / f"probki_{datetime.now(timezone.utc):%m%d_%H%M}.jsonl", "w", encoding="utf-8") as f:
            while time.time() < koniec:
                coin = ("BTC", "ETH")[n % 2]
                t_przed = time.time()
                d = platforma(client, {"currencyId": coin, "type": "current"})
                t_po = time.time()
                tick = (d.get("rates") or {}).get("ticker") or {} if isinstance(d, dict) else {}
                lt = tick.get("lastTrade") or {}
                wiersz = {"t": (t_przed + t_po) / 2, "coin": coin, "p": lt.get("p"), "x": lt.get("x"), "s": lt.get("s"),
                          "t_trade": lt.get("t"), "min_c": (tick.get("min") or {}).get("c"),
                          "day_c": (tick.get("day") or {}).get("c"), **rynek(sesja, coin)}
                if "BLAD" in d:
                    wiersz["blad"] = d["BLAD"]
                f.write(json.dumps(wiersz) + "\n")
                n += 1
                if n % 120 == 0:
                    f.flush()
                    print(f"{n} próbek")
                time.sleep(max(0.0, 1.0 - (time.time() - t_przed)))
    except Stop as exc:
        print(f"STOP: {exc}")
    print("koniec")


if __name__ == "__main__":
    main()
