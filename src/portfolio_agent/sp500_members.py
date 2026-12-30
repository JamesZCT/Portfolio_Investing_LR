"""The members of the S&P 500 on every past day, with one price history for each company.

The list names a company by the ticker it had on that day. Yahoo keeps a company under its newest ticker, gives an old
ticker to whoever uses it now, and deletes a company that disappears. So a past member is looked up under its own and
its later tickers, compared with the SEC's prices from that time, and priced from the SEC's files when nothing on Yahoo
fits.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from io import StringIO
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import pandas as pd

from .point_in_time import EQUAL_WEIGHT_FUND, HistoricalUniverse, cache_root, cached_prices, yahoo_symbol
from .sec_fundamentals import SecFundamentalsClient
from .sec_prices import load_sec_rows, sec_closes, sec_symbol


SP500_HISTORY_PROJECT = "fja05680/sp500"
SP500_HISTORY_PROJECT_URL = f"https://github.com/{SP500_HISTORY_PROJECT}"
# Used when the newest list cannot be read.
SP500_HISTORY_COMMIT = "6dbde3d1160add8a45ce407d226929854229f8c9"
STAYS_FILE = "S&P 500 Ticker Intervals.csv"
CHANGES_FILE = "inputs/sp500_changes.csv"

WARM_UP_DAYS = 420
AFTER_REMOVAL_DAYS = 60


@dataclass(frozen=True)
class Stay:
    """The time in which one company was in the index under one ticker."""

    ticker: str
    start: pd.Timestamp
    end: pd.Timestamp | None = None
    next_ticker: str | None = None

    def covers(self, day: pd.Timestamp) -> bool:
        return self.start <= day and (self.end is None or day < self.end)


@dataclass(frozen=True)
class MemberPrices:
    prices: pd.DataFrame
    universe: HistoricalUniverse
    columns: dict[Stay, str]
    from_sec: frozenset[str]
    audit: dict[str, Any]

    def under_these_names(self, other: HistoricalUniverse) -> HistoricalUniverse:
        """Another list of members, with each company named as in `prices` if it was in the S&P 500 as well."""
        stays: dict[str, list[Stay]] = {}
        for stay in sorted(self.columns, key=lambda item: item.start):
            stays.setdefault(stay.ticker, []).append(stay)
        changes = {day for stay in self.columns for day in (stay.start, stay.end) if day is not None}
        days = sorted(set(other.dates) | {day for day in changes if other.start_date < day < other.end_date})

        def name(ticker: str, day: pd.Timestamp) -> str:
            # A list can use a ticker before the company had it. The Nasdaq list has NLOK when Symantec was still SYMC.
            unfinished = (stay for stay in stays.get(ticker, []) if stay.end is None or day < stay.end)
            return next((self.columns[stay] for stay in unfinished), ticker)

        members = (frozenset(name(ticker, day) for ticker in other.members_as_of(day)) for day in days)
        return replace(other, dates=tuple(days), members=tuple(members))


def load_sp500_members(
    *,
    years: int = 10,
    benchmark: str = "SPY",
    sec: SecFundamentalsClient | None = None,
    cache_dir: str | Path | None = None,
) -> MemberPrices:
    stays, commit = load_stays(cache_dir=cache_dir)
    last_change = max(day for stay in stays for day in (stay.start, stay.end) if day is not None)
    first_day = last_change - pd.DateOffset(years=years + 1)
    start, end = last_change - pd.DateOffset(years=years + 2), last_change + pd.Timedelta(days=7)
    stays = [stay for stay in stays if stay.end is None or stay.end > first_day]

    root = cache_root(cache_dir)
    lookup, sec_problem = _SecRows(pd.DataFrame(columns=["day", "security", "symbol", "price"])), "No SEC client"
    if sec is not None:
        try:
            folder = root / "sec-fails-to-deliver"
            tickers = [stay.ticker for stay in stays]
            lookup, sec_problem = _SecRows(load_sec_rows(tickers, start=start, end=end, client=sec, folder=folder)), None
        except (httpx.HTTPError, RuntimeError) as exc:
            sec_problem = f"{type(exc).__name__}: {str(exc)[:200]}"
    yahoo_tickers = {stay: _yahoo_tickers(stay, stays, lookup) for stay in stays}
    price_file = root / f"sp500-members-{commit[:12]}.csv.gz"
    yahoo, _ = cached_prices(
        {ticker for tickers in yahoo_tickers.values() for ticker in tickers} | {benchmark, EQUAL_WEIGHT_FUND},
        start=start,
        end=end,
        path=price_file,
        still_listed={stay.ticker for stay in stays if stay.end is None},
    )
    for older in set(root.glob("sp500-members-*.csv.gz")) - {price_file}:
        older.unlink()
    members = price_members(
        stays, yahoo_tickers, yahoo, lookup, benchmark=benchmark, first_day=first_day, commit=commit
    )
    members.audit["sec_price_problem"] = sec_problem
    return members


def load_stays(*, cache_dir: str | Path | None = None) -> tuple[list[Stay], str]:
    """The newest list. When it cannot be read or looks wrong, the one this code was tested with."""
    try:
        response = httpx.get(
            f"https://api.github.com/repos/{SP500_HISTORY_PROJECT}/commits/HEAD",
            headers={"Accept": "application/vnd.github.sha"},
            timeout=30,
        )
        response.raise_for_status()
        commit = response.text.strip()
        return parse_stays(*_list_files(commit, cache_dir)), commit
    except (httpx.HTTPError, ValueError):
        return parse_stays(*_list_files(SP500_HISTORY_COMMIT, cache_dir)), SP500_HISTORY_COMMIT


def parse_stays(intervals: str, changes: str) -> list[Stay]:
    """Read the list and join the tickers that one company used one after the other.

    A ticker can pass to another company on the day it is given up. ACE took over Chubb and its ticker CB on 2016-01-15.
    The list then shows one unbroken stay for CB, which has to be cut on that day.
    """
    dates, change = ["start_date", "end_date"], ["date", "action", "ticker", "reason", "related"]
    frame = pd.read_csv(StringIO(intervals), usecols=["ticker", *dates], parse_dates=dates, keep_default_na=False)
    log = pd.read_csv(StringIO(changes), usecols=change, parse_dates=["date"], keep_default_na=False)
    log = log[log["reason"] == "rename"]
    added = {(row.date, row.ticker) for row in log.itertuples() if row.action == "add"}
    removed = {(row.date, row.ticker) for row in log.itertuples() if row.action == "remove"}
    new_ticker, passed_on = {}, set()
    for row in log.itertuples():
        old, new = (row.related, row.ticker) if row.action == "add" else (row.ticker, row.related)
        new_ticker[(row.date, old)] = new
        if (row.date, old) not in removed:
            passed_on.add((row.date, old))
        if (row.date, new) not in added:
            passed_on.add((row.date, new))

    stays = []
    for row in frame.itertuples():
        last_end = None if pd.isna(row.end_date) else row.end_date
        cuts = sorted(
            day
            for day, ticker in passed_on
            if ticker == row.ticker and row.start_date < day and (last_end is None or day < last_end)
        )
        for start, end in zip([row.start_date, *cuts], [*cuts, last_end]):
            following = new_ticker.get((end, row.ticker))
            stays.append(
                Stay(yahoo_symbol(row.ticker), start, end, None if following is None else yahoo_symbol(following))
            )
    _check(stays)
    return stays


def price_members(
    stays: list[Stay],
    yahoo_tickers: dict[Stay, list[str]],
    yahoo: pd.DataFrame,
    lookup: _SecRows,
    *,
    benchmark: str,
    first_day: pd.Timestamp,
    commit: str,
) -> MemberPrices:
    """Give every stay a column of prices. Stays of one company share a column."""
    sessions = pd.DatetimeIndex(yahoo[benchmark].dropna().index)
    columns: dict[Stay, str] = {}
    for stay in stays:
        days = sessions[(sessions >= max(stay.start, first_day)) & (sessions < (stay.end or sessions[-1] + pd.Timedelta(days=1)))]
        closes, _ = sec_closes(lookup.of([stay]), sessions)
        for ticker in yahoo_tickers[stay]:
            prices = yahoo.get(ticker)
            if prices is not None and len(days) and prices.reindex(days).notna().mean() >= 0.97:
                if _same_stock(closes[closes.index < days[-1]], prices):
                    columns[stay] = ticker
                    break

    names = set(columns.values()) | {benchmark, EQUAL_WEIGHT_FUND}
    series, from_sec, splits = {}, set(), []
    for group in _companies([stay for stay in stays if stay not in columns], lookup, sessions):
        closes, sizes = sec_closes(lookup.of(group), sessions)
        name = max(group, key=lambda stay: (stay.end or sessions[-1]) - max(stay.start, first_day)).ticker
        if name in names:
            name = f"{name} ({(group[-1].end or sessions[-1]).year})"
        names.add(name)
        columns.update(dict.fromkeys(group, name))
        if closes.empty:
            continue
        from_sec.add(name)
        inside = sessions[(sessions >= closes.index[0]) & (sessions <= closes.index[-1])]
        series[name] = closes.reindex(inside).ffill()
        splits += [{"ticker": name, "date": str(day.date()), "size": size} for day, size in sizes.items()]

    used = sorted(set(columns.values()) - set(series) | {benchmark, EQUAL_WEIGHT_FUND})
    prices = pd.concat([yahoo.reindex(columns=used), pd.DataFrame(series)], axis=1, sort=True)
    universe = _universe(stays, columns, first_day, commit)
    return MemberPrices(
        prices=prices,
        universe=universe,
        columns=columns,
        from_sec=frozenset(from_sec),
        audit=_audit(prices, universe, from_sec, sessions, first_day, splits),
    )


class _SecRows:
    """The SEC's prices, found by the security behind a stay."""

    def __init__(self, rows: pd.DataFrame) -> None:
        self._by_symbol = dict(tuple(rows.groupby("symbol")))
        self._by_security = dict(tuple(rows.groupby("security")))

    def securities(self, stay: Stay) -> list[str]:
        """The numbers behind the ticker during the stay, without stray rows of another company."""
        rows = self._by_symbol.get(sec_symbol(stay.ticker))
        if rows is None:
            return []
        counts = rows[rows["day"].map(stay.covers)]["security"].value_counts()
        return [number for number, count in counts.items() if count >= max(3, 0.05 * counts.sum())]

    def later_symbols(self, stay: Stay) -> list[str]:
        """The tickers of the same security after it left the index, newest first."""
        if stay.end is None:
            return []
        last_seen: dict[str, pd.Timestamp] = {}
        for number in self.securities(stay):
            for symbol, day in self._by_security[number].groupby("symbol")["day"].max().items():
                last_seen[symbol] = max(day, last_seen.get(symbol, day))
        return [
            symbol
            for symbol, day in sorted(last_seen.items(), key=lambda item: item[1], reverse=True)
            if day > stay.end and symbol != sec_symbol(stay.ticker)
        ]

    def of(self, stays: list[Stay]) -> pd.DataFrame:
        """The rows of one company, from a year before its first stay to two months after its last."""
        parts = [pd.DataFrame(columns=["day", "security", "symbol", "price"])]
        for stay in stays:
            start = stay.start - pd.Timedelta(days=WARM_UP_DAYS if stay is stays[0] else 0)
            end = pd.Timestamp.max if stay.end is None else stay.end
            if stay is stays[-1] and stay.end is not None:
                end += pd.Timedelta(days=AFTER_REMOVAL_DAYS)
            for number in self.securities(stay):
                rows = self._by_security[number]
                parts.append(rows[(rows["day"] >= start) & (rows["day"] < end)])
        return pd.concat([part for part in parts if not part.empty] or parts[:1])


