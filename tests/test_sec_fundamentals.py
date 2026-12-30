from __future__ import annotations

import unittest
from datetime import date, timedelta

from portfolio_agent.sec_fundamentals import (
    assess_company_facts,
    classify_business_model,
    quote_only_research,
)


def _annual(value_2024: float, value_2025: float, *, instant: bool = False) -> dict:
    rows = []
    for year, value in ((2024, value_2024), (2025, value_2025)):
        row = {
            "end": f"{year}-12-31",
            "val": value,
            "form": "10-K",
            "fp": "FY",
            "filed": f"{year + 1}-02-20",
            "frame": f"CY{year}",
        }
        if not instant:
            row["start"] = f"{year}-01-01"
        rows.append(row)
    return {"units": {"USD": rows}}


def _figure(start: str | None, end: str, value: float, *, form: str = "10-K", fp: str | None = "FY") -> dict:
    row = {"end": end, "val": value, "form": form, "fp": fp, "filed": f"{end[:4]}-12-31"}
    return {**row, "start": start} if start else row


def _assess(facts: dict[str, list[dict]], today: date) -> dict:
    return assess_company_facts(
        "X",
        {},
        {
            "cik": 1,
            "sic": "3570",
            "sicDescription": "Computer hardware",
            "filings": {"recent": {"form": ["10-Q"], "filingDate": [(today - timedelta(days=30)).isoformat()]}},
        },
        {"cik": 1, "facts": {"us-gaap": {tag: {"units": {"USD": rows}} for tag, rows in facts.items()}}},
        today=today,
    )


def _quarterly(value_2025: float, value_2026: float) -> list[dict]:
    return [
        {
            "start": "2025-01-01",
            "end": "2025-03-31",
            "val": value_2025,
            "form": "10-Q",
            "fp": "Q1",
            "filed": "2025-05-01",
            "frame": "CY2025Q1",
        },
        {
            "start": "2026-01-01",
            "end": "2026-03-31",
            "val": value_2026,
            "form": "10-Q",
            "fp": "Q1",
            "filed": "2026-05-01",
            "frame": "CY2026Q1",
        },
    ]


