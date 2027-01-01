from __future__ import annotations

import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from portfolio_agent.earnings_review import VERSION, update_reviews

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import review_earnings  # noqa: E402


# A company that reports its third quarter of 2026. Cash flow is only reported for the year so far.
QUARTER = (("2026-07-01", "2026-09-30"), ("2025-07-01", "2025-09-30"))
SO_FAR = (("2026-01-01", "2026-09-30"), ("2025-01-01", "2025-09-30"))
YEAR = (("2025-01-01", "2025-12-31"), ("2024-01-01", "2024-12-31"))
LAST_DAY = ((None, "2026-09-30"), (None, "2025-12-31"))
REPORT, ANNUAL_REPORT, RELEASE = "0001-26-000003", "0001-26-000001", "0001-26-000002"
REVENUE, NET_INCOME, OPERATING_INCOME = "Revenues", "NetIncomeLoss", "OperatingIncomeLoss"
CASH_FLOW, CAPEX = "NetCashProvidedByUsedInOperatingActivities", "PaymentsToAcquirePropertyPlantAndEquipment"
SHARES = "WeightedAverageNumberOfDilutedSharesOutstanding"
SUPPLY = "We depend on a small number of suppliers for the parts of our products."
CONTROL = "We have identified a material weakness in our internal control over financial reporting."
RULES = "New rules on data could raise what it costs us to run our services."

# In millions, this year and the year before (or the end of the last fiscal year). Nothing here is worth a warning.
HEALTHY = {
    (REVENUE, QUARTER): (1100, 1000),
    (REVENUE, SO_FAR): (3200, 2900),
    (REVENUE, YEAR): (4000, 3700),
    (OPERATING_INCOME, QUARTER): (330, 300),
    (NET_INCOME, QUARTER): (220, 200),
    (NET_INCOME, SO_FAR): (640, 580),
    (NET_INCOME, YEAR): (800, 740),
    (CASH_FLOW, SO_FAR): (800, 700),
    (CAPEX, SO_FAR): (100, 90),
    ("PaymentsForRepurchaseOfCommonStock", SO_FAR): (200, 150),
    ("PaymentsOfDividends", SO_FAR): (100, 90),
    ("ShareBasedCompensation", SO_FAR): (50, 45),
    (SHARES, QUARTER): (99, 100),
    ("Assets", LAST_DAY): (9000, 8800),
    ("LongTermDebtNoncurrent", LAST_DAY): (500, 500),
    ("AccountsReceivableNetCurrent", LAST_DAY): (300, 290),
    ("InventoryNet", LAST_DAY): (200, 195),
}


def _facts(figures: dict) -> dict:
    facts: dict[str, dict] = {}
    for (tag, periods), values in figures.items():
        rows = facts.setdefault(tag, {"units": {"shares" if tag == SHARES else "USD": []}})["units"]
        for (start, end), value in zip(periods, values):
            accession = ANNUAL_REPORT if periods is YEAR else REPORT
            row = {"end": end, "val": value * 1e6, "accn": accession}
            next(iter(rows.values())).append({**row, "start": start} if start else row)
    return {"facts": {"us-gaap": facts}}


def _risks(*headings: str) -> str:
    body = "".join(f"<p><b>{heading}</b> What this could mean for us.</p>" for heading in headings)
    return f"<p>Item 1A. Risk Factors</p>{body}<p>Item 2. Properties</p>"


