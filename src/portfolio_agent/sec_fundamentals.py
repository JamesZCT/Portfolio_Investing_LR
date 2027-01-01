from __future__ import annotations

import json
import os
import re
import statistics
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import httpx


SEC_TICKER_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
SEC_COMPANY_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"

ANNUAL_FORMS = {"10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A"}
PERIODIC_FORMS = ANNUAL_FORMS | {"10-Q", "10-Q/A", "8-K", "8-K/A"}

REVENUE_TAGS = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
    "Revenues",
    "RevenuesNetOfInterestExpense",
    "RegulatedAndUnregulatedOperatingRevenue",
)
NET_INCOME_TAGS = ("NetIncomeLoss", "ProfitLoss")
OPERATING_INCOME_TAGS = ("OperatingIncomeLoss",)
CFO_TAGS = (
    "NetCashProvidedByUsedInOperatingActivities",
    "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
)
CAPEX_TAGS = (
    "PaymentsToAcquirePropertyPlantAndEquipment",
    "PaymentsToAcquireProductiveAssets",
    "PaymentsForAdditionsToPropertyPlantAndEquipment",
)
ASSET_TAGS = ("Assets",)
EQUITY_TAGS = (
    "StockholdersEquity",
    "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
)
CASH_TAGS = (
    "CashAndCashEquivalentsAtCarryingValue",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsIncludingDisposalGroupAndDiscontinuedOperations",
)
DEBT_CURRENT_TAGS = (
    "LongTermDebtCurrent",
    "LongTermDebtAndCapitalLeaseObligationsCurrent",
    "ConvertibleDebtCurrent",
    "DebtCurrent",
    "ShortTermBorrowings",
)
DEBT_NONCURRENT_TAGS = (
    "LongTermDebtNoncurrent",
    "LongTermDebtAndCapitalLeaseObligations",
    "ConvertibleDebtNoncurrent",
    "ConvertibleLongTermNotesPayable",
    "UnsecuredLongTermDebt",
    "LongTermNotesPayable",
    "OtherLongTermDebtNoncurrent",
)
# These include the part that is due within a year. Tags for one part of the debt, such as `SecuredDebt` or a finance
# lease, are left out on purpose: they would hide that the rest is unknown.
DEBT_TOTAL_TAGS = (
    "LongTermDebt",
    "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
    "DebtAndCapitalLeaseObligations",
    "DebtLongtermAndShorttermCombinedAmount",
    "ConvertibleDebt",
    "SeniorNotes",
    "NotesPayable",
    "DebtInstrumentCarryingAmount",
)
INTEREST_TAGS = (
    "InterestExpense",
    "InterestExpenseDebt",
    "InterestExpenseNonoperating",
    "InterestAndDebtExpense",
    "InterestPaidNet",
    "InterestPaid",
)
TAX_TAGS = ("IncomeTaxExpenseBenefit",)
PRETAX_TAGS = ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",)
USED_TAGS = (
    REVENUE_TAGS
    + NET_INCOME_TAGS
    + OPERATING_INCOME_TAGS
    + CFO_TAGS
    + CAPEX_TAGS
    + ASSET_TAGS
    + EQUITY_TAGS
    + CASH_TAGS
    + DEBT_CURRENT_TAGS
    + DEBT_NONCURRENT_TAGS
    + DEBT_TOTAL_TAGS
    + INTEREST_TAGS
    + TAX_TAGS
    + PRETAX_TAGS
)

# An annual figure is at most 15 to 17 months old when the next one is filed. An older one belongs to a tag that the
# company no longer uses.
STALE_FIGURE_DAYS = 550
# Interest above this share of total assets means debt of at least about 5% of assets.
MATERIAL_INTEREST = 0.002

SPECIALIST_MODELS = {"bank", "insurance", "reit"}
# The lowest scores a buy candidate can have and still be called research-qualified.
RESEARCH_MINIMUMS = {"quality": 55, "value": 40, "financial_strength": 45, "earnings": 50}


