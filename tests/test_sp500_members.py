from __future__ import annotations

import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import httpx
import numpy as np
import pandas as pd

from portfolio_agent import sp500_members
from portfolio_agent.sec_fundamentals import SecFundamentalsClient
from portfolio_agent.sec_prices import FAILS_PAGE_URL, load_sec_rows, sec_closes
from portfolio_agent.sp500_members import Stay, load_sp500_members, load_stays, parse_stays


SESSIONS = pd.bdate_range("2020-01-01", "2023-12-29")
INTERVALS = """ticker,company,start_date,end_date
CB,Chubb Limited,1996-01-02,
ACE,ACE Limited,2010-07-15,2016-01-15
FB,Facebook,2013-12-23,2022-06-09
META,Meta Platforms,2022-06-09,
BRK.B,Berkshire Hathaway,2010-02-16,
CELG,Celgene,2006-11-06,2019-11-21
"""
CHANGES = """date,action,ticker,company,reason,related,note,source
2016-01-15,remove,ACE,ACE Limited,rename,CB,"ACE took over Chubb and its ticker.",
2019-11-21,remove,CELG,Celgene,acquired,,Bought.,
2022-06-09,add,META,Meta Platforms,rename,FB,,
2022-06-09,remove,FB,Meta Platforms,rename,META,,
"""


class SecPriceTests(unittest.TestCase):
    def test_a_price_belongs_to_the_trading_day_before_the_settlement_day(self) -> None:
        closes, splits = sec_closes(_rows("2020-03-06 AAA 50.5", "2020-03-09 AAA 40.0"), SESSIONS)

        self.assertEqual([str(day.date()) for day in closes.index], ["2020-03-05", "2020-03-06"])
        self.assertEqual(closes.tolist(), [50.5, 40.0])
        self.assertEqual(splits, {})

    def test_splits_are_taken_out_and_crashes_stay(self) -> None:
        rows = _rows(
            "2020-03-02 AAA 100", "2020-03-03 AAA 49.5", "2020-03-04 AAA 50", "2020-03-05 AAA 20", "2020-03-06 AAA 20"
        )
        closes, splits = sec_closes(rows, SESSIONS)

        self.assertEqual(closes.tolist(), [50.0, 49.5, 50.0, 20.0, 20.0])
        self.assertEqual({str(day.date()): size for day, size in splits.items()}, {"2020-03-02": 2.0})

    def test_a_reverse_split_is_not_read_as_a_gain(self) -> None:
        closes, _ = sec_closes(_rows("2020-03-02 AAA 6", "2020-03-03 AAA 60.6", "2020-03-04 AAA 61"), SESSIONS)

        self.assertEqual(closes.round(2).tolist(), [60.0, 60.6, 61.0])

    def test_made_up_first_prices_are_dropped(self) -> None:
        rows = _rows("2020-03-02 AAA 0.01", "2020-03-03 AAA 70", "2020-03-04 AAA 1.00", "2020-03-05 AAA 71", "2020-03-06 AAA 72")

        self.assertEqual(sec_closes(rows, SESSIONS)[0].tolist(), [70.0, 71.0, 72.0])

    def test_reads_only_the_needed_files_and_follows_a_security_to_its_next_ticker(self) -> None:
        site = {
            FAILS_PAGE_URL: "".join(
                f'<a href="/files/{folder}/cnsfails{stamp}.zip">x</a>'
                for folder, stamp in (("old", "202002b"), ("old", "202003a"), ("new", "202003b"), ("new", "202004a"))
            ).encode(),
            "https://www.sec.gov/files/old/cnsfails202003a.zip": _file(
                "20200303|111|SIVB|5|SVB FINANCIAL|200.00",
                "20200303|222|OTHER|5|NOT ASKED FOR|10.00",
                "20200304|111|SIVB|5|SVB|FINANCIAL|.",
            ),
            "https://www.sec.gov/files/new/cnsfails202003b.zip": _file(
                "20200317|111|SIVBQ|5|SVB FINANCIAL|0.40",
                "20200318|111|SIVBXXXX|5|SVB FINANCIAL|200.00",
                "Trailer record count 2",
            ),
        }
        asked: list[str] = []

        def download(url: str, *, accept: str = "*/*") -> bytes:
            asked.append(url)
            return site[url]

        with tempfile.TemporaryDirectory() as folder:
            client = SecFundamentalsClient(user_agent="Test test@example.com", cache_dir=folder)
            with patch.object(client, "download", side_effect=download):
                for _ in range(2):
                    rows = load_sec_rows(
                        ["SIVB"],
                        start=pd.Timestamp("2020-03-01"),
                        end=pd.Timestamp("2020-03-31"),
                        client=client,
                        folder=Path(folder) / "fails",
                    )

        self.assertEqual(rows[["symbol", "price"]].to_numpy().tolist(), [["SIVB", 200.0], ["SIVBQ", 0.4]])
        self.assertEqual(asked, [*site, FAILS_PAGE_URL])


class ListTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch.object(sp500_members, "_check"))

    def test_joins_tickers_of_one_company_and_cuts_a_ticker_that_changed_hands(self) -> None:
        stays = parse_stays(INTERVALS, CHANGES)
        day = pd.Timestamp

        self.assertIn(Stay("FB", day("2013-12-23"), day("2022-06-09"), "META"), stays)
        self.assertIn(Stay("ACE", day("2010-07-15"), day("2016-01-15"), "CB"), stays)
        self.assertIn(Stay("CB", day("1996-01-02"), day("2016-01-15")), stays)
        self.assertIn(Stay("CB", day("2016-01-15")), stays)
        self.assertIn(Stay("BRK-B", day("2010-02-16")), stays)

    def test_uses_the_tested_list_when_the_newest_cannot_be_read(self) -> None:
        def get(url: str, **_: object) -> httpx.Response:
            answers = {"commits/HEAD": "newest", "newest/S": "not a list", "Intervals": INTERVALS, "changes": CHANGES}
            text = next(answer for part, answer in answers.items() if part in url)
            return httpx.Response(200, text=text, request=httpx.Request("GET", url))

        with tempfile.TemporaryDirectory() as folder, patch.object(httpx, "get", side_effect=get):
            stays, commit = load_stays(cache_dir=folder)

        self.assertEqual(commit, sp500_members.SP500_HISTORY_COMMIT)
        self.assertEqual(len(stays), 7)