class _Sec:
    """Stands in for the SEC: one company, its list of filings, its figures and its documents."""

    def __init__(self, figures: dict | None = None, *, sic: int = 3570, risks: tuple[str, ...] = (SUPPLY,)) -> None:
        self.facts = _facts({**HEALTHY, **(figures or {})})
        self.filings = [
            ("10-Q", REPORT, "2026-11-04", "2026-09-30", "report.htm", ""),
            ("8-K", RELEASE, "2026-10-28", "2026-10-28", "8k.htm", "2.02,9.01"),
            ("8-K", "0001-26-000009", "2026-10-01", "2026-10-01", "other.htm", "5.02"),
            ("10-K", ANNUAL_REPORT, "2026-02-10", "2025-12-31", "annual.htm", ""),
        ]
        self.sic = sic
        self.documents = {
            "report.htm": _risks(*risks),
            "annual.htm": _risks(SUPPLY),
            f"{RELEASE}-index.htm": '<tr><td><a href="/Archives/release.htm">release</a></td><td>EX-99.1</td></tr>',
            "release.htm": "<p>Example Corp Reports Third Quarter Results</p>"
            "<p>For the fourth quarter, we expect revenue of $1.2 billion.</p>",
        }
        self.downloads: list[str] = []

    def submissions(self, ticker: str, *, max_age_hours: int) -> dict:
        names = ("form", "accessionNumber", "filingDate", "reportDate", "primaryDocument", "items")
        recent = {name: [filing[column] for filing in self.filings] for column, name in enumerate(names)}
        return {"cik": "1", "name": "Example Corp", "sic": str(self.sic), "sicDescription": "", "filings": {"recent": recent}}

    def company_facts(self, ticker: str, *, max_age_hours: int) -> dict:
        return self.facts

    def download(self, url: str) -> bytes:
        name = url.rsplit("/", 1)[1]
        self.downloads.append(name)
        if name not in self.documents:
            raise httpx.HTTPError(f"{name} cannot be read")
        return self.documents[name].encode()


def _review(sec: _Sec) -> dict:
    return update_reviews(["XMPL"], sec)["companies"][0]


def _warnings(sec: _Sec) -> list[str]:
    return [warning["id"] for warning in _review(sec)["warnings"]]


class FiguresTests(unittest.TestCase):
    def test_each_figure_is_compared_with_the_same_period_of_the_year_before(self) -> None:
        figures = {figure["id"]: figure for figure in _review(_Sec())["figures"]}

        self.assertEqual(
            {name: (figures[name]["value"], figures[name]["before"], figures[name]["weeks"]) for name in
             ("revenue", "operating_margin", "operating_cash_flow", "free_cash_flow", "debt")},
            {
                "revenue": (1.1e9, 1e9, 13),
                "operating_margin": (30.0, 30.0, 13),
                "operating_cash_flow": (8e8, 7e8, 39),
                "free_cash_flow": (7e8, 6.1e8, 39),
                "debt": (5e8, 5e8, 0),
            },
        )
        self.assertEqual({figures[name]["kind"] for name in ("revenue", "operating_cash_flow")}, {"reported"})
        self.assertEqual({figures[name]["kind"] for name in ("operating_margin", "free_cash_flow", "debt")}, {"calculated"})
        self.assertEqual(figures["debt"]["before_end"], "2025-12-31")

    def test_a_percentage_is_rounded_once(self) -> None:
        # 22.846% is 22.8%. Rounded to 22.85% first, it would be shown as 22.9%.
        review = _review(_Sec({(REVENUE, QUARTER): (11630, 11000), (OPERATING_INCOME, QUARTER): (2657, 2400)}))

        self.assertIn("Operating margin 22.8%", review["takeaway"]["en"])

    def test_a_tiny_fall_is_not_shown_as_minus_zero(self) -> None:
        review = _review(_Sec({(OPERATING_INCOME, QUARTER): (329.9, 300)}))

        self.assertIn("Operating margin 30.0% (+0.0 points)", review["takeaway"]["en"])

    def test_the_takeaway_says_what_it_compares(self) -> None:
        self.assertEqual(
            _review(_Sec())["takeaway"]["en"],
            "Revenue +10%, net income +10% against the same quarter a year before. Operating margin 30.0% (+0.0 points). "
            "Revenue growth in the fiscal year before: +8.1%.",
        )

    def test_a_later_filing_with_the_same_period_is_not_mixed_in(self) -> None:
        sec = _Sec()
        corrected = {"start": "2026-07-01", "end": "2026-09-30", "val": 9e9, "accn": "0001-27-000001"}
        sec.facts["facts"]["us-gaap"][REVENUE]["units"]["USD"].insert(0, corrected)

        self.assertEqual(_review(sec)["figures"][0]["value"], 1.1e9)