class SecFundamentalsClient:
    def __init__(
        self,
        *,
        user_agent: str | None = None,
        cache_dir: str | Path | None = None,
        request_interval_seconds: float = 0.15,
    ) -> None:
        self.user_agent = (user_agent or os.getenv("SEC_USER_AGENT", "")).strip()
        if not self.user_agent:
            raise ValueError("SEC_USER_AGENT is required and must include a monitored contact email.")
        self.cache_dir = Path(cache_dir or os.getenv("SEC_CACHE_DIR", "outputs/cache/sec"))
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.request_interval_seconds = request_interval_seconds
        self._last_request_at = 0.0
        self._lookup: dict[str, dict[str, Any]] | None = None

    def research_ticker(self, ticker: str, quote: dict[str, Any]) -> dict[str, Any]:
        return assess_company_facts(ticker, quote, self.submissions(ticker), self.company_facts(ticker))

    def submissions(self, ticker: str, *, max_age_hours: int = 12) -> dict[str, Any]:
        """The company's list of filings, newest first."""
        cik = self._cik(ticker)
        url, name = SEC_SUBMISSIONS_URL.format(cik=cik), f"submissions-{cik:010d}.json"
        return self._cached_json(url, name, ttl_hours=max_age_hours)

    def company_facts(self, ticker: str, *, max_age_hours: int = 22) -> dict[str, Any]:
        """Every figure that the company tagged in its filings."""
        cik = self._cik(ticker)
        url, name = SEC_COMPANY_FACTS_URL.format(cik=cik), f"companyfacts-{cik:010d}.json"
        return self._cached_json(url, name, ttl_hours=max_age_hours)

    def filing_history(self, ticker: str) -> dict[str, Any]:
        """Every value this app uses from a company's filings, each with the day it was filed.

        The full SEC file has several megabytes per company, so only the used part is stored.
        """
        cik = self._cik(ticker)
        path = self.cache_dir / f"filing-history-{cik:010d}.json"
        stored = _read_fresh_json(path, ttl_hours=144)
        if stored is not None:
            return stored
        submissions = self._download_json(SEC_SUBMISSIONS_URL.format(cik=cik))
        facts = self._download_json(SEC_COMPANY_FACTS_URL.format(cik=cik)).get("facts", {}).get("us-gaap", {})
        history = {
            "cik": cik,
            "sic": submissions.get("sic"),
            "sicDescription": submissions.get("sicDescription"),
            "facts": {
                tag: {
                    "units": {
                        "USD": [
                            {key: row[key] for key in ("start", "end", "val", "filed", "form", "fp") if key in row}
                            for row in facts[tag].get("units", {}).get("USD", [])
                        ]
                    }
                }
                for tag in USED_TAGS
                if tag in facts
            },
        }
        _write_json(path, history)
        return history

    def _cik(self, ticker: str) -> int:
        company = self._company_lookup().get(_normalized_ticker(ticker))
        if not company:
            raise LookupError(f"No SEC CIK mapping found for {ticker}.")
        return int(company["cik"])

    def _company_lookup(self) -> dict[str, dict[str, Any]]:
        if self._lookup is not None:
            return self._lookup
        payload = self._cached_json(SEC_TICKER_URL, "company-tickers-exchange.json", ttl_hours=168)
        fields = payload.get("fields", [])
        rows = payload.get("data", [])
        lookup: dict[str, dict[str, Any]] = {}
        for raw in rows:
            if not isinstance(raw, list) or len(raw) != len(fields):
                continue
            row = dict(zip(fields, raw))
            ticker = _normalized_ticker(str(row.get("ticker", "")))
            if ticker:
                lookup[ticker] = row
        self._lookup = lookup
        return self._lookup

    def _cached_json(self, url: str, filename: str, *, ttl_hours: int) -> dict[str, Any]:
        path = self.cache_dir / filename
        payload = _read_fresh_json(path, ttl_hours=ttl_hours)
        if payload is None:
            payload = self._download_json(url)
            _write_json(path, payload)
        return payload

    def _download_json(self, url: str) -> dict[str, Any]:
        payload = json.loads(self.download(url, accept="application/json"))
        if not isinstance(payload, dict):
            raise ValueError(f"SEC endpoint returned an unsupported payload for {url}")
        return payload

    def download(self, url: str, *, accept: str = "*/*") -> bytes:
        elapsed = time.monotonic() - self._last_request_at
        if elapsed < self.request_interval_seconds:
            time.sleep(self.request_interval_seconds - elapsed)
        headers = {
            "User-Agent": self.user_agent,
            "Accept": accept,
            "Accept-Encoding": "gzip, deflate",
        }
        contact = re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", self.user_agent)
        if contact:
            headers["From"] = contact.group(0)
        with httpx.Client(headers=headers, timeout=40.0, follow_redirects=True) as client:
            response = client.get(url)
            self._last_request_at = time.monotonic()
            response.raise_for_status()
            return response.content


