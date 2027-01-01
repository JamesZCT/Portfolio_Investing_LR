"""A review of each company's newest earnings report, made by rules from its SEC filings.

It keeps three kinds of evidence apart: figures that the company filed, figures calculated from them, and the company's
own words. Each has the address of its document. Nothing here changes a score, a signal or a position size.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
import re
from typing import Any

import httpx

from .earnings_documents import (
    SEVERE_RISK,
    capital_allocation,
    compares_with_annual_report,
    exhibits,
    guidance,
    is_earnings_release,
    risk_changes,
    specialist_checks,
)
from .filing_text import Paragraph, paragraphs
from .sec_fundamentals import (
    CAPEX_TAGS,
    CASH_TAGS,
    CFO_TAGS,
    DEBT_CURRENT_TAGS,
    DEBT_NONCURRENT_TAGS,
    DEBT_TOTAL_TAGS,
    NET_INCOME_TAGS,
    OPERATING_INCOME_TAGS,
    REVENUE_TAGS,
    SecFundamentalsClient,
    classify_business_model,
)


# Raise this when the method changes. Stored reviews of an older version are then made again.
VERSION = 1
BUYBACK_TAGS = ("PaymentsForRepurchaseOfCommonStock", "PaymentsForRepurchaseOfEquity")
DIVIDEND_TAGS = ("PaymentsOfDividends", "PaymentsOfDividendsCommonStock", "PaymentsOfOrdinaryDividends")
STOCK_PAY_TAGS = ("ShareBasedCompensation", "AllocatedShareBasedCompensationExpense")
PROVISION_TAGS = (
    "ProvisionForLoanLeaseAndOtherLosses",
    "ProvisionForLoanAndLeaseLosses",
    "FinancingReceivableExcludingAccruedInterestCreditLossExpenseReversal",
)
RECEIVABLES_TAGS = ("AccountsReceivableNetCurrent",)
INVENTORY_TAGS = ("InventoryNet",)
# A day-old list would bring back the report before the newest one, and replace the review that another machine made.
MAX_AGE_HOURS = 1
# In percent. A smaller change says little.
REVENUE_FALL = -2
# Payouts that are only a little above the cash of the same months are no news.
PAYOUTS_ABOVE_CASH = 1.05
# Cash flow and debt mean something else for a business whose goods are money or property.
WITHOUT_CASH_CHECKS = {"bank", "insurance", "financial", "reit"}


@dataclass(frozen=True)
class Filing:
    form: str
    accession: str
    filed: str
    period_end: str
    folder: str
    url: str


@dataclass(frozen=True)
class Figure:
    """A filed value and the one it is compared with. `days` is 0 for a balance."""

    value: float
    before: float | None
    days: int
    before_end: str | None
    tags: tuple[str, ...]

    @property
    def change(self) -> float | None:
        return (self.value / self.before - 1) * 100 if self.before is not None and self.before > 0 else None


def update_reviews(
    tickers: Iterable[str], client: SecFundamentalsClient, stored: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Review the companies that filed something new, and keep the stored review of the others."""
    stored = stored if stored and stored.get("version") == VERSION else {}
    known = {review["ticker"]: review for review in stored.get("companies", [])}
    companies, problems = [], []
    for ticker in dict.fromkeys(tickers):
        try:
            companies.append(review_company(ticker, client, known.get(ticker)))
        except (LookupError, ValueError, httpx.HTTPError) as exc:
            problems.append({"ticker": ticker, "problem": str(exc)[:200]})
            if ticker in known:
                companies.append(known[ticker])
    companies.sort(key=lambda review: review["report"]["filed"], reverse=True)
    if stored and (companies, problems) == (stored.get("companies"), stored.get("problems")):
        # The same file again, so that this run cannot replace what another one writes at the same time.
        return stored
    return {
        "version": VERSION,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "companies": companies,
        "problems": problems,
    }


