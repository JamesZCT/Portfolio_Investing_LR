from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Callable, Collection, Iterable
from typing import Any

import numpy as np
import pandas as pd

from .backtest import compute_metrics, downsample_equity_curve, drift_weights
from .config import AppConfig
from .data import download_prices
from .filing_history import CHECKED_SCORES, FilingHistory
from .historical_validation import PriceRanking, rank_by_price_rule, target_from_ranking
from .sec_fundamentals import RESEARCH_MINIMUMS


# The S&P 500 in equal parts, with a fee of 0.20% a year.
EQUAL_WEIGHT_FUND = "RSP"

# Keyed by whether the figures are read too early.
FILING_TRACKS = {
    False: {
        "track_id": "filed_fundamentals_rule",
        "name_en": "Historical members, filings known that day",
        "name_zh": "历史成分，当日已知财报",
        "description_en": (
            "The same price ranking, but companies whose SEC filings miss the minimum scores are skipped. "
            "A filing counts from the day after it was filed."
        ),
        "description_zh": "沿用同一价格排名，但跳过 SEC 财报未达最低分的公司。财报从提交后的第二天起才算已知。",
    },
    True: {
        "track_id": "early_fundamentals_rule",
        "name_en": "Historical members, filings read too early",
        "name_zh": "历史成分，提前读到财报",
        "description_en": (
            "Intentionally biased control: figures count from the end of their period, "
            "with later corrections already included."
        ),
        "description_zh": "故意保留偏差的对照组：报告期一结束就使用数字，而且已包含之后的更正。",
    },
}
FILING_LIMITATION = {
    "en": (
        "The filing check has no value score, because past share prices and share counts before later splits "
        "are not available here."
    ),
    "zh": "财报检查不含估值分，因为这里没有拆股前的历史股价和股数。",
    "en_missing": "This run used price evidence only, because SEC filings were not available.",
    "zh_missing": "本次运行没有拿到 SEC 财报，因此只使用价格证据。",
}


@dataclass(frozen=True)
class HistoricalUniverse:
    dates: tuple[pd.Timestamp, ...]
    members: tuple[frozenset[str], ...]
    source_url: str
    source_commit: str

    @property
    def start_date(self) -> pd.Timestamp:
        return self.dates[0]

    @property
    def end_date(self) -> pd.Timestamp:
        return self.dates[-1]

    def members_as_of(self, value: Any) -> frozenset[str]:
        dt = pd.Timestamp(value).tz_localize(None)
        index = bisect_right(self.dates, dt) - 1
        return self.members[index] if index >= 0 else frozenset()

    def unique_members(self, start: Any, end: Any) -> set[str]:
        start_dt = pd.Timestamp(start).tz_localize(None)
        end_dt = pd.Timestamp(end).tz_localize(None)
        selected = [
            members
            for dt, members in zip(self.dates, self.members, strict=True)
            if start_dt <= dt <= end_dt
        ]
        selected.append(self.members_as_of(start_dt))
        selected.append(self.members_as_of(end_dt))
        return set().union(*selected)