def enrich_shortlist_with_sec(
    groups: list[list[dict[str, Any]]],
    *,
    limit_per_group: int = 5,
    client: SecFundamentalsClient | None = None,
) -> dict[str, Any]:
    if limit_per_group <= 0:
        return {"status": "disabled", "researched_count": 0, "failed_count": 0, "note": "SEC deep research is disabled."}
    try:
        sec = client or SecFundamentalsClient()
    except ValueError as exc:
        return {"status": "not_configured", "researched_count": 0, "failed_count": 0, "note": str(exc)}

    researched = 0
    failed = 0
    errors: list[str] = []
    seen: set[str] = set()
    for rows in groups:
        for row in rows[:limit_per_group]:
            ticker = str(row.get("ticker", "")).upper()
            if not ticker or ticker in seen:
                continue
            seen.add(ticker)
            try:
                row["research"] = sec.research_ticker(ticker, row)
                researched += 1
            except Exception as exc:
                failed += 1
                errors.append(f"{ticker}: {str(exc)[:100]}")
                row["research"] = quote_only_research(row, note="SEC filing facts were unavailable for this refresh.")

    status = "available" if researched and not failed else "partial" if researched else "unavailable"
    note = "Deterministic SEC filing analysis; no LLM is used to calculate scores."
    if errors:
        note += f" {failed} ticker(s) fell back to quote-only evidence."
    return {
        "status": status,
        "researched_count": researched,
        "failed_count": failed,
        "note": note,
        "errors": errors[:3],
    }


def quote_only_research(quote: dict[str, Any], *, note: str | None = None) -> dict[str, Any]:
    trend_score = _number(quote.get("score")) or 50.0
    trailing_pe = _positive(quote.get("trailing_pe"))
    forward_pe = _positive(quote.get("forward_pe"))
    eps_growth = _number(quote.get("eps_forward_growth_pct"))
    value_score = _average(
        [
            _score_low(trailing_pe, 10.0, 45.0),
            _score_low(forward_pe, 10.0, 40.0),
        ]
    )
    earnings_score = _average(
        [
            70.0 if quote.get("profitable") else 25.0,
            _score_high(eps_growth, -10.0, 25.0),
        ]
    )
    decision_score = _weighted_average(
        [(trend_score, 0.45), (value_score, 0.25), (earnings_score, 0.30)]
    )
    if quote.get("action") == "sell_avoid":
        decision = "avoid_review"
    elif quote.get("action") == "buy_candidate" and decision_score is not None and decision_score >= 62:
        decision = "research_buy"
    else:
        decision = "wait_watch"
    return {
        "status": "quote_only",
        "decision": decision,
        "decision_label": _decision_label(decision),
        "decision_score": _round(decision_score),
        "confidence": "low",
        "sector": "Unclassified",
        "industry": "SEC classification pending",
        "business_model": "quote_only",
        "valuation_model": "P/E and forward earnings; filing evidence pending",
        "scorecard": {
            "quality": None,
            "value": _round(value_score),
            "financial_strength": None,
            "earnings": _round(earnings_score),
            "trend": _round(trend_score),
        },
        "earnings": {
            "assessment": "Filing review pending",
            "latest_report_form": None,
            "filed_at": None,
            "period_end": None,
            "revenue_growth_yoy_pct": None,
            "net_income_growth_yoy_pct": None,
            "next_earnings_date": quote.get("next_earnings_date"),
        },
        "key_takeaways": [quote.get("reason") or "Price and trend evidence only."],
        "risks": [note or "Low-confidence decision until SEC filing facts are available."],
        "source": {"name": "Market quote snapshot", "url": "https://finance.yahoo.com/"},
    }


