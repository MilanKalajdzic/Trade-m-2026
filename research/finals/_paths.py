"""Where the research scripts find the bot's code and its recorded leaderboard.

Importing this puts the repository root on sys.path, so `import tradem` works from any folder.
LOG is the bot's leaderboard history: logs/ranking_history.jsonl in the repository, or the file
named by TRADEM_HISTORY. The log is not published (it holds the other teams' names).
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def __getattr__(name):
    if name != "LOG":
        raise AttributeError(name)
    path = os.environ.get("TRADEM_HISTORY", str(ROOT / "logs" / "ranking_history.jsonl"))
    if not os.path.exists(path):
        raise SystemExit(f"This script needs the bot's recorded leaderboard, which is not published. Expected {path}; "
                         "set TRADEM_HISTORY to use another file.")
    return path
