from __future__ import annotations

import argparse
import json
from pathlib import Path

from portfolio_agent.academic_factors import build_academic_factor_evidence
from portfolio_agent.config import load_config
from portfolio_agent.filing_history import load_filing_history
from portfolio_agent.historical_validation import fetch_validation_prices, run_historical_validation
from portfolio_agent.point_in_time import (
    EQUAL_WEIGHT_FUND,
    fetch_point_in_time_prices,
    run_point_in_time_experiment,
)
from portfolio_agent.sandbox import generate_sandbox_prices
from portfolio_agent.sec_fundamentals import SecFundamentalsClient
from portfolio_agent.sp500_members import load_sp500_members
from portfolio_agent.strategy_comparison import (
    load_nasdaq100_historical_universe,
    run_index_core_strategy_comparison,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Export an honest walk-forward historical validation snapshot."
    )
    parser.add_argument("--config", default=str(PROJECT_ROOT / "example_config.yaml"))
    parser.add_argument("--out", default=None)
    parser.add_argument("--market", choices=["us", "hk"], default="us")
    parser.add_argument("--mode", choices=["real", "sandbox"], default="real")
    parser.add_argument("--years", type=int, default=10)
    parser.add_argument(
        "--skip-point-in-time",
        action="store_true",
        help="Skip the US historical-membership and academic-factor evidence layers.",
    )
    args = parser.parse_args()

    config_path = Path(args.config)
    if not config_path.is_absolute():
        config_path = PROJECT_ROOT / config_path
    config = load_config(config_path)

    if args.mode == "sandbox":
        prices = generate_sandbox_prices(config, days=int((args.years + 3) * 252))
    else:
        prices = fetch_validation_prices(config, args.years)
    point_in_time_experiment = None
    academic_factor_evidence = None
    strategy_comparison = None
    if (
        args.market == "us"
        and args.mode == "real"
        and not args.skip_point_in_time
    ):
        members = None
        try:
            try:
                sec, sec_problem = SecFundamentalsClient(), None
            except ValueError as exc:
                sec, sec_problem = None, str(exc)
            members = load_sp500_members(years=args.years, benchmark=config.universe.benchmark, sec=sec)
            filings, filing_audit = None, None
            if sec is not None:
                try:
                    # A stock that Yahoo no longer has is not in the SEC's list of today's tickers either. Its ticker
                    # may stand there for another company.
                    funds = {config.universe.benchmark, EQUAL_WEIGHT_FUND}
                    filings, filing_audit = load_filing_history(
                        [ticker for ticker in members.prices if ticker not in members.from_sec | funds], sec
                    )
                except Exception as exc:
                    sec_problem = f"{type(exc).__name__}: {exc}"
            point_in_time_experiment = run_point_in_time_experiment(
                config,
                members.prices,
                members.universe,
                years=args.years,
                price_audit=members.audit,
                filings=filings,
                filing_audit=filing_audit,
            )
            if sec_problem:
                point_in_time_experiment["filing_experiment"] = {"status": "unavailable", "error": sec_problem}
        except Exception as exc:
            point_in_time_experiment = {
                "status": "unavailable",
                "error": f"{type(exc).__name__}: {exc}",
            }
        try:
            nasdaq_universe = load_nasdaq100_historical_universe()
            comparison_prices, _ = fetch_point_in_time_prices(
                nasdaq_universe,
                years=args.years,
                benchmark="QQQ",
                extra_tickers=("SPY", "BIL"),
                cache_key="nasdaq100",
            )
            if members is not None:
                nasdaq_universe = members.under_these_names(nasdaq_universe)
                comparison_prices = members.prices.combine_first(comparison_prices)
            strategy_comparison = run_index_core_strategy_comparison(
                comparison_prices,
                nasdaq_universe,
                sp500_universe=None if members is None else members.universe,
                years=args.years,
            )
        except Exception as exc:
            strategy_comparison = {
                "status": "unavailable",
                "error": f"{type(exc).__name__}: {exc}",
            }
        try:
            academic_factor_evidence = build_academic_factor_evidence(years=args.years)
        except Exception as exc:
            academic_factor_evidence = {
                "status": "unavailable",
                "error": f"{type(exc).__name__}: {exc}",
            }

    payload = run_historical_validation(config, prices, years=args.years)
    if point_in_time_experiment is not None:
        payload["point_in_time_experiment"] = point_in_time_experiment
    if academic_factor_evidence is not None:
        payload["academic_factor_evidence"] = academic_factor_evidence
    if strategy_comparison is not None:
        payload["strategy_comparison"] = strategy_comparison
    payload["mode"] = args.mode

    output_path = (
        Path(args.out)
        if args.out
        else PROJECT_ROOT / "web" / "public" / "data" / args.market / "historical_validation.json"
    )
    if not output_path.is_absolute():
        output_path = PROJECT_ROOT / output_path
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(f"Exported historical validation to {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