class SecFundamentalsTests(unittest.TestCase):
    def test_business_models_use_different_valuation_lenses(self) -> None:
        self.assertEqual(classify_business_model(7372, "Prepackaged Software")[0], "software")
        self.assertEqual(classify_business_model(6021, "National Commercial Banks")[0], "bank")
        self.assertEqual(classify_business_model(6798, "Real Estate Investment Trusts")[0], "reit")
        self.assertEqual(classify_business_model(1311, "Crude Petroleum and Natural Gas")[0], "energy")

    def test_quote_only_result_is_explicitly_low_confidence(self) -> None:
        research = quote_only_research(
            {
                "action": "buy_candidate",
                "score": 80,
                "profitable": True,
                "trailing_pe": 20,
                "forward_pe": 18,
                "eps_forward_growth_pct": 15,
                "reason": "Strong trend.",
            }
        )
        self.assertEqual(research["status"], "quote_only")
        self.assertEqual(research["confidence"], "low")
        self.assertIsNone(research["scorecard"]["quality"])

    def test_filing_assessment_combines_earnings_cash_flow_and_valuation(self) -> None:
        facts = {
            "RevenueFromContractWithCustomerExcludingAssessedTax": {
                "units": {"USD": _annual(500, 600)["units"]["USD"] + _quarterly(100, 120)}
            },
            "NetIncomeLoss": {
                "units": {"USD": _annual(80, 100)["units"]["USD"] + _quarterly(15, 24)}
            },
            "OperatingIncomeLoss": _annual(90, 125),
            "NetCashProvidedByUsedInOperatingActivities": _annual(120, 155),
            "PaymentsToAcquirePropertyPlantAndEquipment": _annual(25, 30),
            "Assets": _annual(900, 1000, instant=True),
            "StockholdersEquity": _annual(620, 700, instant=True),
            "CashAndCashEquivalentsAtCarryingValue": _annual(180, 220, instant=True),
            "LongTermDebtCurrent": _annual(20, 20, instant=True),
            "LongTermDebtNoncurrent": _annual(90, 80, instant=True),
            "IncomeTaxExpenseBenefit": _annual(18, 24),
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": _annual(98, 124),
        }
        submissions = {
            "cik": 123456,
            "sic": "7372",
            "sicDescription": "Prepackaged Software",
            "filings": {
                "recent": {
                    "form": ["10-Q"],
                    "filingDate": ["2026-05-01"],
                    "reportDate": ["2026-03-31"],
                    "accessionNumber": ["0000123456-26-000001"],
                    "primaryDocument": ["example-20260331.htm"],
                    "items": [""],
                }
            },
        }
        company_facts = {"cik": 123456, "facts": {"us-gaap": facts}}
        quote = {
            "ticker": "GOOD",
            "action": "buy_candidate",
            "score": 82,
            "market_cap": 1_500,
            "trailing_pe": 22,
            "forward_pe": 18,
            "price_to_book": 4,
            "eps_forward_growth_pct": 18,
            "profitable": True,
        }

        research = assess_company_facts("GOOD", quote, submissions, company_facts)

        self.assertEqual(research["status"], "sec_fundamentals")
        self.assertEqual(research["business_model"], "software")
        self.assertEqual(research["decision"], "research_buy")
        self.assertEqual(research["earnings"]["revenue_growth_yoy_pct"], 20.0)
        self.assertEqual(research["earnings"]["net_income_growth_yoy_pct"], 60.0)
        self.assertGreater(research["scorecard"]["quality"], 60)
        self.assertIn("Growth and earnings improved", research["key_takeaways"])

    def test_uses_the_tag_a_company_reports_now_and_not_one_it_left(self) -> None:
        facts = {
            "SalesRevenueNet": [
                _figure("2016-07-01", "2017-06-30", 400),
                _figure("2017-07-01", "2018-06-30", 500),
            ],
            "Revenues": [
                _figure("2024-07-01", "2025-06-30", 1_000),
                _figure("2025-07-01", "2026-06-30", 1_100),
            ],
            "OperatingIncomeLoss": [_figure("2025-07-01", "2026-06-30", 275)],
            "NetIncomeLoss": [_figure("2025-07-01", "2026-06-30", 200)],
        }

        research = _assess(facts, date(2026, 9, 1))

        self.assertEqual(research["metrics"]["operating_margin_pct"], 25.0)
        self.assertEqual(research["earnings"]["revenue_growth_yoy_pct"], 10.0)

    def test_figures_from_years_ago_do_not_count(self) -> None:
        facts = {
            "Revenues": [_figure("2016-01-01", "2016-12-31", 900), _figure("2017-01-01", "2017-12-31", 1_000)],
            "OperatingIncomeLoss": [_figure("2025-01-01", "2025-12-31", 275)],
            "NetIncomeLoss": [_figure("2025-01-01", "2025-12-31", 200)],
        }

        research = _assess(facts, date(2026, 9, 1))

        self.assertIsNone(research["metrics"]["operating_margin_pct"])
        self.assertIsNone(research["earnings"]["revenue_growth_yoy_pct"])

    def test_debt_that_cannot_be_read_is_unknown_and_not_zero(self) -> None:
        year = ("2025-01-01", "2025-12-31")
        facts = {
            "Assets": [_figure(None, year[1], 1_000)],
            "StockholdersEquity": [_figure(None, year[1], 400)],
            "CashAndCashEquivalentsAtCarryingValue": [_figure(None, year[1], 100)],
            "OperatingIncomeLoss": [_figure(*year, 150)],
            "Revenues": [_figure(*year, 900)],
            "NetIncomeLoss": [_figure(*year, 100)],
        }
        today = date(2026, 9, 1)

        without_debt = _assess(facts, today)
        self.assertEqual(without_debt["scorecard"]["financial_strength"], 100.0)
        self.assertEqual(without_debt["confidence"], "high")
        with_interest = {**facts, "InterestPaidNet": [_figure(*year, 30)]}
        research = _assess(with_interest, today)
        self.assertIsNone(research["scorecard"]["financial_strength"])
        self.assertIsNone(research["metrics"]["roic_proxy_pct"])
        self.assertIn("Debt could not be read", research["risks"][0])
        self.assertEqual(research["confidence"], "medium")
        with_debt = {**with_interest, "LongTermDebtAndCapitalLeaseObligations": [_figure(None, year[1], 600)]}
        self.assertEqual(_assess(with_debt, today)["metrics"]["debt_to_equity"], 1.5)

    def test_debt_counts_every_part_once(self) -> None:
        year_end = "2025-12-31"
        facts = {
            "Assets": [_figure(None, year_end, 1_000)],
            "StockholdersEquity": [_figure(None, year_end, 100)],
            "LongTermDebtNoncurrent": [_figure(None, year_end, 300)],
            "DebtCurrent": [_figure(None, year_end, 50)],
        }
        today = date(2026, 9, 1)

        def ratio(**more: int) -> float:
            changed = {**facts, **{tag: [_figure(None, year_end, value)] for tag, value in more.items()}}
            return _assess(changed, today)["metrics"]["debt_to_equity"]

        self.assertEqual(ratio(), 3.5)
        self.assertEqual(ratio(LongTermDebt=350), 3.5)
        self.assertEqual(ratio(OtherLongTermDebtNoncurrent=20), 3.5)
        self.assertEqual(ratio(DebtLongtermAndShorttermCombinedAmount=500), 5.0)

    def test_an_unknown_operating_income_does_not_count_as_zero(self) -> None:
        year = ("2025-01-01", "2025-12-31")
        facts = {
            "Assets": [_figure(None, year[1], 1_000)],
            "StockholdersEquity": [_figure(None, year[1], 400)],
            "CashAndCashEquivalentsAtCarryingValue": [_figure(None, year[1], 100)],
            "Revenues": [_figure(*year, 1_000)],
            "NetCashProvidedByUsedInOperatingActivities": [_figure(*year, 300)],
            "PaymentsToAcquireProductiveAssets": [_figure(*year, 100)],
        }

        research = _assess(facts, date(2026, 9, 1))

        self.assertIsNone(research["metrics"]["roic_proxy_pct"])
        self.assertEqual(research["metrics"]["fcf_margin_pct"], 20.0)
        self.assertEqual(research["scorecard"]["quality"], 100.0)

    def test_growth_ignores_trailing_twelve_months_and_proxy_statements(self) -> None:
        facts = {
            "NetIncomeLoss": [
                _figure("2025-07-01", "2025-09-30", 20, form="10-Q", fp="Q3"),
                _figure("2024-10-01", "2025-09-30", 70, form="10-Q", fp="Q3"),
                _figure("2026-07-01", "2026-09-30", 25, form="10-Q", fp="Q3"),
                _figure("2025-10-01", "2026-09-30", 140, form="10-Q", fp="Q3"),
                _figure("2026-07-01", "2026-09-30", 99, form="DEF 14A", fp=None),
            ]
        }

        research = _assess(facts, date(2026, 11, 1))

        self.assertEqual(research["earnings"]["net_income_growth_yoy_pct"], 25.0)


if __name__ == "__main__":
    unittest.main()
