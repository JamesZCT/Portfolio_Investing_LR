"""Keep a forward record of the US market screen and measure how its signals did afterwards.

Each trading day adds the screen's visible buy, hold and sell lists once, after the close. Returns are
filled in later, when they exist. They start at the open of the next session, the first price a reader of
the list could have paid, so nothing in the record knows the future. A return stays empty when its day has
not come yet, or when Yahoo no longer has a price for the stock, for example after a delisting.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from .freshness import MARKET_CLOSE, NEW_YORK


BENCHMARK = "SPY"
HORIZONS = (1, 5, 21)
RETURN_COLUMNS = [f"return_{horizon}d" for horizon in HORIZONS]
DAY_COLUMNS = ["date", "recorded_at", "analyzed", "eligible", *RETURN_COLUMNS]
SIGNAL_COLUMNS = ["date", "group", "ticker", "score", "price", *RETURN_COLUMNS]

# The payload lists of the screen, and the side of the benchmark that would prove the label right.
GROUPS = {"buy_candidate": ("buy_candidates", 1), "hold_watch": ("hold_watch", None), "sell_avoid": ("sell_avoid", -1)}


class SignalHistory:
    """One row per day in `days`, with the benchmark's returns, and one row per stock and day in `signals`."""

    def __init__(self, days: pd.DataFrame, signals: pd.DataFrame) -> None:
        self.days = days
        self.signals = signals

    @classmethod
    def load(cls, folder: Path) -> SignalHistory:
        return cls(
            _read_table(folder / "signal_days.csv", DAY_COLUMNS),
            _read_table(folder / "signals.csv", SIGNAL_COLUMNS),
        )

    def save(self, folder: Path) -> None:
        self.days.to_csv(folder / "signal_days.csv", index=False, lineterminator="\n")
        self.signals.to_csv(folder / "signals.csv", index=False, lineterminator="\n")

    def record(self, screen: dict[str, Any]) -> bool:
        """Add one day of signals. A day that is already recorded is never changed."""
        date = screen.get("universe", {}).get("latest_price_date")
        if screen.get("status") != "available" or not date or date in set(self.days["date"]):
            return False
        generated_at = datetime.fromisoformat(screen["generated_at"])
        close = datetime.combine(datetime.fromisoformat(date), MARKET_CLOSE, tzinfo=NEW_YORK)
        if generated_at < close:
            return False

        day = {
            "date": date,
            "recorded_at": generated_at.astimezone(timezone.utc).isoformat(timespec="seconds"),
            "analyzed": screen["universe"]["analyzed_count"],
            "eligible": screen["universe"]["eligible_total"],
        }
        rows = [
            {"date": date, "group": group, "ticker": row["ticker"], "score": row["score"], "price": row["price"]}
            for group, (key, _side) in GROUPS.items()
            for row in screen.get(key, [])
        ]
        self.days = _append(self.days, [day], DAY_COLUMNS).sort_values("date", ignore_index=True)
        self.signals = _append(self.signals, rows, SIGNAL_COLUMNS).sort_values("date", kind="stable", ignore_index=True)
        return True

    def tickers_to_price(self) -> list[str]:
        """The stocks that still miss a return. Prices are only asked for these."""
        unfinished = self.signals[self.signals[RETURN_COLUMNS].isna().any(axis=1)]
        return sorted({BENCHMARK, *unfinished["ticker"]})

    def fill_returns(self, opens: pd.DataFrame) -> None:
        """Fill the returns that can be known by now. `opens` holds adjusted opening prices by session and ticker."""
        opens = opens[opens[BENCHMARK].notna()]
        for horizon, column in zip(HORIZONS, RETURN_COLUMNS):
            # Row `d` of `moves` is the change from the first open after day `d` to the open `horizon` sessions later.
            moves = opens.shift(-1 - horizon) / opens.shift(-1) - 1.0
            moves.index = moves.index.strftime("%Y-%m-%d")
            for table, tickers in ((self.days, None), (self.signals, self.signals["ticker"])):
                keys = zip(table["date"], tickers if tickers is not None else [BENCHMARK] * len(table))
                found = [
                    moves.at[date, ticker] if date in moves.index and ticker in moves.columns else None
                    for date, ticker in keys
                ]
                known = pd.Series(found, index=table.index, dtype="float64").round(6)
                table[column] = table[column].fillna(known)

    def scores(self, sessions: list[str]) -> dict[str, Any]:
        """Summarize the record. `sessions` lists every trading day from the first recorded day on."""
        days = self.days.set_index("date")
        position = {date: index for index, date in enumerate(sessions)}
        recorded = [date for date in days.index if date in position]
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "market": "us",
            "benchmark": BENCHMARK,
            "entry": "Open of the session after the signal",
            "first_date": recorded[0] if recorded else None,
            "last_date": recorded[-1] if recorded else None,
            "recorded_days": len(recorded),
            "market_days": len(sessions),
            "universe_coverage": _rounded((days["analyzed"] / days["eligible"]).mean()),
            "benchmark_drawdown": _drawdown(days["return_1d"].dropna()),
            "groups": [self._score_group(group, side, days, position) for group, (_key, side) in GROUPS.items()],
        }

    def _score_group(self, group: str, side: int | None, days: pd.DataFrame, position: dict[str, int]) -> dict[str, Any]:
        rows = self.signals[(self.signals["group"] == group) & self.signals["date"].isin(position)]
        horizons = []
        for horizon, column in zip(HORIZONS, RETURN_COLUMNS):
            due = rows[rows["date"].map(days[column]).notna()]
            scored = due[due[column].notna()]
            excess = scored[column] - scored["date"].map(days[column])
            by_day = excess.groupby(scored["date"]).mean()
            horizons.append(
                {
                    "sessions": horizon,
                    "signals": len(scored),
                    "missing": len(due) - len(scored),
                    "days": len(by_day),
                    "separate_periods": _separate_periods([position[date] for date in by_day.index], horizon),
                    "average_excess": _rounded(by_day.mean()),
                    "hit_rate": _rounded((excess * side > 0).mean()) if side and len(scored) else None,
                }
            )
        return {
            "group": group,
            "turnover": _turnover(rows, position),
            "drawdown": _drawdown(rows.groupby("date")["return_1d"].mean().dropna()),
            "horizons": horizons,
        }