class MemberPriceTests(unittest.TestCase):
    """Yahoo knows AAA, NEW and, under REUSED, a company that took over the ticker of a member that is gone."""

    def setUp(self) -> None:
        self.enterContext(patch.object(sp500_members, "_check"))
        rng = np.random.default_rng(7)
        walk = 50 * np.exp(np.cumsum(rng.normal(0, 0.02, (len(SESSIONS), 7)), axis=0))
        self.true = pd.DataFrame(
            walk, index=SESSIONS, columns=["AAA", "NEW", "GONE", "REUSED", "FIRST", "MERGED", "stranger"]
        )
        self.true["MERGED"] *= 2 * (self.true["FIRST"] / self.true["MERGED"]).loc["2022-08-01"]
        day = pd.Timestamp
        self.stays = [
            Stay("AAA", day("2010-01-04")),
            Stay("OLD", day("2010-01-04"), day("2022-06-01"), "NEW"),
            Stay("NEW", day("2022-06-01")),
            Stay("GONE", day("2010-01-04"), day("2022-03-01")),
            Stay("REUSED", day("2010-01-04"), day("2022-09-01")),
            Stay("FIRST", day("2010-01-04"), day("2021-06-01"), "SECOND"),
            Stay("SECOND", day("2021-06-01"), day("2022-08-01"), "MERGED"),
            Stay("MERGED", day("2022-08-01"), day("2023-02-01")),
            Stay("AAB", day("2023-12-15")),
        ]
        self.yahoo = pd.DataFrame(
            {"AAA": self.true["AAA"], "NEW": self.true["NEW"], "REUSED": self.true["stranger"], "AAB": self.true["AAA"] * 2}
        )
        self.yahoo["SPY"] = 100.0

    def test_every_member_gets_the_price_of_its_own_company(self) -> None:
        loaded = self._load(self._sec_rows())
        members = loaded.universe.members_as_of

        self.assertEqual(members("2021-01-04"), {"AAA", "NEW", "GONE", "REUSED", "SECOND"})
        self.assertEqual(members("2022-06-15"), {"AAA", "NEW", "REUSED", "SECOND"})
        self.assertEqual(members("2022-12-30"), {"AAA", "NEW", "MERGED"})
        self.assertEqual(loaded.from_sec, {"GONE", "REUSED", "SECOND", "MERGED"})
        for name, company in (("AAA", "AAA"), ("NEW", "NEW"), ("GONE", "GONE"), ("REUSED", "REUSED"), ("SECOND", "FIRST")):
            prices = loaded.prices[name].loc["2020-02-03":"2022-02-25"]
            difference = (prices / self.true[company].reindex(prices.index) - 1).abs()
            self.assertTrue(prices.notna().all(), name)
            # On a day without failed deliveries the SEC's last price stands in for a day or two.
            self.assertLess(difference.median(), 0.001, name)

    def test_a_stock_has_no_price_after_the_company_is_gone(self) -> None:
        gone = self._load(self._sec_rows()).prices["GONE"]

        self.assertLessEqual(gone.last_valid_index(), pd.Timestamp("2022-03-01"))

    def test_the_audit_counts_member_days(self) -> None:
        full = self._load(self._sec_rows()).audit
        without = self._load(None).audit

        self.assertEqual(full["tickers_without_price"], [])
        self.assertGreater(full["ticker_price_coverage"], 0.99)
        self.assertGreater(full["sec_price_share"], 0.3)
        self.assertEqual(without["sec_price_share"], 0.0)
        self.assertIn("GONE", without["tickers_without_price"])

    def _load(self, rows: pd.DataFrame | None) -> sp500_members.MemberPrices:
        asked: list[set[str]] = []

        def cached_prices(tickers: set[str], **_: object) -> tuple[pd.DataFrame, int]:
            asked.append(set(tickers))
            return self.yahoo.reindex(columns=sorted(tickers)), len(tickers)

        with (
            patch.object(sp500_members, "load_stays", return_value=(self.stays, "test")),
            patch.object(sp500_members, "cached_prices", side_effect=cached_prices),
            patch.object(sp500_members, "load_sec_rows", return_value=rows),
        ):
            return load_sp500_members(years=2, sec=None if rows is None else object())

    def _sec_rows(self) -> pd.DataFrame:
        """What the SEC would list: most days, under the ticker of the time, priced at the close of the day before."""
        rng = np.random.default_rng(11)
        names = {
            "AAA": [("AAA", "AAA")],
            "NEW": [("OLD", "OLD"), ("NEW", "NEW")],
            "GONE": [("GONE", "GONE")],
            "REUSED": [("REUSED", "REUSED")],
            "FIRST": [("FIRST", "FIRST"), ("SECOND", "SECOND")],
            "MERGED": [("MERGED", "MERGED")],
        }
        last = {"GONE": "2022-03-01", "REUSED": "2022-09-01", "MERGED": "2023-02-01"}
        rows = []
        for company, tickers in names.items():
            closes = self.true[company]
            for ticker, _ in tickers:
                stay = next(item for item in self.stays if item.ticker == ticker)
                end = stay.end or SESSIONS[-1]
                for before, day in zip(SESSIONS, SESSIONS[1:]):
                    if stay.start <= day <= min(end, pd.Timestamp(last.get(company, "2099-01-01"))) and rng.random() < 0.7:
                        rows.append((day, f"number-{ticker}", ticker, closes[before]))
        return pd.DataFrame(rows, columns=["day", "security", "symbol", "price"])


class CheckTests(unittest.TestCase):
    def test_a_list_with_too_few_members_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "7 members|members on"):
            parse_stays(INTERVALS, CHANGES)


def _rows(*lines: str) -> pd.DataFrame:
    rows = [line.split() for line in lines]
    return pd.DataFrame(
        {
            "day": pd.to_datetime([row[0] for row in rows]),
            "security": [row[1] for row in rows],
            "symbol": [row[1] for row in rows],
            "price": [float(row[2]) for row in rows],
        }
    )


def _file(*lines: str) -> bytes:
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        archive.writestr("cnsfails.txt", "\n".join(["SETTLEMENT DATE|CUSIP|SYMBOL|QUANTITY (FAILS)|DESCRIPTION|PRICE", *lines]))
    return content.getvalue()


if __name__ == "__main__":
    unittest.main()
