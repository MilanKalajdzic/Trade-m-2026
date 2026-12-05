"""Pin the costs the tests assume, whatever the local .env file says.

pytest loads this before the test modules, and tradem.config only fills in settings that are
not already set, so these values win over a .env with, for example, TRADEM_FEE=0.0020.
"""
import os

os.environ["TRADEM_FEE"] = "0.0025"
os.environ["TRADEM_LOAN_FEE"] = "0.02"