def _turnover(rows: pd.DataFrame, position: dict[str, int]) -> float | None:
    """The average share of names replaced from one session to the next, where both sessions were recorded."""
    names = {position[date]: set(tickers) for date, tickers in rows.groupby("date")["ticker"]}
    changes = [len(names[day] - names[day - 1]) / len(names[day]) for day in names if day - 1 in names]
    return _rounded(sum(changes) / len(changes)) if changes else None


def _drawdown(daily_returns: pd.Series) -> float | None:
    """The deepest fall from a peak when the list is held for one session at a time."""
    if daily_returns.empty:
        return None
    value = (1.0 + daily_returns).cumprod()
    return _rounded((value / value.cummax().clip(lower=1.0) - 1.0).min())


def _separate_periods(positions: list[int], horizon: int) -> int:
    """How many of the measured periods do not overlap. Overlapping ones repeat mostly the same market moves."""
    count, free_from = 0, -1
    for position in sorted(positions):
        if position >= free_from:
            count, free_from = count + 1, position + horizon
    return count


def _rounded(value: float) -> float | None:
    return None if pd.isna(value) else round(float(value), 4)


def _read_table(path: Path, columns: list[str]) -> pd.DataFrame:
    if not path.exists():
        return _append(pd.DataFrame(columns=columns), [], columns)
    return _typed(pd.read_csv(path, keep_default_na=False, na_values=[""]))


def _append(table: pd.DataFrame, rows: list[dict[str, Any]], columns: list[str]) -> pd.DataFrame:
    added = pd.DataFrame(rows, columns=columns)
    return _typed(added if table.empty else pd.concat([table, _typed(added)], ignore_index=True))


def _typed(table: pd.DataFrame) -> pd.DataFrame:
    return table.astype({column: "float64" for column in RETURN_COLUMNS})
