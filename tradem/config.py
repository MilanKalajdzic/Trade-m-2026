"""Competition constants.

Values marked ASSUMPTION come from the platform's web app code or from our reading of
the rules, not from an official spec. Confirm them on the organizers' Discord.
"""
from datetime import datetime, timedelta, timezone

BASE_URL = "https://platform.tradem.online"

# Public Firebase web key. It is published in the official client-api README on GitHub
# and in the platform's own web app, so it is not a secret.
FIREBASE_API_KEY = "AIzaSyBOEvN4OzAePlFp1fSRKWJlioA9r2WPZHw"

FEE = 0.0025                  # 0.25% per trade (web app: "Instant execution, 0.25% fee")
MIN_TRADE_USD = 5.0           # web app constant MIN_TRANSACTION_USD
START_VALUE = 1_000_000.0
LOAN_FEE = 0.02               # 2% provision fee, paid in USD when a loan is disbursed
LOAN_DAILY_INTEREST = 0.10    # ASSUMPTION: 10% per day, charged at 00:00 (admin panel text)
VALUATION_INTERVAL_MIN = 10   # the platform snapshots every portfolio every 10 minutes

COINS = ("BTC", "ETH")

# ASSUMPTION: round times are Polish time (CET, UTC+1). The rules give no time zone.
CET = timezone(timedelta(hours=1))

ROUNDS = {
    "elimination": {
        "start": datetime(2026, 12, 7, 0, 0, tzinfo=CET),
        "end": datetime(2026, 12, 11, 23, 59, 59, tzinfo=CET),
        "target_rank": 20,   # top 20 go to the finals
    },
    "final": {
        "start": datetime(2026, 12, 14, 0, 0, tzinfo=CET),
        "end": datetime(2026, 12, 18, 23, 59, 59, tzinfo=CET),
        "target_rank": 3,    # top 3 win
    },
}