def review_company(ticker: str, client: SecFundamentalsClient, known: dict[str, Any] | None = None) -> dict[str, Any]:
    submissions = client.submissions(ticker, max_age_hours=MAX_AGE_HOURS)
    report, annual_report, release = find_filings(submissions)
    if report is None:
        raise LookupError(f"{ticker} has filed no 10-Q or 10-K.")
    # Figures can reach the SEC's data set after the report itself, so a review without them is made again.
    if known and known["figures"] and _accessions(known) == (report.accession, release and release.accession):
        return known

    def read(url: str) -> list[Paragraph]:
        return paragraphs(client.download(url).decode("utf-8", errors="replace"))

    release_url, release_text = _release(release, client, read) if release else (None, [])
    report_text = read(report.url)
    needs_annual_report = annual_report is not None and compares_with_annual_report(report_text)
    return build_review(
        ticker,
        submissions,
        client.company_facts(ticker, max_age_hours=MAX_AGE_HOURS).get("facts", {}).get("us-gaap", {}),
        report_text,
        read(annual_report.url) if annual_report and needs_annual_report else None,
        release_url,
        release_text,
    )


def find_filings(submissions: dict[str, Any]) -> tuple[Filing | None, Filing | None, Filing | None]:
    """The newest quarterly or annual report, the annual report before it, and the newest earnings release."""
    recent = submissions.get("filings", {}).get("recent", {})
    names = ("form", "accessionNumber", "filingDate", "reportDate", "primaryDocument", "items")
    cik = int(submissions.get("cik") or 0)
    report = annual_report = release = None
    for form, accession, filed, period_end, document, items in zip(*(recent.get(name, []) for name in names)):
        folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}"
        filing = Filing(form, accession, filed, period_end, folder, f"{folder}/{document}")
        if form in {"10-K", "10-Q"} and report is None:
            report = filing
        elif form == "10-K" and annual_report is None:
            annual_report = filing
        elif form == "8-K" and "2.02" in items and release is None:
            release = filing
    return report, annual_report, release


def build_review(
    ticker: str,
    submissions: dict[str, Any],
    facts: dict[str, Any],
    report_text: list[Paragraph],
    annual_report_text: list[Paragraph] | None,
    release_url: str | None,
    release_text: list[Paragraph],
) -> dict[str, Any]:
    report, annual_report, release = find_filings(submissions)
    assert report is not None
    industry = str(submissions.get("sicDescription") or "")
    model = classify_business_model(int(submissions.get("sic") or 0), industry)[0]
    filed = FiledFigures(facts, report.accession, annual_report.period_end if annual_report else None)
    figures = _figures(filed, model)
    growth_before = _growth_of_last_year(facts, report, annual_report)
    risks = risk_changes(report_text, annual_report_text)
    checks = _run_checks(filed, model, growth_before, risks)
    return {
        "ticker": ticker,
        "name": submissions.get("name"),
        "business_model": model,
        "report": asdict(report),
        "annual_report": asdict(annual_report) if annual_report and annual_report_text else None,
        "release": {**asdict(release), "url": release_url} if release else None,
        "release_is_newer": bool(release and release.filed > report.filed),
        "takeaway": _takeaway(figures, report.form, growth_before),
        "risk": checks.warnings[0]["text"] if checks.warnings else _no_warning(checks.run if figures else 0),
        "warnings": checks.warnings,
        "checks_run": checks.run,
        "figures": figures,
        "statements": [{"topic": "guidance", **said} for said in guidance(release_text)]
        + [{"topic": "capital", **said} for said in capital_allocation(release_text)],
        "specialist_checks": specialist_checks(release_text, model),
        "risk_factors": risks,
        "reading": None,
    }


