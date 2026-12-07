"""Competition constants.

Values marked ASSUMPTION come from the platform's web app code or from our reading of
the rules, not from an official spec. Confirm them on the organizers' Discord.
"""
import math
import os
from datetime import datetime, timedelta, timezone


def load_dotenv(path: str = ".env") -> None:
    """Read KEY=VALUE lines from a .env file in the current folder. Real environment variables win."""
    if not os.path.exists(path):
        return
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.split(" #")[0].strip().strip('"').strip("'"))


load_dotenv()   # so settings like TRADEM_FEE below see the .env file

BASE_URL = "https://platform.tradem.online"

# Public Firebase web key. It is published in the official client-api README on GitHub
# and in the platform's own web app, so it is not a secret.
FIREBASE_API_KEY = "AIzaSyBOEvN4OzAePlFp1fSRKWJlioA9r2WPZHw"

# The web app shows 0.25% per trade; live tests (Dec 5) measured about 0.1% for normal fills.
# 0.2% leaves a margin for rare spike fills. Override with TRADEM_FEE in .env.
FEE = float(os.environ.get("TRADEM_FEE", "0.002"))
MIN_TRADE_USD = 5.0           # web app constant MIN_TRANSACTION_USD
# Coin amounts are rounded down to these steps by the platform (web app currency config).
STEP_DECIMALS = {"BTC": 5, "ETH": 4}
MIN_COIN = {"BTC": 1e-5, "ETH": 1e-4}


def floor_coin(coin: str, amount: float) -> float:
    """Round a coin amount down to the platform's step (BTC 0.00001, ETH 0.0001)."""
    k = 10 ** STEP_DECIMALS[coin]
    return math.floor(amount * k + 1e-9) / k


def ceil_coin(coin: str, amount: float) -> float:
    k = 10 ** STEP_DECIMALS[coin]
    return math.ceil(amount * k - 1e-9) / k


START_VALUE = 1_000_000.0
# The web app shows a 2% loan fee; live tests (Dec 5) measured about 0.2% of the loan value,
# taken from USD when the loan is opened (4 large loans cost about $1,850 each).
LOAN_FEE = float(os.environ.get("TRADEM_LOAN_FEE", "0.002"))
LOAN_DAILY_INTEREST = 0.10    # ASSUMPTION: 10% per day, charged at 00:00 (admin panel text)
VALUATION_INTERVAL_MIN = 10   # the platform snapshots every portfolio every 10 minutes
# Live check (Dec 5): 2 of 11 valuations used a price about 0.7% above the market (platform spikes).
VALUATION_SPIKE_P = 0.15      # chance, per coin, that a valuation catches a spike
VALUATION_SPIKE_SIZE = 0.007  # how much higher the coin is valued then

COINS = ("BTC", "ETH")

# ASSUMPTION: round times are Polish time (CET, UTC+1). The rules give no time zone.
CET = timezone(timedelta(hours=1))

ROUNDS = {
    "elimination": {
        "start": datetime(2026, 12, 7, 0, 0, tzinfo=CET),
        "end": datetime(2026, 12, 11, 23, 59, 59, tzinfo=CET),
        "target_rank": 20,   # top 20 go to the finals
        "goal_rank": 20,     # qualifying is all that matters here (the finals restart at $1M)
        "lock_gain": 0.0025, # lock in just above $1M: best chance of the top 20 in the backtests
    },
    "final": {
        "start": datetime(2026, 12, 14, 0, 0, tzinfo=CET),
        "end": datetime(2026, 12, 18, 23, 59, 59, tzinfo=CET),
        "target_rank": 3,    # top 3 win
        "goal_rank": 1,      # what the Bellman controller plays for: only 1st place counts
        "lock_gain": 0.04,   # aim higher: +4% gave the best chance of 1st place in the backtests
    },
}
