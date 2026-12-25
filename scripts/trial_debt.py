"""Trial only: which debt tags of the newest balance sheet does the score miss?"""
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import local

import pandas as pd

from portfolio_agent import sec_fundamentals as sec
from portfolio_agent.point_in_time import load_sp500_historical_universe

NAMES = re.compile(r"Debt|Notes|Loan|Borrow|LineOfCredit|Convertible|CommercialPaper|FinanceLeaseLiability$|FinanceLeaseLiabilityNoncurrent$|CapitalLeaseObligationsNoncurrent")
NOT = re.compile(r"Interest(?!Bearing)|Proceeds|Repay|FairValue|FaceAmount|Unamort|Receivable|Issuance|Extinguish|Periodic|Maximum|Remaining|Amorti|Securities|HeldTo|AvailableFor|Discount|Premium|Maturit(?!ies$)|Capacity|Guarant|Collateral|Gain|Loss|Allowance|Purchase|Equity|Conversion|Deriv|Instrument(?!CarryingAmount)|Principal|Tax|Stock|Redemption|Covenant|Restrict|Cost|Warrant|Payments|Increase|Decrease|HeldForSale|Mortgage(?!Loans?$)|Extension|Unused|Available")
today = date.today()
state = local()
page = sorted(set(pd.read_csv("web/public/data/us/signals.csv")["ticker"]))
members = sorted(load_sp500_historical_universe().members_as_of(pd.Timestamp("2025-08-22")))
first = sec.SecFundamentalsClient()
first._company_lookup()


def look(ticker):
    if not hasattr(state, "client"):
        state.client = sec.SecFundamentalsClient(request_interval_seconds=0.4)
        state.client._lookup = first._lookup
    client = state.client
    company = client._company_lookup().get(sec._normalized_ticker(ticker))
    if not company:
        return ticker, None
    cik = int(company["cik"])
    try:
        submissions = client._download_json(sec.SEC_SUBMISSIONS_URL.format(cik=cik))
        payload = client._download_json(sec.SEC_COMPANY_FACTS_URL.format(cik=cik))
    except Exception as exc:
        return ticker, f"{type(exc).__name__}"
    facts = payload.get("facts", {}).get("us-gaap", {})
    model = sec.classify_business_model(int(submissions.get("sic") or 0), str(submissions.get("sicDescription") or ""))[0]
    assets = sec._annual_series(facts, sec.ASSET_TAGS, today)
    if model in sec.SPECIALIST_MODELS | {"financial"} or not assets:
        return ticker, None
    day, total = assets[0]["end"], assets[0]["val"]
    others = {}
    for tag in facts:
        if NAMES.search(tag) and not NOT.search(tag):
            for row in sec._annual_series(facts, (tag,), today):
                if row["end"] == day and row["val"] > 0:
                    others[tag] = round(row["val"] / total * 100, 1)
    interest = sec._latest_value(sec._annual_series(facts, sec.INTEREST_TAGS, today))
    debt = sec._total_debt(facts, assets, today)
    known = sec.DEBT_CURRENT_TAGS + sec.DEBT_NONCURRENT_TAGS + sec.DEBT_TOTAL_TAGS
    cash = sec._latest_value(sec._annual_series(facts, sec.CASH_TAGS, today))
    return ticker, {
        "debt": None if debt is None else round(debt / total * 100, 1),
        "interest": None if interest is None else round(abs(interest) / total * 100, 2),
        "cash": cash is not None,
        "missed": {tag: value for tag, value in others.items() if tag not in known},
        "known": {tag: value for tag, value in others.items() if tag in known},
    }


for name, tickers in (("PAGE", page), ("MEMBERS", [t for t in members if t not in page])):
    with ThreadPoolExecutor(3) as pool:
        rows = [(ticker, row) for ticker, row in pool.map(look, tickers)]
    errors = Counter(row for _, row in rows if isinstance(row, str))
    rows = [(ticker, row) for ticker, row in rows if isinstance(row, dict)]
    print(name, "asked", len(tickers), "ordinary companies", len(rows), "errors", dict(errors))
    print(name, "debt unknown", sum(row["debt"] is None for _, row in rows), "debt zero", sum(row["debt"] == 0 for _, row in rows), "cash unknown", [t for t, row in rows if not row["cash"]])
    missed = Counter(tag for _, row in rows for tag, value in row["missed"].items() if value > max(1.0, (row["debt"] or 0) * 1.2))
    print(name, "tags above the known debt", dict(missed.most_common(60)))
    for ticker, row in rows:
        big = {tag: value for tag, value in row["missed"].items() if value > max(1.0, (row["debt"] or 0) * 1.2)}
        rate = None if not row["debt"] or row["interest"] is None else row["interest"] / row["debt"]
        if row["debt"] is None or big or (rate or 0) > 0.12:
            print(name, "case", ticker, "debt", row["debt"], "interest", row["interest"], "rate", rate and round(rate, 2), "missed", big, "known", row["known"])
