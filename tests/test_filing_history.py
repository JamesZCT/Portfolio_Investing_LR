from __future__ import annotations

import json
import unittest
from datetime import date, timedelta

import numpy as np
import pandas as pd

from portfolio_agent.config import load_config
from portfolio_agent.filing_history import FilingHistory, load_filing_history
from portfolio_agent.point_in_time import HistoricalUniverse, run_point_in_time_experiment


REVENUE = "RevenueFromContractWithCustomerExcludingAssessedTax"
QUARTER_ENDS = ((3, 31), (6, 30), (9, 30))


def _company(growth: dict[int, float], *, years: range = range(2017, 2026), sic: int = 3570) -> dict:
    """A company that reports each quarter 40 days after it ends and each year 50 days after it ends."""
    facts: dict[str, list[dict]] = {}

    def add(tag: str, value: float, start: date | None, end: date, form: str, fp: str, filed: date) -> None:
        row = {"end": end.isoformat(), "val": value, "form": form, "fp": fp, "filed": filed.isoformat()}
        if start:
            row["start"] = start.isoformat()
        facts.setdefault(tag, []).append(row)

    revenue = 100.0
    for year in years:
        revenue *= 1.0 + growth.get(year, 0.12)
        for number, (month, day) in enumerate(QUARTER_ENDS, start=1):
            start, end = date(year, month - 2, 1), date(year, month, day)
            filed = end + timedelta(days=40)
            add(REVENUE, revenue / 4, start, end, "10-Q", f"Q{number}", filed)
            add("NetIncomeLoss", revenue / 20, start, end, "10-Q", f"Q{number}", filed)
        start, end = date(year, 1, 1), date(year, 12, 31)
        filed = end + timedelta(days=50)
        add(REVENUE, revenue, start, end, "10-K", "FY", filed)
        add("NetIncomeLoss", revenue * 0.20, start, end, "10-K", "FY", filed)
        add("OperatingIncomeLoss", revenue * 0.25, start, end, "10-K", "FY", filed)
        add("NetCashProvidedByUsedInOperatingActivities", revenue * 0.26, start, end, "10-K", "FY", filed)
        add("PaymentsToAcquirePropertyPlantAndEquipment", revenue * 0.05, start, end, "10-K", "FY", filed)
        for tag, share in (
            ("Assets", 1.5),
            ("StockholdersEquity", 1.0),
            ("CashAndCashEquivalentsAtCarryingValue", 0.3),
            ("LongTermDebtNoncurrent", 0.2),
        ):
            add(tag, revenue * share, None, end, "10-K", "FY", filed)
    return {
        "cik": 1,
        "sic": str(sic),
        "sicDescription": "Computer hardware",
        "facts": {tag: {"units": {"USD": rows}} for tag, rows in facts.items()},
    }


def _replace(company: dict, tag: str, end: str, value: float, *, filed: str) -> dict:
    """The same company with a correction of one reported figure."""
    rows = company["facts"][tag]["units"]["USD"]
    original = next(row for row in rows if row["end"] == end)
    corrected = {**original, "val": value, "filed": filed, "form": original["form"] + "/A"}
    return {**company, "facts": {**company["facts"], tag: {"units": {"USD": [*rows, corrected]}}}}


class FilingHistoryTests(unittest.TestCase):
    def test_a_filing_counts_from_the_day_after_it_was_filed(self) -> None:
        # Sales fall by 40% in 2021. The first quarter that shows it ends March 31 and is filed May 10.
        filings = FilingHistory({"X": _company({2021: -0.40})})

        self.assertTrue(filings.passes("X", date(2021, 4, 1)))
        self.assertTrue(filings.passes("X", date(2021, 5, 10)))
        self.assertFalse(filings.passes("X", date(2021, 5, 11)))

    def test_reading_too_early_knows_a_quarter_the_day_after_it_ends(self) -> None:
        filings = FilingHistory({"X": _company({2021: -0.40})})

        self.assertTrue(filings.passes("X", date(2021, 3, 31), too_early=True))
        self.assertFalse(filings.passes("X", date(2021, 4, 1), too_early=True))

    def test_a_correction_counts_only_once_it_was_filed(self) -> None:
        company = _replace(_company({}), "NetIncomeLoss", "2021-06-30", 0.5, filed="2021-10-01")
        company = _replace(company, REVENUE, "2021-06-30", 5.0, filed="2021-10-01")
        filings = FilingHistory({"X": company})

        self.assertTrue(filings.passes("X", date(2021, 10, 1)))
        self.assertFalse(filings.passes("X", date(2021, 10, 2)))
        self.assertFalse(filings.passes("X", date(2021, 7, 1), too_early=True))

    def test_leaves_banks_old_filings_and_unknown_companies_unjudged(self) -> None:
        filings = FilingHistory(
            {"BANK": _company({}, sic=6021), "GONE": _company({}, years=range(2017, 2020)), "OK": _company({})}
        )

        self.assertIsNone(filings.passes("BANK", date(2022, 6, 1)))
        self.assertIsNone(filings.passes("NOBODY", date(2022, 6, 1)))
        self.assertTrue(filings.passes("GONE", date(2020, 3, 1)))
        self.assertIsNone(filings.passes("GONE", date(2022, 6, 1)))
        self.assertIsNone(filings.passes("OK", date(2017, 1, 1)))

    def test_loading_counts_companies_without_filings_and_stops_when_the_sec_refuses(self) -> None:
        class Client:
            def filing_history(self, ticker: str) -> dict:
                if ticker == "ETF":
                    raise LookupError(ticker)
                if ticker.startswith("BAD"):
                    raise ValueError("refused")
                return _company({})

        filings, audit = load_filing_history(["A", "ETF", "BAD", "A"], Client())
        self.assertTrue(filings.passes("A", date(2022, 6, 1)))
        self.assertEqual(
            audit,
            {"tickers_requested": 3, "tickers_with_filings": 1, "tickers_without_filings": 1, "tickers_failed": 1},
        )
        with self.assertRaises(RuntimeError):
            load_filing_history([f"BAD{number}" for number in range(9)], Client())


class FilingExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.config = load_config("example_config.yaml")
        index = pd.bdate_range("2018-01-02", periods=1400)
        rng = np.random.default_rng(5)
        market = np.cumprod(1.0 + rng.normal(0.0004, 0.008, len(index))) * 100.0
        cls.names = [f"S{number:02d}" for number in range(40)]
        steps = rng.normal(0.0002, 0.006, (len(index), len(cls.names)))
        cls.prices = pd.DataFrame(np.cumprod(1.0 + steps, axis=0) * market[:, None], index=index, columns=cls.names)
        cls.prices["SPY"] = market
        members = frozenset(cls.names)
        cls.universe = HistoricalUniverse((index[0], index[-1]), (members, members), "fixture", "fixture")
        # Every second company shrinks from 2021 on.
        cls.companies = {
            name: _company({} if number % 2 else {year: -0.30 for year in range(2021, 2026)})
            for number, name in enumerate(cls.names)
        }
        cls.payload = cls._run(cls.companies)

    @classmethod
    def _run(cls, companies: dict[str, dict] | None) -> dict:
        return run_point_in_time_experiment(
            cls.config,
            cls.prices,
            cls.universe,
            years=3,
            filings=FilingHistory(companies) if companies is not None else None,
        )

    def _picks(self, payload: dict, track_id: str) -> dict[str, list[str]]:
        track = next(item for item in payload["tracks"] if item["id"] == track_id)
        return {row["date"]: [pick["ticker"] for pick in row["selected"]] for row in track["selection_history"]}

    def test_skips_weak_companies_and_keeps_the_price_ranking(self) -> None:
        ranked = self._picks(self.payload, "historical_membership_rule")
        filed = self._picks(self.payload, "filed_fundamentals_rule")
        weak = set(self.names[::2])

        self.assertTrue(any(weak & set(picks) for picks in ranked.values()))
        self.assertTrue(any(filed.values()))
        for day, picks in filed.items():
            self.assertFalse(weak & set(picks), day)
            strong_first = [ticker for ticker in ranked[day] if ticker not in weak]
            self.assertEqual(picks[: len(strong_first)], strong_first)

    def test_companies_without_filings_stay_in(self) -> None:
        payload = self._run({})
        tracks = {track["id"]: track for track in payload["tracks"]}

        self.assertEqual(
            tracks["filed_fundamentals_rule"]["metrics"], tracks["historical_membership_rule"]["metrics"]
        )
        self.assertEqual(payload["filing_experiment"]["evidence"]["filed"]["candidates"]["passed"], 0)

    def test_later_filings_do_not_change_earlier_choices(self) -> None:
        cutoff = "2022-10-01"
        changed = {}
        for name, company in self.companies.items():
            facts = {
                tag: {
                    "units": {
                        "USD": [
                            {**row, "val": -row["val"]} if row["filed"] >= cutoff else row
                            for row in entry["units"]["USD"]
                        ]
                    }
                }
                for tag, entry in company["facts"].items()
            }
            changed[name] = {**company, "facts": facts}

        def curve(payload: dict) -> dict[str, float]:
            track = next(item for item in payload["tracks"] if item["id"] == "filed_fundamentals_rule")
            return {row["date"]: row["portfolio_value"] for row in track["equity_curve"]}

        before, after = curve(self.payload), curve(self._run(changed))
        shared = [day for day in before if day < cutoff and day in after]
        self.assertGreater(len(shared), 20)
        self.assertEqual([before[day] for day in shared], [after[day] for day in shared])
        self.assertNotEqual(list(before.values()), list(after.values()))

    def test_reports_the_effect_and_what_could_not_be_judged(self) -> None:
        experiment = self.payload["filing_experiment"]
        tracks = {track["id"]: track["metrics"]["cagr"] for track in self.payload["tracks"]}

        self.assertAlmostEqual(
            experiment["effect"]["early_minus_filed_cagr"],
            tracks["early_fundamentals_rule"] - tracks["filed_fundamentals_rule"],
        )
        evidence = experiment["evidence"]["filed"]
        self.assertGreater(evidence["candidates"]["failed"], 0)
        self.assertGreater(evidence["months"], 20)
        self.assertAlmostEqual(
            evidence["mean_gap"], evidence["passed_mean_return"] - evidence["failed_mean_return"]
        )
        json.dumps(self.payload, allow_nan=False)

    def test_without_filings_the_result_says_so(self) -> None:
        payload = self._run(None)

        self.assertNotIn("filing_experiment", payload)
        self.assertEqual(len(payload["tracks"]), 3)
        self.assertIn("SEC filings were not available", payload["limitations_en"][-1])


if __name__ == "__main__":
    unittest.main()