def assess_company_facts(
    ticker: str,
    quote: dict[str, Any],
    submissions: dict[str, Any],
    company_facts: dict[str, Any],
    *,
    today: date | None = None,
) -> dict[str, Any]:
    today = today or datetime.now(timezone.utc).date()
    facts = company_facts.get("facts", {}).get("us-gaap", {})
    sic = int(submissions.get("sic") or 0)
    industry = str(submissions.get("sicDescription") or "Unclassified")
    business_model, sector, valuation_model = classify_business_model(sic, industry)

    annual_revenue = _annual_series(facts, REVENUE_TAGS, today)
    annual_income = _annual_series(facts, NET_INCOME_TAGS, today)
    annual_operating_income = _annual_series(facts, OPERATING_INCOME_TAGS, today)
    annual_cfo = _annual_series(facts, CFO_TAGS, today)
    annual_capex = _annual_series(facts, CAPEX_TAGS, today)
    annual_assets = _annual_series(facts, ASSET_TAGS, today)
    annual_equity = _annual_series(facts, EQUITY_TAGS, today)
    annual_cash = _annual_series(facts, CASH_TAGS, today)
    annual_tax = _annual_series(facts, TAX_TAGS, today)
    annual_pretax = _annual_series(facts, PRETAX_TAGS, today)

    revenue = _latest_value(annual_revenue)
    net_income = _latest_value(annual_income)
    operating_income = _latest_value(annual_operating_income)
    cfo = _latest_value(annual_cfo)
    capex = abs(_latest_value(annual_capex) or 0.0) if annual_capex else None
    assets = _latest_value(annual_assets)
    equity = _latest_value(annual_equity)
    # A figure that is missing here stays unknown. Counting it as zero would turn hidden debt into no debt.
    cash = _latest_value(annual_cash)
    debt = _total_debt(facts, annual_assets, today)
    debt_unknown = debt is None and business_model not in SPECIALIST_MODELS | {"financial"}
    market_cap = _positive(quote.get("market_cap"))

    fcf = cfo - capex if cfo is not None and capex is not None else None
    normalized_fcf = _median_fcf(annual_cfo, annual_capex)
    operating_margin = _ratio(operating_income, revenue)
    fcf_margin = _ratio(fcf, revenue)
    fcf_conversion = _ratio(cfo, net_income) if net_income and net_income > 0 else None
    roe = _ratio(net_income, equity) if equity and equity > 0 else None
    equity_to_assets = _ratio(equity, assets) if assets and assets > 0 else None
    debt_to_equity = _ratio(debt, equity) if equity and equity > 0 else None
    net_debt = max(debt - cash, 0.0) if debt is not None and cash is not None else None
    net_debt_to_fcf = _ratio(net_debt, fcf) if fcf and fcf > 0 else None
    fcf_yield = _ratio(fcf, market_cap)
    normalized_fcf_yield = _ratio(normalized_fcf, market_cap)
    tax_rate = _bounded_ratio(_latest_value(annual_tax), _latest_value(annual_pretax), 0.0, 0.35) or 0.21
    roic_proxy = None
    if None not in (operating_income, debt, equity, cash) and debt + equity - cash > 0:
        roic_proxy = operating_income * (1.0 - tax_rate) / (debt + equity - cash)

    revenue_growth = _period_growth(facts, REVENUE_TAGS, today)
    income_growth = _period_growth(facts, NET_INCOME_TAGS, today)
    filing = _latest_earnings_filing(submissions)
    earnings_score = _earnings_score(revenue_growth, income_growth, filing, quote, today)
    quality_score = _quality_score(business_model, operating_margin, fcf_margin, fcf_conversion, roe, roic_proxy, revenue_growth)
    strength_score = _strength_score(
        business_model, debt_to_equity, net_debt_to_fcf, equity_to_assets, cash, debt
    )
    value_score = _value_score(
        business_model,
        _positive(quote.get("trailing_pe")),
        _positive(quote.get("forward_pe")),
        _positive(quote.get("price_to_book")),
        fcf_yield,
        normalized_fcf_yield,
    )
    trend_score = _number(quote.get("score")) or 50.0
    decision_score = _weighted_average(
        [
            (quality_score, 0.27),
            (value_score, 0.23),
            (strength_score, 0.17),
            (earnings_score, 0.18),
            (trend_score, 0.15),
        ]
    )
    decision = _research_decision(
        quote.get("action"),
        decision_score,
        quality_score,
        value_score,
        strength_score,
        earnings_score,
        business_model,
        revenue_growth is not None or income_growth is not None,
    )
    assessment = _earnings_assessment(revenue_growth, income_growth, net_income)
    days_since_filing = _days_since(filing.get("filed_at"), today) if filing else None
    specialist = business_model in SPECIALIST_MODELS
    confidence = "high" if not specialist and days_since_filing is not None and days_since_filing <= 180 else "medium"
    if not annual_revenue or not annual_income or debt_unknown or specialist:
        confidence = "medium" if annual_income else "low"

    metrics = {
        "operating_margin_pct": _percent(operating_margin),
        "fcf_margin_pct": _percent(fcf_margin),
        "fcf_yield_pct": _percent(fcf_yield),
        "normalized_fcf_yield_pct": _percent(normalized_fcf_yield),
        "roe_pct": _percent(roe),
        "roic_proxy_pct": _percent(roic_proxy),
        "debt_to_equity": _round(debt_to_equity, 2),
        "net_debt_to_fcf": _round(net_debt_to_fcf, 2),
        "equity_to_assets_pct": _percent(equity_to_assets),
    }
    takeaways = _takeaways(
        business_model, assessment, revenue_growth, income_growth, metrics, quote, valuation_model
    )
    risks = _risks(business_model, metrics, quote, assessment, debt_unknown)
    return {
        "status": "sec_fundamentals",
        "decision": decision,
        "decision_label": _decision_label(decision),
        "decision_score": _round(decision_score),
        "confidence": confidence,
        "sector": sector,
        "industry": industry,
        "sic": sic,
        "business_model": business_model,
        "valuation_model": valuation_model,
        "scorecard": {
            "quality": _round(quality_score),
            "value": _round(value_score),
            "financial_strength": _round(strength_score),
            "earnings": _round(earnings_score),
            "trend": _round(trend_score),
        },
        "earnings": {
            "assessment": assessment,
            "latest_report_form": filing.get("form") if filing else None,
            "filed_at": filing.get("filed_at") if filing else None,
            "period_end": filing.get("period_end") if filing else None,
            "report_url": filing.get("url") if filing else None,
            "revenue_growth_yoy_pct": _round(revenue_growth),
            "net_income_growth_yoy_pct": _round(income_growth),
            "next_earnings_date": quote.get("next_earnings_date"),
        },
        "metrics": metrics,
        "key_takeaways": takeaways[:3],
        "risks": risks[:2],
        "source": {
            "name": "SEC EDGAR company facts and filings",
            "url": f"https://www.sec.gov/edgar/browse/?CIK={int(company_facts.get('cik') or 0):010d}",
            "as_of": filing.get("filed_at") if filing else None,
        },
        "methodology_note": "Scores use standardized filing facts and sector-aware thresholds; specialist bank, insurer, and REIT metrics remain review gates.",
    }


