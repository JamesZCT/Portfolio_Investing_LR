"""Add today's market-screen signals to the forward record, then score the older ones."""

from __future__ import annotations

import argparse
import json
import subprocess
from datetime import date
from pathlib import Path

from portfolio_agent.data import fetch_open_prices
from portfolio_agent.signal_history import BENCHMARK, SignalHistory


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "web" / "public" / "data" / "us"
SCREEN_PATH = "web/public/data/us/market_opportunities.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--from-git-history",
        action="store_true",
        help="Also record every earlier day whose screen was committed on that day. Needs the full git history.",
    )
    args = parser.parse_args()

    history = SignalHistory.load(DATA_DIR)
    screens = _committed_screens() if args.from_git_history else []
    screens.append(json.loads((PROJECT_ROOT / SCREEN_PATH).read_text(encoding="utf-8")))
    added = sum(history.record(screen) for screen in screens)
    # Saved before the prices are fetched, so that a failed download never costs a day of signals.
    history.save(DATA_DIR)
    print(f"Recorded {added} new day(s). The record holds {len(history.days)} days and {len(history.signals)} signals.")
    if history.days.empty:
        return 0

    opens = fetch_open_prices(history.tickers_to_price(), date.fromisoformat(history.days["date"].min()))
    history.fill_returns(opens)
    history.save(DATA_DIR)

    sessions = opens.index[opens[BENCHMARK].notna()].strftime("%Y-%m-%d").tolist()
    scores = json.dumps(history.scores(sessions), indent=2) + "\n"
    (DATA_DIR / "signal_scores.json").write_text(scores, encoding="utf-8")
    print(scores)
    return 0


def _committed_screens() -> list[dict]:
    commits = _git("log", "--reverse", "--format=%H", "--", SCREEN_PATH).split()
    return [json.loads(_git("show", f"{commit}:{SCREEN_PATH}")) for commit in commits]


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=PROJECT_ROOT, check=True, stdout=subprocess.PIPE, text=True).stdout


if __name__ == "__main__":
    raise SystemExit(main())