class FiledFigures:
    """The figures of one filing. A report repeats the year before, so both sides of a comparison come from it."""

    def __init__(self, facts: dict[str, Any], accession: str, year_end: str | None = None) -> None:
        self._rows = {
            (tag, unit): kept
            for tag, entry in facts.items()
            for unit, rows in entry.get("units", {}).items()
            if (kept := [row for row in rows if row.get("accn") == accession])
        }
        income = [row for tag in NET_INCOME_TAGS for row in self._rows.get((tag, "USD"), []) if row.get("start")]
        self.end = max((row["end"] for row in income), default="")
        lengths = [days for row in income if row["end"] == self.end and 60 <= (days := _days(row)) <= 400]
        # Quarterly reports show profit for the quarter, and cash flow only for the year so far.
        self.period, self.year_to_date = min(lengths, default=0), max(lengths, default=0)
        balances = {row["end"] for row in self._rows.get(("Assets", "USD"), []) if row["end"] < self.end}
        self.balance_before = year_end if year_end in balances else max(balances, default=None)

    def over(
        self, tags: tuple[str, ...], unit: str = "USD", *, days: int | None = None, largest: bool = False
    ) -> Figure | None:
        """What happened in the period that ends with the report: its shortest one, unless `days` names the length."""
        found = [figure for tag in tags if (figure := self._over(tag, unit, days or self.period))]
        if not found:
            return None
        if largest:
            return max(found, key=lambda figure: figure.value)
        return next((figure for figure in found if figure.before is not None), found[0])

    def at(self, tags: tuple[str, ...]) -> Figure | None:
        """What was there on the last day, compared with the end of the last fiscal year."""
        for tag in tags:
            value, before = self._balance(tag, self.end), self._balance(tag, self.balance_before)
            if value is not None:
                return Figure(value, before, 0, self.balance_before, (tag,))
        return None

    def debt(self) -> Figure | None:
        """Companies tag different parts of their debt, so the largest reading counts."""
        value, before = self._debt(self.end), self._debt(self.balance_before)
        return Figure(value, before, 0, self.balance_before, ("LongTermDebt and related tags",)) if value is not None else None

    def _over(self, tag: str, unit: str, days: int) -> Figure | None:
        rows = [row for row in self._rows.get((tag, unit), []) if row.get("start") and abs(_days(row) - days) <= 10]
        current = next((row for row in rows if row["end"] == self.end), None)
        if current is None or not days:
            return None
        earlier = [row for row in rows if 350 <= _days_between(row["end"], self.end) <= 380]
        before = earlier[0] if earlier else None
        return Figure(
            float(current["val"]), float(before["val"]) if before else None, _days(current), before and before["end"], (tag,)
        )

    def _balance(self, tag: str, day: str | None) -> float | None:
        rows = [row for row in self._rows.get((tag, "USD"), []) if not row.get("start") and row["end"] == day]
        return float(rows[0]["val"]) if rows else None

    def _debt(self, day: str | None) -> float | None:
        def largest(tags: tuple[str, ...]) -> float | None:
            return max((value for tag in tags if (value := self._balance(tag, day)) is not None), default=None)

        short_term, long_term, total = map(largest, (DEBT_CURRENT_TAGS, DEBT_NONCURRENT_TAGS, DEBT_TOTAL_TAGS))
        if long_term is None and total is None:
            return None
        return max((long_term or 0.0) + (short_term or 0.0), total or 0.0)


