"""Scheduled macro events that move crypto, and how much extra volatility they add.

FOMC sizes are measured: over 31 FOMC decisions (2023-2026), the 6 hours around the
decision moved BTC with an extra 1.66% standard deviation and ETH 1.78%, on top of normal
volatility (docs/RESEARCH.md). CPI sizes are an estimate (about 60% of FOMC), not measured.
Add finals-week events here when you know them.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .config import CET


@dataclass(frozen=True)
class Event:
    name: str
    time: datetime
    move_btc: float   # extra standard deviation of the move, as a fraction
    move_eth: float


EVENTS = (
    Event("FOMC rate decision", datetime(2026, 12, 9, 20, 0, tzinfo=CET), 0.0166, 0.0178),
    Event("US CPI (November)", datetime(2026, 12, 10, 14, 30, tzinfo=CET), 0.0100, 0.0107),
    # Finals week (Dec 14-18). No FOMC and no CPI in the window. No study measures crypto's reaction to
    # these releases, so the sizes are judgement calls (research report "TradeM 2026 finals strategy"):
    # about half the CPI entry for PPI, retail sales and the ECB/BoE pair (both hikes mostly priced), and
    # CPI-sized for the BoJ (all 70 economists in a Reuters poll expect a hike; yen carry with USD/JPY at
    # 161). The BoJ lands in hours the time-of-day volatility profile treats as quiet; its time is not
    # confirmed. The Dec 18 Deribit weekly expiry is small (ETH about $0.14bn) and left out.
    Event("US PPI (November)", datetime(2026, 12, 15, 14, 30, tzinfo=CET), 0.0047, 0.0050),
    Event("US retail sales (November)", datetime(2026, 12, 16, 14, 30, tzinfo=CET), 0.0047, 0.0050),
    Event("ECB and BoE rate decisions", datetime(2026, 12, 17, 14, 15, tzinfo=CET), 0.0047, 0.0050),
    Event("BoJ rate decision (time unconfirmed)", datetime(2026, 12, 18, 4, 30, tzinfo=CET), 0.0103, 0.0110),
)


def events_between(start: datetime, hours: float, events=EVENTS) -> list[Event]:
    end = start + timedelta(hours=max(hours, 0.0))
    return [e for e in events if start < e.time <= end]


def extra_variance(start: datetime, hours: float, events=EVENTS) -> tuple[float, float]:
    """Extra variance (BTC, ETH) from the events that fall inside the horizon."""
    inside = events_between(start, hours, events)
    return sum(e.move_btc ** 2 for e in inside), sum(e.move_eth ** 2 for e in inside)