def _yahoo_tickers(stay: Stay, stays: list[Stay], lookup: _SecRows) -> list[str]:
    tickers = [stay.ticker]
    following: Stay | None = stay
    while following := next(
        (item for item in stays if item.ticker == following.next_ticker and item.start == following.end), None
    ):
        tickers.append(following.ticker)
    return list(dict.fromkeys(tickers + lookup.later_symbols(stay)))


def _same_stock(closes: pd.Series, prices: pd.Series) -> bool:
    """Whether both prices moved alike. Without enough days to compare, the ticker is trusted."""
    both = pd.concat([closes, prices], axis=1, keys=["sec", "yahoo"], sort=True).dropna()
    moves = both.pct_change().dropna()
    return len(moves) < 20 or float((abs(moves["sec"] - moves["yahoo"]) < 0.005).mean()) >= 0.8


def _companies(stays: list[Stay], lookup: _SecRows, sessions: pd.DatetimeIndex) -> list[list[Stay]]:
    """Join the stays of one company under successive tickers. After a merger the price starts somewhere else."""
    groups: list[list[Stay]] = []
    for stay in sorted(stays, key=lambda item: item.start):
        for group in groups:
            if group[-1].next_ticker == stay.ticker and group[-1].end == stay.start:
                before, after = (sec_closes(lookup.of([part]), sessions)[0] for part in (group[-1], stay))
                before, after = before[before.index < stay.start], after[after.index >= stay.start]
                if before.empty or after.empty or abs(after.iloc[0] / before.iloc[-1] - 1) < 0.2:
                    group.append(stay)
                    break
        else:
            groups.append([stay])
    return groups


