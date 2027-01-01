"""Which figures the SEC's data set holds for reports that looked empty."""
from collections import Counter
from portfolio_agent.earnings_review import find_filings
from portfolio_agent.sec_fundamentals import NET_INCOME_TAGS, SecFundamentalsClient

client = SecFundamentalsClient()
for ticker in ("C", "DUK", "NEE", "PLD", "JPM"):
    report, annual, release = find_filings(client.submissions(ticker))
    facts = client.company_facts(ticker).get("facts", {})
    rows = [(taxonomy, tag, unit, row) for taxonomy, tags in facts.items() for tag, entry in tags.items() for unit, values in entry.get("units", {}).items() for row in values]
    newest = Counter((row["filed"], row["accn"], row["form"]) for *_, row in rows if row["form"] in {"10-Q", "10-K"})
    print("LOOK", ticker, "report", report.accession, report.filed, "rows", sum(row["accn"] == report.accession for *_, row in rows))
    for key, count in sorted(newest.items(), reverse=True)[:4]:
        print("LOOK    in the data set:", *key, count)
    print("LOOK    income tags of the report:", {tag for _, tag, _, row in rows if row["accn"] == report.accession and ("NetIncome" in tag or "ProfitLoss" in tag)}, "used:", NET_INCOME_TAGS)
