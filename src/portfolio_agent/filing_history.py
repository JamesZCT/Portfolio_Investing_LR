"""What a company's SEC filings said on a past date.

A figure counts from the day after it was filed. On purpose, the same figures can also be read too early: from the end
of the period they describe, with every later correction already in them. The gap between the two readings is the
look-ahead bias of a test that ignores filing dates.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import Any

import httpx

from .sec_fundamentals import (
    ANNUAL_FORMS,
    RESEARCH_MINIMUMS,
    SPECIALIST_MODELS,
    SecFundamentalsClient,
    assess_company_facts,
    classify_business_model,
)


# The live page also asks for a value score. That one needs past share prices and share counts before later splits,
# which this project does not have.
CHECKED_SCORES = ("quality", "financial_strength", "earnings")
REPORT_FORMS = ANNUAL_FORMS | {"10-Q", "10-Q/A"}
STALE_AFTER_DAYS = 220


class FilingHistory:
    def __init__(self, companies: dict[str, dict[str, Any]]) -> None:
        judged = {
            ticker: company
            for ticker, company in companies.items()
            if classify_business_model(int(company.get("sic") or 0), str(company.get("sicDescription") or ""))[0]
            not in SPECIALIST_MODELS
        }
        self._as_filed = judged
        self._too_early = {
            ticker: {**company, "facts": _final_values_from_period_end(company["facts"])}
            for ticker, company in judged.items()
        }
        self._verdicts: dict[tuple[str, date, bool], bool | None] = {}

    def passes(self, ticker: str, when: date, *, too_early: bool = False) -> bool | None:
        """Whether the filings reach the live page's minimum scores on that day.

        None when they cannot be judged: no figures yet, only old ones, or a bank, insurer or REIT, which the live
        page also leaves to a person.
        """
        key = (ticker, when, too_early)
        if key not in self._verdicts:
            company = (self._too_early if too_early else self._as_filed).get(ticker)
            self._verdicts[key] = _judge(ticker, company, when) if company else None
        return self._verdicts[key]


def load_filing_history(
    tickers: Iterable[str], client: SecFundamentalsClient
) -> tuple[FilingHistory, dict[str, int]]:
    companies: dict[str, dict[str, Any]] = {}
    requested = sorted(set(tickers))
    without_filings = failed = failed_in_a_row = 0
    for ticker in requested:
        try:
            companies[ticker] = client.filing_history(ticker)
            failed_in_a_row = 0
        except LookupError:
            without_filings += 1
        except (httpx.HTTPError, ValueError) as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404:
                without_filings += 1
                continue
            failed += 1
            failed_in_a_row += 1
            if failed_in_a_row == 5:
                raise RuntimeError(f"The SEC refused five requests in a row. The last answer: {str(exc)[:150]}") from exc
    return FilingHistory(companies), {
        "tickers_requested": len(requested),
        "tickers_with_filings": len(companies),
        "tickers_without_filings": without_filings,
        "tickers_failed": failed,
    }


def _judge(ticker: str, company: dict[str, Any], when: date) -> bool | None:
    known = {
        tag: {"units": {"USD": [row for row in entry["units"]["USD"] if str(row["filed"]) < when.isoformat()]}}
        for tag, entry in company["facts"].items()
    }
    reports = [row for entry in known.values() for row in entry["units"]["USD"] if row["form"] in REPORT_FORMS]
    if not reports:
        return None
    newest = max(reports, key=lambda row: (row["filed"], row["end"]))
    if (when - date.fromisoformat(newest["filed"])).days > STALE_AFTER_DAYS:
        return None
    research = assess_company_facts(
        ticker,
        {},
        {
            "cik": company["cik"],
            "sic": company.get("sic"),
            "sicDescription": company.get("sicDescription"),
            "filings": {
                "recent": {"form": [newest["form"]], "filingDate": [newest["filed"]], "reportDate": [newest["end"]]}
            },
        },
        {"cik": company["cik"], "facts": {"us-gaap": known}},
        today=when,
    )
    growth = research["earnings"]
    if growth["revenue_growth_yoy_pct"] is None and growth["net_income_growth_yoy_pct"] is None:
        return None
    scores = {name: research["scorecard"][name] for name in CHECKED_SCORES}
    if None in scores.values():
        return None
    return all(score >= RESEARCH_MINIMUMS[name] for name, score in scores.items())


def _final_values_from_period_end(facts: dict[str, Any]) -> dict[str, Any]:
    """The mistake to measure: each figure in its last version, known as soon as its period ends."""
    early: dict[str, Any] = {}
    for tag, entry in facts.items():
        final: dict[tuple[Any, ...], dict[str, Any]] = {}
        for row in entry["units"]["USD"]:
            annual = row["form"] in ANNUAL_FORMS and row.get("fp") == "FY"
            key = (row.get("start"), row["end"], annual)
            if key not in final or row["filed"] > final[key]["filed"]:
                final[key] = row
        early[tag] = {"units": {"USD": [{**row, "filed": row["end"]} for row in final.values()]}}
    return early