def _universe(
    stays: list[Stay], columns: dict[Stay, str], first_day: pd.Timestamp, commit: str
) -> HistoricalUniverse:
    changes = {day for stay in stays for day in (stay.start, stay.end) if day is not None and day > first_day}
    days = sorted(changes | {first_day})
    return HistoricalUniverse(
        dates=tuple(days),
        members=tuple(frozenset(columns[stay] for stay in stays if stay.covers(day)) for day in days),
        source_url=SP500_HISTORY_PROJECT_URL,
        source_commit=commit,
    )


def _audit(
    prices: pd.DataFrame,
    universe: HistoricalUniverse,
    from_sec: set[str],
    sessions: pd.DatetimeIndex,
    first_day: pd.Timestamp,
    splits: list[dict[str, Any]],
) -> dict[str, Any]:
    """How many of the companies have prices, and how much of their time in the index is priced from the SEC."""
    first_tested_day = first_day + pd.DateOffset(years=1)
    days = sessions[(sessions >= first_tested_day) & (sessions <= universe.end_date)]
    names = sorted(universe.unique_members(first_tested_day, universe.end_date))
    member = pd.DataFrame([[name in members for name in names] for members in map(universe.members_as_of, days)], days, names)
    priced = member & prices.reindex(index=days, columns=names).notna()
    by_sec = [name for name in names if name in from_sec]
    with_price = int(priced.any().sum())
    return {
        "requested_tickers": len(names),
        "tickers_with_any_price": with_price,
        "tickers_priced_from_sec": int(priced[by_sec].any().sum()),
        "ticker_price_coverage": with_price / len(names),
        "sec_price_share": float(priced[by_sec].to_numpy().sum() / member.to_numpy().sum()),
        "sec_splits_removed": splits,
        "tickers_without_price": [name for name in names if not priced[name].any()],
    }


def _check(stays: list[Stay]) -> None:
    last = max(stay.start for stay in stays)
    for day in [*pd.date_range("1997-01-01", last, freq="YS"), last]:
        count = sum(stay.covers(day) for stay in stays)
        if not 490 <= count <= 515:
            raise ValueError(f"The list has {count} members on {day.date()}")


def _list_files(commit: str, cache_dir: str | Path | None) -> tuple[str, str]:
    root = cache_root(cache_dir)
    root.mkdir(parents=True, exist_ok=True)
    texts = []
    for name in (STAYS_FILE, CHANGES_FILE):
        path = root / f"{commit[:12]}-{Path(name).name}"
        if not path.exists():
            url = f"https://raw.githubusercontent.com/{SP500_HISTORY_PROJECT}/{commit}/{quote(name)}"
            response = httpx.get(url, follow_redirects=True, timeout=60)
            response.raise_for_status()
            path.write_text(response.text, encoding="utf-8")
        texts.append(path.read_text(encoding="utf-8"))
    return texts[0], texts[1]