def classify_business_model(sic: int, industry: str = "") -> tuple[str, str, str]:
    description = industry.lower()
    if sic == 6798 or "real estate investment trust" in description:
        return "reit", "Real Estate", "P/FFO, AFFO growth, leverage and occupancy; SEC score is preliminary"
    if 6020 <= sic <= 6099 or "bank" in description:
        return "bank", "Financials", "P/B and P/E relative to ROE, credit quality and regulatory capital"
    if 6300 <= sic <= 6411 or "insurance" in description:
        return "insurance", "Financials", "P/B and earnings relative to ROE, reserves and underwriting quality"
    if 6000 <= sic <= 6799:
        return "financial", "Financials", "P/B, P/E, ROE and balance-sheet resilience"
    if 7370 <= sic <= 7379 or "software" in description:
        return "software", "Technology", "Revenue growth, FCF margin and forward P/E; dilution remains a review gate"
    if 3570 <= sic <= 3579 or 3670 <= sic <= 3679:
        return "technology", "Technology", "ROIC, margins, FCF yield, growth and forward P/E"
    if 1300 <= sic <= 1399 or sic == 2911 or 4610 <= sic <= 4619 or "petroleum" in description or "oil" in description:
        return "energy", "Energy", "Normalized multi-year FCF yield, balance sheet and cycle resilience"
    if 4900 <= sic <= 4999:
        return "utility", "Utilities", "Earnings stability, leverage, dividend capacity and rate-base economics"
    if 2830 <= sic <= 2836 or 3840 <= sic <= 3851 or 8000 <= sic <= 8099:
        return "healthcare", "Healthcare", "Pipeline/product durability, margins, FCF and balance-sheet runway"
    return "operating_company", "Other", "ROIC, FCF yield, margins, growth and balance-sheet resilience"


def _annual_series(facts: dict[str, Any], tags: tuple[str, ...], today: date) -> list[dict[str, Any]]:
    """The newest yearly figures, newest first, from the tag that the company uses now.

    Companies change tags. Many reported `SalesRevenueNet` until 2018 and `Revenues` since, and the old figures stay
    in the SEC file for good.
    """
    best: list[dict[str, Any]] = []
    for tag in tags:
        candidates: dict[str, dict[str, Any]] = {}
        for row in facts.get(tag, {}).get("units", {}).get("USD", []):
            if row.get("form") not in ANNUAL_FORMS or row.get("fp") != "FY" or not row.get("end"):
                continue
            if row.get("start"):
                try:
                    duration = (date.fromisoformat(row["end"]) - date.fromisoformat(row["start"])).days
                except ValueError:
                    continue
                if duration < 250:
                    continue
            existing = candidates.get(row["end"])
            if existing is None or str(row.get("filed", "")) > str(existing.get("filed", "")):
                candidates[row["end"]] = row
        series = sorted(candidates.values(), key=lambda item: item["end"], reverse=True)[:5]
        if series and (not best or series[0]["end"] > best[0]["end"]):
            best = series
    return best if best and _is_current(date.fromisoformat(best[0]["end"]), today) else []


def _total_debt(facts: dict[str, Any], annual_assets: list[dict[str, Any]], today: date) -> float | None:
    """What the company owed on the day of its newest yearly balance sheet.

    Companies use different tags, and some tags cover only a part of the debt, so the largest reading counts. None when
    the company pays interest but no long-term tag has a figure for that day.
    """
    if not annual_assets:
        return None
    balance_day = annual_assets[0]["end"]

    def largest(tags: tuple[str, ...]) -> float | None:
        rows = [row for tag in tags for row in _annual_series(facts, (tag,), today) if row["end"] == balance_day]
        return max((value for row in rows if (value := _number(row.get("val"))) is not None), default=None)

    short_term, long_term, total = map(largest, (DEBT_CURRENT_TAGS, DEBT_NONCURRENT_TAGS, DEBT_TOTAL_TAGS))
    if long_term is not None or total is not None:
        return max((long_term or 0.0) + (short_term or 0.0), total or 0.0)
    interest = abs(_latest_value(_annual_series(facts, INTEREST_TAGS, today)) or 0.0)
    if interest > (_latest_value(annual_assets) or 0.0) * MATERIAL_INTEREST:
        return None
    return short_term or 0.0