class WarningTests(unittest.TestCase):
    def test_a_healthy_report_raises_none_and_says_how_many_rules_ran(self) -> None:
        review = _review(_Sec())

        self.assertEqual(review["warnings"], [])
        self.assertEqual(review["risk"]["en"], f"None of the {review['checks_run']} checks raised a warning.")
        self.assertEqual(review["checks_run"], 15)

    def test_each_rule_raises_its_own_warning(self) -> None:
        for figures, expected in (
            ({(NET_INCOME, QUARTER): (-50, 200)}, ["loss"]),
            ({(NET_INCOME, QUARTER): (150, 200)}, ["profit_down"]),
            ({(REVENUE, QUARTER): (950, 1000)}, ["revenue_down"]),
            ({(OPERATING_INCOME, QUARTER): (300, 300)}, ["margin_down"]),
            ({(CASH_FLOW, SO_FAR): (450, 700)}, ["cash_below_profit"]),
            ({("LongTermDebtNoncurrent", LAST_DAY): (800, 500)}, ["debt_up"]),
            ({("AccountsReceivableNetCurrent", LAST_DAY): (450, 290)}, ["receivables_up"]),
            ({("InventoryNet", LAST_DAY): (300, 195)}, ["inventory_up"]),
            ({(CAPEX, SO_FAR): (200, 90)}, ["capital_spending_up"]),
            ({("PaymentsForRepurchaseOfCommonStock", SO_FAR): (700, 150)}, ["payouts_above_cash"]),
            ({(REVENUE, YEAR): (4000, 3300)}, ["slower_growth"]),
            ({(SHARES, QUARTER): (103, 100)}, ["dilution"]),
            ({("ShareBasedCompensation", SO_FAR): (400, 350)}, ["stock_pay"]),
        ):
            with self.subTest(expected):
                self.assertEqual(_warnings(_Sec(figures)), expected)

    def test_a_large_rise_of_a_small_amount_is_no_warning(self) -> None:
        self.assertEqual(_warnings(_Sec({("LongTermDebtNoncurrent", LAST_DAY): (20, 10), (CAPEX, SO_FAR): (30, 10)})), [])

    def test_payouts_that_are_hardly_above_the_free_cash_flow_are_no_warning(self) -> None:
        # Together with dividends of 100, this is 720 paid out of 700.
        self.assertEqual(_warnings(_Sec({("PaymentsForRepurchaseOfCommonStock", SO_FAR): (620, 150)})), [])

    def test_payouts_without_any_free_cash_flow_are_described_as_such(self) -> None:
        review = _review(_Sec({(NET_INCOME, SO_FAR): (90, 580), (CASH_FLOW, SO_FAR): (80, 700)}))

        self.assertEqual(
            review["risk"]["en"],
            "Buybacks and dividends of $300.0M were paid although the free cash flow was negative (-$20.0M).",
        )

    def test_bills_and_stock_that_grow_with_sales_are_no_warning(self) -> None:
        figures = {
            (REVENUE, QUARTER): (1600, 1000),
            (OPERATING_INCOME, QUARTER): (480, 300),
            ("AccountsReceivableNetCurrent", LAST_DAY): (440, 290),
            ("InventoryNet", LAST_DAY): (300, 195),
        }

        self.assertEqual(_warnings(_Sec(figures)), [])

    def test_a_new_risk_about_the_accounts_comes_before_everything_else(self) -> None:
        review = _review(_Sec({(NET_INCOME, QUARTER): (-50, 200)}, risks=(SUPPLY, RULES, CONTROL)))

        self.assertEqual([warning["id"] for warning in review["warnings"]], ["severe_risk", "loss", "new_risks"])
        self.assertEqual(review["risk"]["en"], f"New in the risk section: “{CONTROL}”")
        self.assertEqual(review["risk_factors"]["new"], [RULES, CONTROL])

    def test_a_bank_is_judged_by_its_loans_and_not_by_its_cash_flow(self) -> None:
        figures = {
            (CASH_FLOW, SO_FAR): (-5000, 700),
            ("LongTermDebtNoncurrent", LAST_DAY): (9000, 500),
            ("ProvisionForLoanLeaseAndOtherLosses", QUARTER): (130, 100),
        }
        review = _review(_Sec(figures, sic=6021))

        self.assertEqual([warning["id"] for warning in review["warnings"]], ["credit_costs_up"])
        self.assertFalse({"operating_cash_flow", "debt"} & {figure["id"] for figure in review["figures"]})


