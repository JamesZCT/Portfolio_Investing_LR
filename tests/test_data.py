from __future__ import annotations

import sys
import unittest
from unittest.mock import patch

import pandas as pd

from portfolio_agent.data import fetch_close_prices


class FakeYahoo:
    """Stands in for yfinance, which returns an empty column, not an error, for a ticker that failed."""

    def __init__(self, *, lost_in_parallel: str = "", gone: str = "") -> None:
        self.lost_in_parallel = lost_in_parallel
        self.gone = gone
        self.calls: list[tuple[list[str], bool]] = []

    def download(self, *, tickers: list[str], threads: bool, **_: object) -> pd.DataFrame:
        self.calls.append((list(tickers), threads))
        failed = {self.gone, self.lost_in_parallel if threads else ""}
        days = pd.date_range("2026-12-21", periods=4)
        price = {ticker: float("nan") if ticker in failed else 100.0 for ticker in tickers}
        return pd.concat(
            {ticker: pd.DataFrame({"Open": price[ticker], "Close": price[ticker]}, index=days) for ticker in tickers},
            axis=1,
        )


class DownloadTests(unittest.TestCase):
    def fetch(self, yahoo: FakeYahoo) -> pd.DataFrame:
        with patch.dict(sys.modules, {"yfinance": yahoo}):
            return fetch_close_prices(["BND", "QQQ", "SPY"])

    def test_asks_again_for_a_ticker_that_the_parallel_download_lost(self) -> None:
        yahoo = FakeYahoo(lost_in_parallel="BND")
        prices = self.fetch(yahoo)

        self.assertEqual(yahoo.calls, [(["BND", "QQQ", "SPY"], True), (["BND"], False)])
        self.assertEqual(sorted(prices), ["BND", "QQQ", "SPY"])
        self.assertTrue((prices == 100.0).all(axis=None))

    def test_asks_only_once_when_every_ticker_came_back(self) -> None:
        yahoo = FakeYahoo()
        self.fetch(yahoo)

        self.assertEqual(len(yahoo.calls), 1)

    def test_a_ticker_that_yahoo_does_not_have_stays_empty(self) -> None:
        yahoo = FakeYahoo(gone="BND")
        prices = self.fetch(yahoo)

        self.assertEqual(len(yahoo.calls), 2)
        self.assertTrue(prices["BND"].isna().all())
        self.assertTrue(prices["SPY"].notna().all())


if __name__ == "__main__":
    unittest.main()
