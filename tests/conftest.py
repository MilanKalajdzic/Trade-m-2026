"""Pin the costs the tests assume, whatever the local .env file says.

pytest loads this before the test modules, and tradem.config only fills in settings that are
not already set, so these values win over a .env with, for example, TRADEM_FEE=0.0020.
"""
import os

os.environ["TRADEM_FEE"] = "0.0025"
os.environ["TRADEM_LOAN_FEE"] = "0.02"

import pytest


@pytest.fixture(autouse=True)
def _fresh_loan_cache():
    """engine keeps the last successful loan read per account (a failed read must not look like
    no debt). Tests share account ids, so start every test without it."""
    from tradem import engine
    engine._LAST_LOANS.clear()
    yield
    engine._LAST_LOANS.clear()