def fetch_point_in_time_prices(
    universe: HistoricalUniverse,
    *,
    years: int = 10,
    benchmark: str = "SPY",
    extra_tickers: Iterable[str] = (),
    cache_dir: str | Path | None = None,
    cache_key: str,
    batch_size: int = 60,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    end = universe.end_date + pd.Timedelta(days=7)
    start = universe.end_date - pd.DateOffset(years=years + 2)
    requested = (
        universe.unique_members(start, universe.end_date)
        | {benchmark}
        | {str(ticker).upper() for ticker in extra_tickers}
    )
    prices, downloaded = cached_prices(
        requested,
        start=start,
        end=end,
        path=cache_root(cache_dir) / f"{cache_key}-prices-{universe.source_commit[:12]}.csv.gz",
        still_listed=universe.members_as_of(universe.end_date),
        batch_size=batch_size,
    )
    any_price = [ticker for ticker in prices if prices[ticker].notna().any()]
    audit = {
        "requested_tickers": len(requested),
        "tickers_with_any_price": len(any_price),
        "ticker_price_coverage": len(any_price) / len(requested) if requested else 0.0,
        "downloaded_tickers": downloaded,
    }
    return prices, audit


def cached_prices(
    tickers: Iterable[str],
    *,
    start: pd.Timestamp,
    end: pd.Timestamp,
    path: Path,
    still_listed: Collection[str],
    batch_size: int = 60,
) -> tuple[pd.DataFrame, int]:
    """Adjusted closes between two dates, from the file at `path` or from Yahoo, and how many were downloaded.

    A ticker without prices is remembered as such. So nothing is saved when Yahoo has no prices for many stocks that
    still trade: then it refused to answer, and the gaps would stay in every later run.
    """
    requested = sorted(set(tickers))
    path.parent.mkdir(parents=True, exist_ok=True)
    cached = pd.read_csv(path, index_col=0, parse_dates=True).sort_index() if path.exists() else pd.DataFrame()

    missing = [ticker for ticker in requested if ticker not in cached.columns]
    if missing:
        downloaded = _download_adjusted_close(
            missing,
            start=start,
            end=end,
            batch_size=batch_size,
        )
        lost = [ticker for ticker in missing if ticker in still_listed and not _has_prices(downloaded, ticker)]
        if len(lost) > 0.1 * len(still_listed):
            raise RuntimeError(f"Yahoo returned no prices for {len(lost)} of {len(still_listed)} stocks that still trade")
        if cached.empty:
            cached = downloaded
        else:
            cached = cached.combine_first(downloaded)
            for ticker in downloaded:
                cached[ticker] = downloaded[ticker].combine_first(cached.get(ticker))
        for ticker in missing:
            if ticker not in cached:
                cached[ticker] = np.nan
        cached = cached.sort_index().sort_index(axis=1)
        cached.to_csv(path, compression="gzip")

    prices = cached.reindex(columns=requested).loc[(cached.index >= start) & (cached.index <= end)]
    return prices, len(missing)


def run_point_in_time_experiment(
    config: AppConfig,
    prices: pd.DataFrame,
    universe: HistoricalUniverse,
    *,
    years: int = 10,
    rebalance_days: int = 21,
    transaction_cost_bps: float | None = None,
    price_audit: dict[str, Any] | None = None,
    filings: FilingHistory | None = None,
    filing_audit: dict[str, int] | None = None,
) -> dict[str, Any]:
    prices = prices.sort_index()
    benchmark = config.universe.benchmark
    if benchmark not in prices or prices[benchmark].dropna().empty:
        raise ValueError(f"Point-in-time experiment is missing benchmark {benchmark}")

    end = min(
        pd.Timestamp(prices[benchmark].dropna().index.max()).tz_localize(None),
        universe.end_date,
    )
    requested_start = end - pd.DateOffset(years=years)
    benchmark_history = prices[benchmark].loc[:end].dropna()
    warmup_index = min(252, max(0, len(benchmark_history) - 1))
    warmup = pd.Timestamp(benchmark_history.index[warmup_index]).tz_localize(None)
    start = max(requested_start, warmup, universe.start_date)
    costs = (
        config.optimization.transaction_cost_bps
        if transaction_cost_bps is None
        else transaction_cost_bps
    )

    current_members = universe.members_as_of(end)
    survivor_track = _simulate_rule_track(
        config=config,
        prices=prices,
        start=start,
        end=end,
        rebalance_days=rebalance_days,
        transaction_cost_bps=costs,
        universe=universe,
        fixed_members=current_members,
        track_id="current_members_survivor_rule",
        name_en="Current members replayed backward",
        name_zh="当前成分倒放",
        description_en=(
            "Intentionally biased control: today's final S&P 500 membership is reused "
            "throughout history with the same price rule."
        ),
        description_zh="故意保留偏差的对照组：整段历史都使用期末成分，再运行同一价格规则。",
    )
    rankings: dict[pd.Timestamp, PriceRanking] = {}
    historical_track = _simulate_rule_track(
        config=config,
        prices=prices,
        start=start,
        end=end,
        rebalance_days=rebalance_days,
        transaction_cost_bps=costs,
        universe=universe,
        fixed_members=None,
        track_id="historical_membership_rule",
        name_en="Historical membership rule",
        name_zh="历史时点成分规则",
        description_en=(
            "At each rebalance, candidates are restricted to the S&P 500 membership "
            "snapshot known on that date."
        ),
        description_zh="每次调仓只允许使用当时已知的 S&P 500 历史成分。",
        rankings=rankings,
    )
    filing_tracks: list[dict[str, Any]] = []
    if filings is not None:
        for too_early, texts in FILING_TRACKS.items():
            track = _simulate_rule_track(
                config=config,
                prices=prices,
                start=start,
                end=end,
                rebalance_days=rebalance_days,
                transaction_cost_bps=costs,
                universe=universe,
                fixed_members=None,
                rankings=rankings,
                # A stock that cannot be judged stays in. Filings are missing most often for companies that later
                # disappeared, so dropping those would bring back the survivorship bias.
                accept=lambda ticker, day, too_early=too_early: (
                    filings.passes(ticker, day.date(), too_early=too_early) is not False
                ),
                **texts,
            )
            del track["_universe_observations"], track["_covered_observations"]
            track["selection_history"] = track["selection_history"][-12:]
            filing_tracks.append(track)
    start_days = _start_day_check(
        config, prices, universe, current_members, rankings, start, end, rebalance_days, costs
    )
    benchmark_track = _benchmark_track(prices, benchmark, start, end)
    benchmark_cagr = benchmark_track["metrics"]["cagr"]
    for track in (benchmark_track, survivor_track, historical_track, *filing_tracks):
        track["metrics"]["excess_cagr_vs_benchmark"] = (
            track["metrics"]["cagr"] - benchmark_cagr
        )
        track["metrics"]["drawdown_improvement_vs_benchmark"] = (
            track["metrics"]["max_drawdown"]
            - benchmark_track["metrics"]["max_drawdown"]
        )

    unique_members = universe.unique_members(start, end)
    removed_members = unique_members - current_members
    price_columns = set(prices.columns)
    removed_with_prices = {
        ticker
        for ticker in removed_members
        if ticker in price_columns and prices[ticker].loc[:end].notna().any()
    }
    observations = historical_track.pop("_universe_observations")
    covered_observations = historical_track.pop("_covered_observations")
    historical_track["selection_history"] = historical_track["selection_history"][-24:]
    survivor_track["selection_history"] = survivor_track["selection_history"][-12:]

    payload = {
        "status": "partial_point_in_time",
        "evaluation_start_date": _date_string(start),
        "evaluation_end_date": _date_string(end),
        "benchmark": benchmark,
        "transaction_cost_bps": costs,
        "tracks": [benchmark_track, survivor_track, historical_track, *filing_tracks],
        "bias_effect": {
            "survivor_minus_historical_cagr": (
                survivor_track["metrics"]["cagr"]
                - historical_track["metrics"]["cagr"]
            ),
            "survivor_minus_historical_sharpe": (
                survivor_track["metrics"]["sharpe"]
                - historical_track["metrics"]["sharpe"]
            ),
        },
        "start_day_check": start_days,
        "equal_weight_check": _equal_weight_check(prices, universe, start, end),
        "universe_audit": {
            "membership_source": universe.source_url.removeprefix("https://github.com/"),
            "membership_source_url": universe.source_url,
            "membership_source_commit": universe.source_commit,
            "membership_license": "MIT",
            "membership_is_official": False,
            "membership_start_date": _date_string(universe.start_date),
            "membership_end_date": _date_string(universe.end_date),
            "unique_historical_members": len(unique_members),
            "final_members": len(current_members),
            "removed_members_included": len(removed_members),
            "removed_members_with_price_history": len(removed_with_prices),
            "rebalance_member_observations": observations,
            "price_eligible_observations": covered_observations,
            "rebalance_price_coverage": (
                covered_observations / observations if observations else 0.0
            ),
            **(price_audit or {}),
        },
        "integrity": {
            "historical_membership_used": True,
            "same_rule_in_both_bias_tracks": True,
            "lookahead_protection": (
                "Membership and prices are read as of close t; new weights first affect t+1."
            ),
            "survivorship_bias_eliminated": False,
            "survivorship_bias_substantially_reduced": True,
            "delisted_price_returns_complete": False,
            "claim_level": "research_proxy_not_crsp_grade",
        },
        "limitations_en": [
            "Historical membership is community-reconstructed, not official S&P or CRSP data.",
            _price_limitation(price_audit, "en"),
            "The price of a failed company after it left the exchange is often unknown, so failed holdings can still "
            "look better than they were.",
            "S&P 500 membership is a large-cap liquid proxy, not the full U.S. listed market.",
            FILING_LIMITATION["en" if filing_tracks else "en_missing"],
        ],
        "limitations_zh": [
            "历史成分来自社区重建数据，不是 S&P 或 CRSP 官方数据库。",
            _price_limitation(price_audit, "zh"),
            "倒闭公司离开交易所之后的价格往往查不到，失败持仓仍可能被高估。",
            "S&P 500 只是大型高流动性股票代理，并非全部美国上市股票。",
            FILING_LIMITATION["zh" if filing_tracks else "zh_missing"],
        ],
    }
    if filings is not None:
        filed, early = filing_tracks
        payload["filing_experiment"] = {
            "status": "available",
            "minimum_scores": {name: RESEARCH_MINIMUMS[name] for name in CHECKED_SCORES},
            "coverage": filing_audit or {},
            "effect": {
                "filed_minus_price_rule_cagr": filed["metrics"]["cagr"] - historical_track["metrics"]["cagr"],
                "early_minus_filed_cagr": early["metrics"]["cagr"] - filed["metrics"]["cagr"],
            },
            "evidence": {
                "filed": _filing_evidence(prices, rankings, filings, too_early=False),
                "early": _filing_evidence(prices, rankings, filings, too_early=True),
            },
        }
    return payload


def _price_limitation(price_audit: dict[str, Any] | None, language: str) -> str:
    from_sec = (price_audit or {}).get("tickers_priced_from_sec")
    if not from_sec:
        return {
            "en": "Yahoo price history is incomplete for some delisted and renamed securities.",
            "zh": "Yahoo 对部分退市和更名证券的历史价格并不完整。",
        }[language]
    return {
        "en": (
            f"Yahoo has no usable prices for {from_sec} of these companies. Theirs come from the SEC's fails-to-deliver "
            "files, without dividends and with gaps of some days."
        ),
        "zh": f"Yahoo 没有其中 {from_sec} 家公司的可用价格，改用 SEC 的 fails-to-deliver 文件：不含分红，有些日子没有价格。",
    }[language]


def _start_day_check(
    config: AppConfig,
    prices: pd.DataFrame,
    universe: HistoricalUniverse,
    current_members: frozenset[str],
    rankings: dict[pd.Timestamp, PriceRanking],
    start: pd.Timestamp,
    end: pd.Timestamp,
    rebalance_days: int,
    transaction_cost_bps: float,
) -> dict[str, Any]:
    """The same two tracks, begun on each day of the first month.

    Nothing in the rule says on which day of the month to trade, so the spread between these runs is luck.
    """
    result: dict[str, Any] = {"start_days": rebalance_days}
    for name, fixed_members, known in (("historical", None, dict(rankings)), ("survivor", current_members, {})):
        returns = [
            _simulate_rule_track(
                config=config,
                prices=prices,
                start=start,
                end=end,
                rebalance_days=rebalance_days,
                transaction_cost_bps=transaction_cost_bps,
                universe=universe,
                fixed_members=fixed_members,
                rankings=known,
                first_rebalance=day,
            )["metrics"]["cagr"]
            for day in range(rebalance_days)
        ]
        result[name] = {"mean_cagr": float(np.mean(returns)), "lowest_cagr": min(returns), "highest_cagr": max(returns)}
    return result


def _equal_weight_check(
    prices: pd.DataFrame, universe: HistoricalUniverse, start: pd.Timestamp, end: pd.Timestamp
) -> dict[str, Any] | None:
    """All members in equal parts, next to the fund that does the same with real money.

    A gap much larger than the fund's fee means that members or prices are missing or wrong.
    """
    if EQUAL_WEIGHT_FUND not in prices:
        return None
    days = prices.index[(prices.index >= start) & (prices.index <= end)]
    # The fund trades on the third Friday of March, June, September and December.
    fridays = [day for day in pd.date_range(start, end, freq="WOM-3FRI") if day.month % 3 == 0]
    trades = [days[0], *(days[days <= day][-1] for day in fridays if day > days[0]), days[-1]]
    value = 1.0
    for day, next_day in zip(trades, trades[1:]):
        names = [name for name in universe.members_as_of(day) if name in prices and pd.notna(prices.at[day, name])]
        held = prices.loc[day:next_day, names].ffill()
        value *= float((held.iloc[-1] / held.iloc[0]).mean())
    fund = prices.loc[days, EQUAL_WEIGHT_FUND].dropna()
    years = max(1, len(days) - 1) / 252.0
    return {
        "members_cagr": value ** (1 / years) - 1,
        "fund": EQUAL_WEIGHT_FUND,
        "fund_cagr": float(fund.iloc[-1] / fund.iloc[0]) ** (1 / years) - 1 if len(fund) else None,
    }


def _filing_evidence(
    prices: pd.DataFrame,
    rankings: dict[pd.Timestamp, PriceRanking],
    filings: FilingHistory,
    *,
    too_early: bool,
) -> dict[str, Any]:
    """Did the stocks that passed do better until the next rebalance than the stocks that failed?

    This looks at every stock the price rule liked, not only at the eight that were bought, so it says more than the
    return of one small portfolio.
    """
    counts = {"passed": 0, "failed": 0, "not_judged": 0}
    months: list[tuple[float, float]] = []
    days = sorted(rankings)
    for day, next_day in zip(days, days[1:]):
        names = list(rankings[day].qualified.index)
        window = prices.loc[day:next_day, names].ffill()
        returns = window.iloc[-1] / window.iloc[0] - 1.0
        groups: dict[str, list[float]] = {"passed": [], "failed": [], "not_judged": []}
        for ticker in names:
            passed = filings.passes(ticker, day.date(), too_early=too_early)
            group = "not_judged" if passed is None else "passed" if passed else "failed"
            counts[group] += 1
            if pd.notna(returns[ticker]):
                groups[group].append(float(returns[ticker]))
        if groups["passed"] and groups["failed"]:
            months.append((float(np.mean(groups["passed"])), float(np.mean(groups["failed"]))))
    gaps = np.array([passed - failed for passed, failed in months])
    spread = float(gaps.std(ddof=1)) if len(gaps) > 1 else 0.0
    return {
        "candidates": counts,
        "months": len(months),
        "passed_mean_return": float(np.mean([passed for passed, _ in months])) if months else None,
        "failed_mean_return": float(np.mean([failed for _, failed in months])) if months else None,
        "mean_gap": float(gaps.mean()) if months else None,
        "t_statistic": float(gaps.mean() / (spread / np.sqrt(len(gaps)))) if spread > 0 else None,
        "months_passed_ahead": int((gaps > 0).sum()),
    }


def _simulate_rule_track(
    *,
    config: AppConfig,
    prices: pd.DataFrame,
    start: pd.Timestamp,
    end: pd.Timestamp,
    rebalance_days: int,
    transaction_cost_bps: float,
    universe: HistoricalUniverse,
    fixed_members: frozenset[str] | None,
    track_id: str = "",
    name_en: str = "",
    name_zh: str = "",
    description_en: str = "",
    description_zh: str = "",
    rankings: dict[pd.Timestamp, PriceRanking] | None = None,
    accept: Callable[[str, pd.Timestamp], bool] | None = None,
    first_rebalance: int = 0,
) -> dict[str, Any]:
    rankings = {} if rankings is None else rankings
    evaluation = prices.loc[(prices.index >= start) & (prices.index <= end)]
    returns = prices.pct_change(fill_method=None)
    weights: dict[str, float] = {"CASH": 1.0}
    value = 1.0
    total_turnover = 0.0
    rows: list[dict[str, Any]] = []
    selections: list[dict[str, Any]] = []
    universe_observations = 0
    covered_observations = 0

    for offset, dt in enumerate(evaluation.index):
        previous_value = value
        day_returns = returns.loc[dt]
        portfolio_return = float(
            sum(
                weight * float(day_returns.get(ticker, 0.0))
                for ticker, weight in weights.items()
                if ticker != "CASH"
                and pd.notna(day_returns.get(ticker, np.nan))
            )
        )
        value *= 1.0 + portfolio_return
        weights = drift_weights(weights, day_returns.fillna(0.0), portfolio_return)

        members = fixed_members or universe.members_as_of(dt)
        should_rebalance = offset >= first_rebalance and (offset - first_rebalance) % rebalance_days == 0
        if should_rebalance and members:
            if dt not in rankings:
                rankings[dt] = rank_by_price_rule(config, prices.loc[:dt], assets=members)
            desired, audit = target_from_ranking(
                config,
                rankings[dt],
                accept=None if accept is None else lambda ticker, day=dt: accept(ticker, day),
            )
            desired = _normalize_target(desired)
            turnover = 0.5 * sum(
                abs(desired.get(ticker, 0.0) - weights.get(ticker, 0.0))
                for ticker in set(desired) | set(weights)
            )
            value *= max(0.0, 1.0 - turnover * transaction_cost_bps / 10_000.0)
            weights = desired
            total_turnover += turnover
            universe_observations += len(members)
            covered_observations += int(audit["price_eligible_count"])
            selections.append(
                {
                    "date": _date_string(dt),
                    "reason": "scheduled",
                    "membership_count": len(members),
                    "price_eligible_count": audit["price_eligible_count"],
                    "selected": audit["selected"],
                    "market_regime": audit["market_regime"],
                    "cash_weight": desired.get("CASH", 0.0),
                }
            )

        rows.append(
            {
                "date": _date_string(dt),
                "portfolio_value": value,
                "daily_return": value / previous_value - 1.0 if previous_value else 0.0,
            }
        )

    curve = pd.DataFrame(rows)
    metrics = compute_metrics(curve)
    published_curve = downsample_equity_curve(curve)
    latest_holdings = [
        ticker
        for ticker, weight in sorted(weights.items(), key=lambda item: item[1], reverse=True)
        if ticker != "CASH" and weight > 0.005
    ]
    return {
        "id": track_id,
        "name_en": name_en,
        "name_zh": name_zh,
        "description_en": description_en,
        "description_zh": description_zh,
        "metrics": metrics,
        "turnover": float(total_turnover),
        "rebalance_count": len(selections),
        "latest_holdings": latest_holdings,
        "equity_curve": published_curve.to_dict(orient="records"),
        "selection_history": selections,
        "_universe_observations": universe_observations,
        "_covered_observations": covered_observations,
    }


def _benchmark_track(
    prices: pd.DataFrame,
    benchmark: str,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> dict[str, Any]:
    close = prices[benchmark].loc[(prices.index >= start) & (prices.index <= end)].dropna()
    returns = close.pct_change(fill_method=None).fillna(0.0)
    curve = pd.DataFrame(
        {
            "date": close.index.map(_date_string),
            "portfolio_value": (1.0 + returns).cumprod().values,
            "daily_return": returns.values,
        }
    )
    metrics = compute_metrics(curve)
    published_curve = downsample_equity_curve(curve)
    return {
        "id": "point_in_time_benchmark",
        "name_en": f"{benchmark} point-in-time benchmark",
        "name_zh": f"{benchmark} 同期基准",
        "description_en": "Passive benchmark over the exact membership experiment window.",
        "description_zh": "在与历史成分实验完全相同的区间被动持有基准。",
        "metrics": metrics,
        "turnover": 0.0,
        "rebalance_count": 0,
        "latest_holdings": [benchmark],
        "equity_curve": published_curve.to_dict(orient="records"),
    }


def _download_adjusted_close(
    tickers: list[str],
    *,
    start: pd.Timestamp,
    end: pd.Timestamp,
    batch_size: int,
) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for offset in range(0, len(tickers), batch_size):
        batch = tickers[offset : offset + batch_size]
        frame = download_prices(batch, start=_date_string(start), end=_date_string(end), timeout=45)
        close = _extract_close(frame, batch)
        if not close.empty:
            frames.append(close)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, axis=1).sort_index()


def _has_prices(frame: pd.DataFrame, ticker: str) -> bool:
    return ticker in frame and bool(frame[ticker].notna().any())


def _extract_close(frame: pd.DataFrame, tickers: list[str]) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame()
    if isinstance(frame.columns, pd.MultiIndex):
        if "Close" in frame.columns.get_level_values(1):
            return frame.xs("Close", level=1, axis=1)
        if "Close" in frame.columns.get_level_values(0):
            return frame["Close"]
    if "Close" in frame:
        return frame[["Close"]].rename(columns={"Close": tickers[0]})
    return pd.DataFrame()


def cache_root(value: str | Path | None) -> Path:
    if value is not None:
        return Path(value).expanduser()
    return Path.home() / ".cache" / "portfolio_agent" / "point_in_time"


def yahoo_symbol(value: str) -> str:
    return value.strip().upper().replace(".", "-")


def _normalize_target(weights: dict[str, float]) -> dict[str, float]:
    cleaned = {ticker: max(0.0, float(weight)) for ticker, weight in weights.items()}
    total = sum(cleaned.values())
    if total <= 0:
        return {"CASH": 1.0}
    return {ticker: weight / total for ticker, weight in cleaned.items()}


def _date_string(value: Any) -> str:
    return str(pd.Timestamp(value).date())