class UpdateTests(unittest.TestCase):
    def test_every_part_names_its_document(self) -> None:
        review = _review(_Sec())

        self.assertEqual(review["report"]["url"], "https://www.sec.gov/Archives/edgar/data/1/000126000003/report.htm")
        self.assertEqual(review["release"]["url"], "https://www.sec.gov/Archives/release.htm")
        self.assertEqual(
            review["statements"],
            [{"topic": "guidance", "text": "For the fourth quarter, we expect revenue of $1.2 billion.", "context": None}],
        )
        self.assertFalse(review["release_is_newer"])

    def test_nothing_is_read_again_until_the_company_files_something(self) -> None:
        sec = _Sec()
        first = update_reviews(["XMPL"], sec)
        first["companies"][0]["reading"] = {"model": "test-model", "sentences": []}
        sec.downloads.clear()

        self.assertIs(update_reviews(["XMPL"], sec, first), first)
        self.assertEqual(sec.downloads, [])

        # The next results come out before the report on them.
        sec.filings.insert(0, ("8-K", "0001-27-000004", "2027-01-28", "2027-01-28", "8k.htm", "2.02"))
        sec.documents["0001-27-000004-index.htm"] = ""
        sec.documents["8k.htm"] = "<p>We expect revenue of $1.3 billion in the year 2027.</p>"
        second = update_reviews(["XMPL"], sec, first)["companies"][0]

        self.assertTrue(second["release_is_newer"])
        self.assertEqual(second["statements"][0]["text"], "We expect revenue of $1.3 billion in the year 2027.")
        self.assertEqual(second["report"], first["companies"][0]["report"])
        self.assertIsNone(second["reading"])

    def test_a_company_that_cannot_be_read_keeps_its_older_review(self) -> None:
        sec = _Sec()
        first = update_reviews(["XMPL"], sec)
        sec.filings.insert(0, ("10-K", "0001-27-000005", "2027-02-10", "2026-12-31", "missing.htm", ""))

        second = update_reviews(["XMPL", "XMPL"], sec, first)

        self.assertEqual(second["companies"], first["companies"])
        self.assertEqual(second["problems"], [{"ticker": "XMPL", "problem": "missing.htm cannot be read"}])

    def test_a_fund_without_reports_is_named(self) -> None:
        sec = _Sec()
        sec.filings = []

        payload = update_reviews(["FUND"], sec)

        self.assertEqual((payload["companies"], payload["problems"][0]["ticker"]), ([], "FUND"))

    def test_figures_that_reach_the_data_set_late_are_added_later(self) -> None:
        sec = _Sec()
        facts, sec.facts = sec.facts, {"facts": {}}
        first = update_reviews(["XMPL"], sec)

        self.assertEqual(first["companies"][0]["figures"], [])
        self.assertIn("does not hold the figures", first["companies"][0]["takeaway"]["en"])
        self.assertEqual(first["companies"][0]["risk"]["en"], "Without the figures nothing could be checked.")

        sec.facts = facts
        self.assertTrue(update_reviews(["XMPL"], sec, first)["companies"][0]["figures"])

    def test_a_review_by_older_rules_is_made_again(self) -> None:
        sec = _Sec()
        first = update_reviews(["XMPL"], sec)
        older = {**copy.deepcopy(first), "version": VERSION - 1}
        older["companies"][0]["warnings"] = ["a warning of the older rules"]

        self.assertEqual(update_reviews(["XMPL"], sec, older)["companies"], first["companies"])


class ScriptTests(unittest.TestCase):
    def test_a_run_writes_the_reviews_and_lets_the_local_model_read_them_once(self) -> None:
        sentence = {"sources": ["W1"], "en": "Revenue rose 10%.", "zh": "营收增长 10%。"}
        asked: list[dict] = []

        def urlopen(request, timeout: float) -> io.BytesIO:
            asked.append(json.loads(request.data))
            return io.BytesIO(json.dumps({"message": {"content": json.dumps({"what_changed": sentence})}}).encode())

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "us" / "reviews.json"
            arguments = ["review_earnings.py", "--tickers", "xmpl", "--out", str(path), "--model", "test-model"]
            with (
                patch.object(review_earnings, "SecFundamentalsClient", _Sec),
                patch("portfolio_agent.sentiment.urlopen", urlopen),
                patch.object(sys, "argv", arguments),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(review_earnings.main(), 0)
                first = path.read_bytes()
                self.assertEqual(review_earnings.main(), 0)

            self.assertEqual(path.read_bytes(), first)
        review = json.loads(first)["companies"][0]
        self.assertEqual((review["ticker"], review["reading"]["sentences"][0]["zh"]), ("XMPL", "营收增长 10%。"))
        self.assertEqual(len(asked), 1)
        self.assertEqual((asked[0]["model"], asked[0]["format"]["required"][0]), ("test-model", "guidance"))


if __name__ == "__main__":
    unittest.main()