def _period_growth(facts: dict[str, Any], tags: tuple[str, ...], today: date) -> float | None:
    """Growth of the newest reported year or quarter over the same period one year earlier.

    Periods are matched by their dates. The SEC's own `frame` labels would not work for a past date: a label moves to
    the newest filing that repeats a figure, so most figures known back then no longer carry one. It can even move to
    a proxy statement, which is not a report.
    """
    figures = [_figures_by_period(facts, tag) for tag in tags]
    periods = [period for known in figures for period in known]
    if not periods:
        return None
    length, end = max(periods, key=lambda period: (period[1], period[0] == "year"))
    if not _is_current(end, today):
        return None
    for known in figures:
        earlier = [period for period in known if period[0] == length and 350 <= (end - period[1]).days <= 380]
        if (length, end) not in known or not earlier:
            continue
        year_ago = min(earlier, key=lambda period: abs((end - period[1]).days - 365))
        current, previous = _number(known[(length, end)].get("val")), _number(known[year_ago].get("val"))
        if current is not None and previous is not None and previous > 0:
            return (current / previous - 1.0) * 100.0
    return None


def _figures_by_period(facts: dict[str, Any], tag: str) -> dict[tuple[str, date], dict[str, Any]]:
    """Each reported year and quarter, in the version filed last."""
    known: dict[tuple[str, date], dict[str, Any]] = {}
    for row in facts.get(tag, {}).get("units", {}).get("USD", []):
        period = _reported_period(row)
        if period is None:
            continue
        existing = known.get(period)
        if existing is None or str(row.get("filed", "")) > str(existing.get("filed", "")):
            known[period] = row
    return known


def _is_current(end: date, today: date) -> bool:
    return (today - end).days <= STALE_FIGURE_DAYS


def _reported_period(row: dict[str, Any]) -> tuple[str, date] | None:
    """The year or quarter that a reported figure covers, with its last day.

    None for year-to-date figures, for the trailing twelve months that some companies add to a quarterly report, and
    for documents that are not reports.
    """
    try:
        start, end = date.fromisoformat(row["start"]), date.fromisoformat(row["end"])
    except (KeyError, TypeError, ValueError):
        return None
    days = (end - start).days
    if 330 <= days <= 400 and row.get("form") in ANNUAL_FORMS:
        return "year", end
    if 60 <= days <= 120 and row.get("form") in PERIODIC_FORMS:
        return "quarter", end
    return None


def _latest_earnings_filing(submissions: dict[str, Any]) -> dict[str, Any]:
    recent = submissions.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    candidates: list[dict[str, Any]] = []
    for index, form in enumerate(forms):
        items = _at(recent.get("items", []), index) or ""
        is_earnings_8k = form in {"8-K", "8-K/A"} and "2.02" in items
        if form not in ANNUAL_FORMS | {"10-Q", "10-Q/A"} and not is_earnings_8k:
            continue
        accession = str(_at(recent.get("accessionNumber", []), index) or "")
        document = str(_at(recent.get("primaryDocument", []), index) or "")
        cik = int(submissions.get("cik") or 0)
        accession_path = accession.replace("-", "")
        url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession_path}/{document}" if accession and document else None
        candidates.append(
            {
                "form": form,
                "filed_at": _at(recent.get("filingDate", []), index),
                "period_end": _at(recent.get("reportDate", []), index),
                "url": url,
            }
        )
    return max(candidates, key=lambda item: str(item.get("filed_at", ""))) if candidates else {}


def _quality_score(
    model: str,
    operating_margin: float | None,
    fcf_margin: float | None,
    fcf_conversion: float | None,
    roe: float | None,
    roic: float | None,
    revenue_growth: float | None,
) -> float | None:
    if model in {"bank", "insurance", "financial"}:
        return _average([_score_high(_percent(roe), 4.0, 18.0), _score_high(revenue_growth, -5.0, 15.0)])
    if model == "software":
        return _average(
            [
                _score_high(_percent(fcf_margin), -5.0, 30.0),
                _score_high(_percent(operating_margin), -10.0, 30.0),
                _score_high(revenue_growth, 0.0, 25.0),
                _score_high(_percent(roic), 0.0, 25.0),
            ]
        )
    return _average(
        [
            _score_high(_percent(operating_margin), 0.0, 25.0),
            _score_high(_percent(fcf_margin), 0.0, 20.0),
            _score_high(fcf_conversion, 0.5, 1.5),
            _score_high(_percent(roic), 0.0, 20.0),
        ]
    )