def _figures(filed: FiledFigures, model: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def add(name: str, figure: Figure | None, unit: str = "usd", kind: str = "reported") -> None:
        if figure is None:
            return
        before = figure.before
        change = (figure.value - before if before is not None else None) if unit == "percent" else figure.change
        rows.append(
            {
                "id": name,
                # More digits than anyone shows, because rounding twice can turn 22.846% into 22.9%.
                "value": round(figure.value, 4),
                "before": round(before, 4) if before is not None else None,
                "change": round(change, 4) if change is not None else None,
                "unit": unit,
                "weeks": round((figure.days + 1) / 7) if figure.days else 0,
                "before_end": figure.before_end,
                "kind": kind,
                "tags": list(figure.tags),
            }
        )

    revenue = _revenue(filed, model)
    add("revenue", revenue)
    add("operating_margin", _share(filed.over(OPERATING_INCOME_TAGS), revenue), "percent", "calculated")
    add("net_income", filed.over(NET_INCOME_TAGS))
    add("diluted_eps", filed.over(("EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"), "USD/shares"), "usd_per_share")
    if model == "bank":
        add("net_interest_income", filed.over(("InterestIncomeExpenseNet",)))
        add("credit_provision", filed.over(PROVISION_TAGS))
    if model not in WITHOUT_CASH_CHECKS:
        add("operating_cash_flow", filed.over(CFO_TAGS, days=filed.year_to_date))
        add("capital_spending", filed.over(CAPEX_TAGS, days=filed.year_to_date))
        add("free_cash_flow", _free_cash_flow(filed), kind="calculated")
    add("buybacks", filed.over(BUYBACK_TAGS, days=filed.year_to_date))
    add("dividends", filed.over(DIVIDEND_TAGS, days=filed.year_to_date))
    add("stock_pay", filed.over(STOCK_PAY_TAGS, days=filed.year_to_date))
    add("diluted_shares", filed.over(("WeightedAverageNumberOfDilutedSharesOutstanding",), "shares"), "shares")
    if model not in {"bank", "insurance", "financial"}:
        add("debt", filed.debt(), kind="calculated")
        add("cash", filed.at(CASH_TAGS))
        add("receivables", filed.at(RECEIVABLES_TAGS))
        add("inventory", filed.at(INVENTORY_TAGS))
    return rows


class Checks:
    """Rules that flag a figure. A rule counts as run only when the filing has the figures that it needs."""

    def __init__(self) -> None:
        self.run = 0
        self.warnings: list[dict[str, Any]] = []

    def add(self, name: str, raised: bool, en: str, zh: str) -> None:
        self.run += 1
        if raised:
            self.warnings.append({"id": name, "text": {"en": en, "zh": zh}})


def _run_checks(filed: FiledFigures, model: str, growth_before: float | None, risks: dict[str, Any]) -> Checks:
    """All rules, the most serious first."""
    checks = Checks()
    compared = risks["status"] in {"new_risks", "no_new_risks", "unchanged"}
    severe = [risk for risk in risks["new"] if re.search(SEVERE_RISK, risk, re.IGNORECASE)]
    if compared:
        heading = _shortened(severe[0]) if severe else ""
        checks.add("severe_risk", bool(severe), f"New in the risk section: “{heading}”", f"风险部分新增：“{heading}”")
    revenue = _revenue(filed, model)
    _check_income(checks, filed, model, revenue)
    if model not in WITHOUT_CASH_CHECKS:
        _check_cash(checks, filed, revenue)
    sales = revenue.change if revenue else None
    if sales is not None and growth_before is not None:
        checks.add(
            "slower_growth",
            # A fall has its own warning.
            growth_before - sales >= 5 and sales > REVENUE_FALL,
            f"Revenue growth slowed to {_signed(sales)}%, from {_signed(growth_before)}% in the fiscal year before.",
            f"营收增速放缓至 {_signed(sales)}%，上一财年为 {_signed(growth_before)}%。",
        )
    shares = filed.over(("WeightedAverageNumberOfDilutedSharesOutstanding",), "shares")
    if shares and shares.change is not None:
        checks.add(
            "dilution",
            shares.change >= 2,
            f"The share count rose {shares.change:.1f}%, so each share owns less of the company.",
            f"股数增加 {shares.change:.1f}%，每股对应的份额被摊薄。",
        )
    stock_pay = _share(filed.over(STOCK_PAY_TAGS, days=filed.year_to_date), _revenue(filed, model, filed.year_to_date))
    if stock_pay:
        checks.add(
            "stock_pay",
            stock_pay.value >= 10,
            f"Pay in shares was {stock_pay.value:.0f}% of revenue.",
            f"以股票支付的薪酬占营收 {stock_pay.value:.0f}%。",
        )
    if compared:
        others = [risk for risk in risks["new"] if risk not in severe]
        first = _shortened(others[0]) if others else ""
        checks.add(
            "new_risks",
            bool(others),
            f"New in the risk section (1 of {len(others)}): “{first}”",
            f"风险部分新增 {len(others)} 项，第一项：“{first}”",
        )
    return checks


def _check_income(checks: Checks, filed: FiledFigures, model: str, revenue: Figure | None) -> None:
    income = filed.over(NET_INCOME_TAGS)
    sales, profit = revenue.change if revenue else None, income.change if income else None
    if income:
        lost = _money(-income.value)
        checks.add("loss", income.value < 0, f"The company lost {lost}.", f"公司亏损 {lost}。")
    if income and profit is not None:
        although = f" although revenue rose {sales:.0f}%" if sales is not None and sales > 0 else ""
        although_zh = f"，而营收增长 {sales:.0f}%" if although else ""
        fell = income.value >= 0 and profit <= -10
        checks.add("profit_down", fell, f"Net income fell {-profit:.0f}%{although}.", f"净利润下降 {-profit:.0f}%{although_zh}。")
    if sales is not None:
        checks.add("revenue_down", sales <= REVENUE_FALL, f"Revenue fell {-sales:.0f}%.", f"营收下降 {-sales:.0f}%。")
    provision = filed.over(PROVISION_TAGS) if model == "bank" else None
    if provision and provision.change is not None:
        rise = provision.change
        checks.add("credit_costs_up", rise >= 25, f"Money set aside for bad loans rose {rise:.0f}%.", f"为坏账计提的拨备增加 {rise:.0f}%。")
    margin = _share(filed.over(OPERATING_INCOME_TAGS), revenue)
    if margin and margin.before is not None:
        lost = margin.before - margin.value
        checks.add(
            "margin_down",
            lost >= 1,
            f"The operating margin fell {lost:.1f} points to {margin.value:.1f}%.",
            f"营业利润率下降 {lost:.1f} 个百分点，至 {margin.value:.1f}%。",
        )


def _check_cash(checks: Checks, filed: FiledFigures, revenue: Figure | None) -> None:
    so_far = filed.year_to_date
    cash, income = filed.over(CFO_TAGS, days=so_far), filed.over(NET_INCOME_TAGS, days=so_far)
    if cash and income and income.value > 0:
        covered = cash.value / income.value * 100
        checks.add(
            "cash_below_profit",
            covered < 80,
            f"Operating cash flow was only {covered:.0f}% of net income.",
            f"经营现金流只有净利润的 {covered:.0f}%。",
        )
    sales_in_a_year = revenue.value * 365 / revenue.days if revenue else 0
    growth = revenue.change if revenue and revenue.change is not None else 0
    # Each needs a rise in percent, and one that matters for a company of this size. Stock and unpaid bills grow with
    # sales, so only a faster rise counts. Debt and spending do not have to grow with them.
    for name, figure, percent, size, en, zh in (
        ("debt_up", filed.debt(), 25, 0.05, "Debt", "债务"),
        ("receivables_up", filed.at(RECEIVABLES_TAGS), max(25, growth), 0.01, "Money owed by customers", "客户欠款（应收账款）"),
        ("inventory_up", filed.at(INVENTORY_TAGS), max(25, growth), 0.01, "Inventory", "库存"),
        ("capital_spending_up", filed.over(CAPEX_TAGS, days=so_far), 50, 0.02, "Capital spending", "资本开支"),
    ):
        if figure and figure.before is not None and figure.change is not None and sales_in_a_year:
            raised = figure.change >= percent and figure.value - figure.before >= size * sales_in_a_year
            since, since_zh = ("", "同比") if figure.days else (f" since {figure.before_end}", f"自 {figure.before_end} 起")
            checks.add(
                name,
                raised,
                f"{en} rose {figure.change:.0f}%{since}, to {_money(figure.value)}.",
                f"{zh}{since_zh}增加 {figure.change:.0f}%，达到 {_money(figure.value)}。",
            )
    free_cash = _free_cash_flow(filed)
    if free_cash:
        paid = [filed.over(tags, days=so_far) for tags in (BUYBACK_TAGS, DIVIDEND_TAGS)]
        payouts, left = sum(figure.value for figure in paid if figure), _money(free_cash.value)
        above, above_zh = f"were above the free cash flow of {left}", f"高于自由现金流 {left}"
        if free_cash.value < 0:
            above, above_zh = f"were paid although the free cash flow was negative ({left})", f"而自由现金流为负（{left}）"
        checks.add(
            "payouts_above_cash",
            payouts > PAYOUTS_ABOVE_CASH * max(free_cash.value, 0),
            f"Buybacks and dividends of {_money(payouts)} {above}.",
            f"回购和分红共 {_money(payouts)}，{above_zh}。",
        )


def _takeaway(figures: list[dict[str, Any]], form: str, growth_before: float | None) -> dict[str, str]:
    by_id = {figure["id"]: figure for figure in figures}
    if "net_income" not in by_id:
        return {
            "en": "The SEC's data set does not hold the figures of this report.",
            "zh": "SEC 的数据集里没有这份报告的数字。",
        }
    en, zh = [], []
    for name, label, label_zh in (("revenue", "Revenue", "营收"), ("net_income", "net income", "净利润"), ("net_interest_income", "net interest income", "净利息收入")):
        figure = by_id.get(name)
        if figure and figure["change"] is not None and figure["value"] >= 0:
            en.append(f"{label} {_signed(figure['change'])}%")
            zh.append(f"{label_zh} {_signed(figure['change'])}%")
        elif figure:
            en.append(f"{label} {_money(figure['value'])}")
            zh.append(f"{label_zh} {_money(figure['value'])}")
    period, period_zh = ("the year before", "上一年") if form == "10-K" else ("the same quarter a year before", "去年同一季度")
    lines = [f"{', '.join(en)} against {period}."], [f"与{period_zh}相比：{'，'.join(zh)}。"]
    margin = by_id.get("operating_margin")
    if margin and margin["change"] is not None:
        lines[0].append(f"Operating margin {margin['value']:.1f}% ({_signed(margin['change'])} points).")
        lines[1].append(f"营业利润率 {margin['value']:.1f}%（{_signed(margin['change'])} 个百分点）。")
    if growth_before is not None:
        lines[0].append(f"Revenue growth in the fiscal year before: {_signed(growth_before)}%.")
        lines[1].append(f"上一财年营收增速：{_signed(growth_before)}%。")
    return {"en": " ".join(lines[0]), "zh": "".join(lines[1])}


def _no_warning(checks: int) -> dict[str, str]:
    if not checks:
        return {"en": "Without the figures nothing could be checked.", "zh": "没有数字，无法检查。"}
    return {"en": f"None of the {checks} checks raised a warning.", "zh": f"{checks} 项检查都没有发现异常。"}


def _growth_of_last_year(facts: dict[str, Any], report: Filing, annual_report: Filing | None) -> float | None:
    """Revenue growth in the fiscal year that ended before the reported period."""
    if annual_report is None:
        return None
    figure = FiledFigures(facts, annual_report.accession).over(REVENUE_TAGS, largest=True)
    return figure.change if figure and annual_report.period_end < report.period_end else None


def _revenue(filed: FiledFigures, model: str, days: int | None = None) -> Figure | None:
    # Banks report revenue after interest expense. Elsewhere a tag for one part of the revenue is the smaller one.
    after_interest = filed.over(("RevenuesNetOfInterestExpense",), days=days) if model == "bank" else None
    return after_interest or filed.over(REVENUE_TAGS, days=days, largest=True)


def _free_cash_flow(filed: FiledFigures) -> Figure | None:
    cash, spent = filed.over(CFO_TAGS, days=filed.year_to_date), filed.over(CAPEX_TAGS, days=filed.year_to_date)
    if cash is None or spent is None:
        return None
    before = cash.before - spent.before if cash.before is not None and spent.before is not None else None
    return Figure(cash.value - spent.value, before, cash.days, cash.before_end, cash.tags + spent.tags)


def _share(part: Figure | None, whole: Figure | None) -> Figure | None:
    """`part` as a percentage of `whole`, for both years."""
    if part is None or whole is None or whole.value <= 0:
        return None
    before = part.before / whole.before * 100 if part.before is not None and whole.before else None
    return Figure(part.value / whole.value * 100, before, part.days, part.before_end, part.tags + whole.tags)


def _release(
    release: Filing, client: SecFundamentalsClient, read: Callable[[str], list[Paragraph]]
) -> tuple[str, list[Paragraph]]:
    """The exhibit with the earnings release. Without one the results stand in the filing itself."""
    index_page = client.download(f"{release.folder}/{release.accession}-index.htm").decode("utf-8", errors="replace")
    documents = []
    for url in exhibits(index_page)[:3] or [release.url]:
        documents.append((url, read(url)))
        if is_earnings_release(documents[-1][1]):
            return documents[-1]
    return documents[0]


def _accessions(review: dict[str, Any]) -> tuple[str, str | None]:
    return review["report"]["accession"], review["release"] and review["release"]["accession"]


def _shortened(heading: str, longest: int = 150) -> str:
    return heading if len(heading) <= longest else f"{heading[:longest].rsplit(' ', 1)[0].rstrip(',;')} …"


def _days(row: dict[str, Any]) -> int:
    return _days_between(row["start"], row["end"])


def _days_between(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def _signed(value: float) -> str:
    # Adding zero turns "-0.0" into "+0.0".
    return f"{value:+.0f}" if abs(value) >= 10 else f"{round(value, 1) + 0.0:+.1f}"


def _money(value: float) -> str:
    size = next((size for size in (1e12, 1e9, 1e6) if abs(value) >= size), 1)
    return f"{'-' if value < 0 else ''}${abs(value) / size:,.1f}{ {1e12: 'T', 1e9: 'B', 1e6: 'M', 1: ''}[size]}"
