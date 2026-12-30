"""Closing prices of stocks that no longer trade, from the SEC's fails-to-deliver files.

Yahoo deletes the whole history of a company that disappears. The SEC lists, twice a month and day by day, every
security with shares that were not delivered on time, and gives the closing price of the day before. A large company
is in that list on most days, and the files stay online after the company is gone. There is no price on a day without
such a failure, and dividends are not in the prices.
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Iterable, Iterator
from pathlib import Path

import pandas as pd

from .sec_fundamentals import SecFundamentalsClient


FAILS_PAGE_URL = "https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data"
SPLIT_SIZES = (2, 3, 4, 5, 6, 7, 8, 10, 15, 20)
SPLIT_TOLERANCE = 0.04
# Not "4107PS", "CBXXXX" or "GOOGZZZZ": those stand for shares that no longer trade or do not trade yet.
TICKER = re.compile(r"(?!.*(?:XXXX|ZZZZ)$)[A-Z]{1,5}")


def load_sec_rows(
    tickers: Iterable[str],
    *,
    start: pd.Timestamp,
    end: pd.Timestamp,
    client: SecFundamentalsClient,
    folder: Path,
) -> pd.DataFrame:
    """Every price of these tickers between two dates, with the number of the security it belongs to.

    A security keeps its number when it gets a new ticker, so its later rows are found as well. That is how a bankrupt
    company is followed after it left the exchange.
    """
    wanted = {sec_symbol(ticker) for ticker in tickers}
    securities: set[str] = set()
    found = []
    for path in _files(client, folder, start, end):
        for row in _rows(path):
            _, security, symbol, _ = row
            if symbol in wanted:
                securities.add(security)
            elif security not in securities:
                continue
            found.append(row)
    rows = pd.DataFrame(found, columns=["day", "security", "symbol", "price"])
    rows["day"] = pd.to_datetime(rows["day"], format="%Y%m%d")
    return rows


def sec_closes(rows: pd.DataFrame, sessions: pd.DatetimeIndex) -> tuple[pd.Series, dict[pd.Timestamp, float]]:
    """One closing price per trading day for the rows of one stock, and the share splits that were taken out."""
    price = rows.sort_values("day", kind="stable").groupby("day")["price"].last()
    position = sessions.searchsorted(price.index) - 1
    price = pd.Series(price.to_numpy()[position >= 0], index=sessions[position[position >= 0]], dtype=float)
    price = price[~price.index.duplicated(keep="last")]
    if price.median() > 5:
        # A new security starts with a made-up price of 0.01 or 1.00 for a day or two.
        price = price[~price.isin([0.01, 1.0])]
    splits = {day: size for day, ratio in (price.shift() / price).items() if (size := _split_size(ratio))}
    for day, size in splits.items():
        price[price.index < day] /= size
    return price, splits


def sec_symbol(ticker: str) -> str:
    return ticker.upper().replace("-", "").replace(".", "")


def _split_size(ratio: float) -> float | None:
    """How many shares one share became, when the price moved as in a split. A two-for-one split halves the price."""
    if pd.isna(ratio):
        return None
    for size in SPLIT_SIZES:
        if abs(ratio / size - 1) <= SPLIT_TOLERANCE:
            return float(size)
        if abs(ratio * size - 1) <= SPLIT_TOLERANCE:
            return 1.0 / size
    return None


def _files(client: SecFundamentalsClient, folder: Path, start: pd.Timestamp, end: pd.Timestamp) -> list[Path]:
    """The half-monthly files between two dates. Each is downloaded once."""
    folder.mkdir(parents=True, exist_ok=True)
    page = client.download(FAILS_PAGE_URL).decode("utf-8", "replace")
    links = dict(re.findall(r'href="([^"]*cnsfails(\d{6}[ab])[^"]*\.zip)"', page))
    links = {stamp: link for link, stamp in links.items() if f"{start:%Y%m}a" <= stamp <= f"{end:%Y%m}b"}
    if not links:
        raise RuntimeError("The SEC's page has no fails-to-deliver files for these dates")
    paths = []
    for stamp, link in sorted(links.items()):
        path = folder / f"{stamp}.zip"
        if not path.exists():
            unfinished = path.with_suffix(".part")
            unfinished.write_bytes(client.download(link if link.startswith("http") else f"https://www.sec.gov{link}"))
            if not zipfile.is_zipfile(unfinished):
                raise RuntimeError(f"The SEC's answer for {stamp} is not a zip file")
            unfinished.replace(path)
        paths.append(path)
    return paths


def _rows(path: Path) -> Iterator[tuple[str, str, str, float]]:
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            for line in archive.read(name).decode("latin-1").splitlines():
                fields = line.split("|")
                if len(fields) < 6 or not fields[0].isdigit() or not TICKER.fullmatch(fields[2]):
                    continue
                try:
                    price = float(fields[-1])
                except ValueError:
                    continue
                if price > 0:
                    yield fields[0], fields[1], fields[2], price
