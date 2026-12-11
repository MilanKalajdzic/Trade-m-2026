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

# Cost of one trade (one direction). The web app's order form shows "Fee 0.10%"; 25 fills in the
# eliminations (7.8M USD) cost 0.095% against Coinbase on average, the same for 84k and 970k orders
# (the platform's spread is exactly 0.1% each way). 0.2% was the cost of a round trip, so it made
# every switch look twice as expensive. Override with TRADEM_FEE in .env.
FEE = float(os.environ.get("TRADEM_FEE", "0.001"))
# Allowance for order limits (exchangeRate) and for the cash a sell is planned to bring: kept at
# the old 0.2%, because one fill in a fast minute cost 0.35% and a too-tight plan fails to fill.
ORDER_FEE = max(FEE, 0.002)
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
# Loan interest, measured from the account's loans and transactions (Dec 7-11): 1% of the loan amount
# per night, added to the debt (the web app says 0.05%/day, its admin panel 10%/day). The server runs
# its loan jobs in UTC: "Loan Payments (23:50)" takes coins from the wallet toward the debt and
# "Loan Interest (00:00)" adds the interest, i.e. 00:50 and 01:00 Polish time. A loan opened at
# 00:10 Polish time and repaid at 23:40 still paid 1%, so these are not Polish-time jobs.
LOAN_DAILY_INTEREST = 0.01
LOAN_CHARGE_UTC = (23, 50)    # start of the nightly loan jobs (hour, minute in UTC); interest at 00:00 UTC
LOAN_CHARGE_WINDOW_MIN = 10.0  # minutes from the start of the jobs to the interest charge
VALUATION_INTERVAL_MIN = 10   # the platform snapshots every portfolio every 10 minutes
# A valuation prices coins at Coinbase about 60 s after the snapshot's createdAt, times 0.999 (the
# platform's 0.1% spread: liquidation value). Measured on 272 of our valuations (Dec 7-11): median
# -0.101%, spread 0.026%. Each team is valued at its own moment, 20-140 s after the stamp.
VALUATION_LAG_S = 60.0
VALUATION_HAIRCUT = 0.001
# Dec 5 (one session): 2 of 11 valuations about 0.7% above the market. Dec 7-11: 0 of 272 of ours above
# +0.12%, and 0.24% of 3,734 valuations of seven crypto-heavy teams above +0.7% (mostly Dec 8 14:40-15:10).
VALUATION_SPIKE_P = 0.0025    # chance, per coin, that a valuation catches a spike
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