def _strength_score(
    model: str,
    debt_to_equity: float | None,
    net_debt_to_fcf: float | None,
    equity_to_assets: float | None,
    cash: float | None,
    debt: float | None,
) -> float | None:
    if model in {"bank", "insurance", "financial"}:
        return _average([_score_high(_percent(equity_to_assets), 4.0, 14.0)])
    return _average(
        [
            _score_low(debt_to_equity, 0.2, 2.2),
            _score_low(net_debt_to_fcf, 0.0, 4.0),
            _score_high(2.0 if debt == 0 else _ratio(cash, debt), 0.1, 1.2),
        ]
    )


def _value_score(
    model: str,
    trailing_pe: float | None,
    forward_pe: float | None,
    price_to_book: float | None,
    fcf_yield: float | None,
    normalized_fcf_yield: float | None,
) -> float | None:
    if model in {"bank", "insurance", "financial"}:
        return _average([_score_low(trailing_pe, 8.0, 28.0), _score_low(price_to_book, 0.8, 3.5)])
    yield_input = normalized_fcf_yield if model == "energy" else fcf_yield
    pe_high = 55.0 if model in {"software", "technology"} else 35.0
    return _average(
        [
            _score_low(forward_pe, 12.0, pe_high),
            _score_low(trailing_pe, 10.0, pe_high + 10.0),
            _score_high(_percent(yield_input), 1.0, 7.0),
        ]
    )


def _earnings_score(
    revenue_growth: float | None,
    income_growth: float | None,
    filing: dict[str, Any],
    quote: dict[str, Any],
    today: date,
) -> float | None:
    recency = _days_since(filing.get("filed_at"), today) if filing else None
    recency_score = 85.0 if recency is not None and recency <= 120 else 65.0 if recency is not None and recency <= 220 else 40.0
    return _average(
        [
            _score_high(revenue_growth, -10.0, 20.0),
            _score_high(income_growth, -25.0, 30.0),
            _score_high(_number(quote.get("eps_forward_growth_pct")), -10.0, 25.0),
            recency_score,
        ]
    )


def _research_decision(
    action: Any,
    decision_score: float | None,
    quality: float | None,
    value: float | None,
    strength: float | None,
    earnings: float | None,
    model: str,
    has_comparable_earnings: bool,
) -> str:
    if action == "sell_avoid" or (decision_score is not None and decision_score < 40):
        return "avoid_review"
    if model in SPECIALIST_MODELS and action == "buy_candidate":
        return "specialist_review"
    if action == "buy_candidate" and not has_comparable_earnings:
        return "wait_for_earnings"
    if (
        action == "buy_candidate"
        and (decision_score or 0) >= 66
        and (quality or 0) >= RESEARCH_MINIMUMS["quality"]
        and (value or 0) >= RESEARCH_MINIMUMS["value"]
        and (strength or 0) >= RESEARCH_MINIMUMS["financial_strength"]
        and (earnings or 0) >= RESEARCH_MINIMUMS["earnings"]
    ):
        return "research_buy"
    if (quality or 0) >= 60 and (value or 0) < 40:
        return "wait_for_value"
    if (earnings or 0) < 40:
        return "wait_for_earnings"
    return "hold_watch"


def _earnings_assessment(revenue_growth: float | None, income_growth: float | None, net_income: float | None) -> str:
    if net_income is not None and net_income < 0:
        return "Loss-making; thesis requires stronger evidence"
    if revenue_growth is None and income_growth is None:
        return "Insufficient comparable filing history"
    if (revenue_growth or 0) >= 5 and (income_growth or 0) >= 5:
        return "Growth and earnings improved"
    if (revenue_growth or 0) < 0 and (income_growth or 0) < 0:
        return "Revenue and earnings weakened"
    return "Mixed earnings report"


def _takeaways(
    model: str,
    assessment: str,
    revenue_growth: float | None,
    income_growth: float | None,
    metrics: dict[str, Any],
    quote: dict[str, Any],
    valuation_model: str,
) -> list[str]:
    rows = [assessment]
    growth_parts = []
    if revenue_growth is not None:
        growth_parts.append(f"revenue {revenue_growth:+.1f}% YoY")
    if income_growth is not None:
        growth_parts.append(f"net income {income_growth:+.1f}% YoY")
    if growth_parts:
        rows.append("Latest comparable period: " + ", ".join(growth_parts) + ".")
    if model in {"bank", "insurance", "financial"}:
        roe = metrics.get("roe_pct")
        pb = _positive(quote.get("price_to_book"))
        if roe is not None or pb is not None:
            rows.append(f"Financial lens: ROE {roe if roe is not None else 'n/a'}%, P/B {pb if pb is not None else 'n/a'}x.")
    else:
        fcf_yield = metrics.get("normalized_fcf_yield_pct") if model == "energy" else metrics.get("fcf_yield_pct")
        roic = metrics.get("roic_proxy_pct")
        if fcf_yield is not None or roic is not None:
            rows.append(f"Cash-return lens: FCF yield {fcf_yield if fcf_yield is not None else 'n/a'}%, ROIC proxy {roic if roic is not None else 'n/a'}%.")
    if len(rows) < 3:
        rows.append(valuation_model + ".")
    return rows


