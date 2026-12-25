"""Trial only: loads the filings once and compares today's scores before and after the change."""
import json
from collections import Counter
from datetime import date

import pandas as pd

import old_sec_fundamentals as old

from portfolio_agent import sec_fundamentals as sec
from portfolio_agent.filing_history import CHECKED_SCORES, load_filing_history
from portfolio_agent.point_in_time import fetch_point_in_time_prices, load_sp500_historical_universe

changes, examples, stale = Counter(), [], Counter()
lost, unknown = [], []
SERIES = {name: getattr(old, name) for name in ("REVENUE_TAGS", "NET_INCOME_TAGS", "OPERATING_INCOME_TAGS", "CFO_TAGS", "CAPEX_TAGS", "ASSET_TAGS", "EQUITY_TAGS", "CASH_TAGS", "DEBT_CURRENT_TAGS", "DEBT_NONCURRENT_TAGS")}
today = date.today()


def passes(research):
    return all((research["scorecard"][name] or 0) >= sec.RESEARCH_MINIMUMS[name] for name in CHECKED_SCORES)


class Client(sec.SecFundamentalsClient):
    submissions = None

    def _download_json(self, url):
        payload = super()._download_json(url)
        if "submissions" in url:
            self.submissions = payload
        facts = payload.get("facts", {}).get("us-gaap")
        if facts:
            before = old.assess_company_facts("X", {}, self.submissions, payload)
            after = sec.assess_company_facts("X", {}, self.submissions, payload)
            newest = max((row["end"] for tag in SERIES["ASSET_TAGS"] for row in facts.get(tag, {}).get("units", {}).get("USD", [])), default="")
            changes["companies"] += 1
            if newest < f"{today.year - 1}-12-01":
                changes["no longer report"] += 1
                return payload
            old_ends = {}
            for name, tags in SERIES.items():
                series = old._annual_series(facts, tags)
                if series and (today - date.fromisoformat(series[0]["end"])).days > sec.STALE_FIGURE_DAYS:
                    stale[name] += 1
                    old_ends[name] = series[0]["end"]
            changes["any old yearly figure"] += bool(old_ends)
            changes["old sales, income or cash flow"] += any(name in old_ends for name in ("REVENUE_TAGS", "NET_INCOME_TAGS", "OPERATING_INCOME_TAGS", "CFO_TAGS", "CAPEX_TAGS"))
            moved = {name: (before["scorecard"][name], after["scorecard"][name]) for name in CHECKED_SCORES if abs((before["scorecard"][name] or 0) - (after["scorecard"][name] or 0)) >= 5}
            changes["a score moved by 5 or more"] += bool(moved)
            if after["business_model"] not in sec.SPECIALIST_MODELS | {"financial"}:
                changes["ordinary companies"] += 1
                changes["debt unknown now"] += "Debt could not be read" in after["risks"][0]
                full = before["scorecard"]["financial_strength"] == 100.0
                changes["full marks for strength before"] += full
                changes["full marks for strength now"] += after["scorecard"]["financial_strength"] == 100.0
                if full and after["scorecard"]["financial_strength"] != 100.0:
                    changes["full marks before, not now"] += 1
                    lost.append((payload.get("entityName"), after["scorecard"]["financial_strength"], after["metrics"]["debt_to_equity"]))
                if "Debt could not be read" in after["risks"][0]:
                    unknown.append(payload.get("entityName"))
                for name in ("operating_margin_pct", "fcf_margin_pct", "roic_proxy_pct"):
                    changes[f"{name} unknown before"] += before["metrics"][name] is None
                    changes[f"{name} unknown now"] += after["metrics"][name] is None
            changes["passes before"] += passes(before)
            changes["passes after"] += passes(after)
            changes["verdict changed"] += passes(before) != passes(after)
            if moved:
                examples.append((max(abs((a or 0) - (b or 0)) for a, b in moved.values()), payload.get("entityName"), moved, old_ends, before["metrics"]["operating_margin_pct"], after["metrics"]["operating_margin_pct"], before["earnings"]["revenue_growth_yoy_pct"], after["earnings"]["revenue_growth_yoy_pct"], passes(before), passes(after)))
        return payload


universe = load_sp500_historical_universe()
prices, _ = fetch_point_in_time_prices(universe, years=10, benchmark="SPY")
tickers = [ticker for ticker in prices if ticker != "SPY" and prices[ticker].notna().any()]
client = Client()
history, audit = load_filing_history(tickers, client)
print("audit", audit)


def report(name):
    print(name, "changes", dict(changes))
    print(name, "stale series", dict(stale))
    print(name, "lost full marks", lost)
    print(name, "unknown debt", unknown)
    for row in sorted(examples, key=lambda row: -row[0])[:40]:
        print(name, "example", row[1:])


report("MEMBERS")
changes.clear(); stale.clear(); examples.clear(); lost.clear(); unknown.clear()
page_tickers = sorted(set(pd.read_csv("web/public/data/us/signals.csv")["ticker"]))
_, page_audit = load_filing_history([ticker for ticker in page_tickers if ticker not in history._as_filed], client)
print("page audit", len(page_tickers), page_audit)
report("LISTED")
print("PAGE")
page = json.load(open("web/public/data/us/market_opportunities.json"))
print("snapshot", page["generated_at"])
for group in ("buy_candidates", "hold_watch", "sell_avoid"):
    for row in page[group][:5]:
        cik = int(client._company_lookup()[row["ticker"]]["cik"])
        submissions = sec.SecFundamentalsClient._download_json(client, sec.SEC_SUBMISSIONS_URL.format(cik=cik))
        facts = sec.SecFundamentalsClient._download_json(client, sec.SEC_COMPANY_FACTS_URL.format(cik=cik))
        before, after = old.assess_company_facts(row["ticker"], row, submissions, facts), sec.assess_company_facts(row["ticker"], row, submissions, facts)
        print("page", group, row["ticker"], before["decision"], "->", after["decision"], before["scorecard"], after["scorecard"], "growth", before["earnings"]["revenue_growth_yoy_pct"], after["earnings"]["revenue_growth_yoy_pct"], "debt/equity", before["metrics"]["debt_to_equity"], after["metrics"]["debt_to_equity"], after["risks"])