def _risks(
    model: str, metrics: dict[str, Any], quote: dict[str, Any], assessment: str, debt_unknown: bool
) -> list[str]:
    risks: list[str] = []
    if debt_unknown:
        risks.append("Debt could not be read from the filing data. Check the balance sheet before acting.")
    if model == "bank":
        risks.append("Confirm CET1 capital, charge-offs and deposit funding before acting.")
    elif model == "insurance":
        risks.append("Confirm reserve adequacy and combined ratio before acting.")
    elif model == "reit":
        risks.append("Confirm FFO/AFFO, occupancy and debt maturities before acting.")
    elif model == "software":
        risks.append("Confirm stock-based compensation, dilution and recurring-revenue durability.")
    elif model == "energy":
        risks.append("Low P/E can reflect peak-cycle commodity earnings; normalized cash flow controls the decision.")
    pe = _positive(quote.get("forward_pe")) or _positive(quote.get("trailing_pe"))
    if pe is not None and pe > 45:
        risks.append(f"Valuation is demanding at approximately {pe:.1f}x earnings.")
    debt_to_equity = metrics.get("debt_to_equity")
    if debt_to_equity is not None and debt_to_equity > 2:
        risks.append(f"Debt-to-equity is elevated at {debt_to_equity:.1f}x.")
    if "weakened" in assessment.lower():
        risks.append("Do not treat the price decline as a dip until operating deterioration stabilizes.")
    if not risks:
        risks.append("Review company-specific competition, management and concentration before sizing a position.")
    return risks


def _median_fcf(cfo: list[dict[str, Any]], capex: list[dict[str, Any]]) -> float | None:
    cfo_by_end = {row["end"]: _number(row.get("val")) for row in cfo}
    capex_by_end = {row["end"]: abs(_number(row.get("val")) or 0.0) for row in capex}
    values = [value - capex_by_end[end] for end, value in cfo_by_end.items() if value is not None and end in capex_by_end]
    return statistics.median(values[:3]) if values else None


def _decision_label(decision: str) -> str:
    return {
        "research_buy": "Research-qualified",
        "hold_watch": "Hold / watch",
        "wait_watch": "Wait / watch",
        "wait_for_value": "Wait for value",
        "wait_for_earnings": "Wait for earnings",
        "specialist_review": "Specialist review",
        "avoid_review": "Avoid / sell review",
    }.get(decision, "Needs review")


def _normalized_ticker(ticker: str) -> str:
    return ticker.strip().upper().replace(".", "-")


def _latest_value(series: list[dict[str, Any]]) -> float | None:
    return _number(series[0].get("val")) if series else None


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator in {None, 0}:
        return None
    return numerator / denominator


def _bounded_ratio(numerator: float | None, denominator: float | None, low: float, high: float) -> float | None:
    value = _ratio(numerator, denominator)
    return min(max(value, low), high) if value is not None else None


def _score_high(value: float | None, low: float, high: float) -> float | None:
    if value is None:
        return None
    if high <= low:
        return 50.0
    return min(max((value - low) / (high - low) * 100.0, 0.0), 100.0)


def _score_low(value: float | None, low: float, high: float) -> float | None:
    score = _score_high(value, low, high)
    return 100.0 - score if score is not None else None


def _average(values: list[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return sum(present) / len(present) if present else None


def _weighted_average(values: list[tuple[float | None, float]]) -> float | None:
    present = [(value, weight) for value, weight in values if value is not None]
    weight_sum = sum(weight for _, weight in present)
    return sum(value * weight for value, weight in present) / weight_sum if weight_sum else None


def _positive(value: Any) -> float | None:
    number = _number(value)
    return number if number is not None and number > 0 else None


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and number not in {float("inf"), float("-inf")} else None


def _round(value: float | None, digits: int = 1) -> float | None:
    return round(value, digits) if value is not None else None


def _percent(value: float | None) -> float | None:
    return _round(value * 100.0) if value is not None else None


def _days_since(value: Any, today: date) -> int | None:
    if not value:
        return None
    try:
        return (today - date.fromisoformat(str(value))).days
    except ValueError:
        return None


def _read_fresh_json(path: Path, *, ttl_hours: int) -> dict[str, Any] | None:
    if not path.exists() or time.time() - path.stat().st_mtime >= ttl_hours * 3600:
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload), encoding="utf-8")
    temporary.replace(path)


def _at(values: list[Any], index: int) -> Any:
    return values[index] if index < len(values) else None
