"""Throwaway: save the SEC documents that the earnings review needs, so that the code can be written against real ones."""
import gzip, json, re, sys, traceback
from dataclasses import asdict
from pathlib import Path
from portfolio_agent.filing_text import paragraphs
from portfolio_agent.sec_fundamentals import SecFundamentalsClient, SEC_SUBMISSIONS_URL, SEC_COMPANY_FACTS_URL, _normalized_ticker

OUT = Path("trial/data"); OUT.mkdir(parents=True, exist_ok=True)
client = SecFundamentalsClient(cache_dir="outputs/cache/sec")
FIELDS = ("accessionNumber", "filingDate", "reportDate", "form", "items", "primaryDocument", "acceptanceDateTime")

def fetch(ticker):
    cik = int(client._company_lookup()[_normalized_ticker(ticker)]["cik"])
    subs = client._cached_json(SEC_SUBMISSIONS_URL.format(cik=cik), f"submissions-{cik:010d}.json", ttl_hours=12)
    facts = client._cached_json(SEC_COMPANY_FACTS_URL.format(cik=cik), f"companyfacts-{cik:010d}.json", ttl_hours=22)
    recent = subs["filings"]["recent"]
    rows = [dict(zip(FIELDS, values)) for values in zip(*(recent[f] for f in FIELDS))]
    wanted = [r for r in rows if r["form"] in {"10-K", "10-Q", "10-K/A", "10-Q/A", "8-K", "8-K/A"}][:80]
    reports = [r for r in wanted if r["form"] in {"10-K", "10-Q"}]
    reports = reports[:1] + [r for r in reports[1:] if r["form"] == "10-K"][:1]
    releases = [r for r in wanted if r["form"] == "8-K" and "2.02" in r["items"]][:1]
    keep = {r["accessionNumber"] for r in reports}
    trimmed = {}
    for taxonomy, tags in facts["facts"].items():
        for tag, entry in tags.items():
            units = {u: [x for x in xs if x.get("accn") in keep] for u, xs in entry["units"].items()}
            units = {u: xs for u, xs in units.items() if xs}
            if units:
                trimmed.setdefault(taxonomy, {})[tag] = {"units": units}
    out = {"ticker": ticker, "cik": cik, "name": subs.get("name"), "sic": subs.get("sic"), "sicDescription": subs.get("sicDescription"),
           "fiscalYearEnd": subs.get("fiscalYearEnd"), "filings": {"recent": {f: [r[f] for r in wanted] for f in FIELDS}}, "facts": trimmed, "documents": {}}
    for r in releases:
        folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{r['accessionNumber'].replace('-', '')}"
        index = client.download(f"{folder}/{r['accessionNumber']}-index.htm").decode("utf-8", "replace")
        out["documents"][r["accessionNumber"] + "-index"] = index
        for row in re.findall(r"<tr.*?</tr>", index, re.S):
            kind, href = re.search(r">\s*(EX-99[^<]*)<", row), re.search(r'href="([^"]+)"', row)
            if kind and href and href.group(1).lower().endswith((".htm", ".html", ".txt")):
                url = "https://www.sec.gov" + href.group(1)
                html = client.download(url).decode("utf-8", "replace")
                out["documents"][url] = {"type": kind.group(1).strip(), "filed": r["filingDate"], "html_bytes": len(html), "paragraphs": [asdict(p) for p in paragraphs(html)]}
    for r in reports[:1] + [x for x in reports[1:] + [y for y in wanted if y["form"] == "10-K"] if x["form"] == "10-K"][:1]:
        url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{r['accessionNumber'].replace('-', '')}/{r['primaryDocument']}"
        if url in out["documents"]:
            continue
        html = client.download(url).decode("utf-8", "replace")
        out["documents"][url] = {"type": r["form"], "filed": r["filingDate"], "html_bytes": len(html), "paragraphs": [asdict(p) for p in paragraphs(html)]}
    path = OUT / f"{ticker}.json.gz"
    path.write_bytes(gzip.compress(json.dumps(out).encode(), mtime=0))
    print(ticker, subs.get("sic"), subs.get("sicDescription"), path.stat().st_size, [(k[-40:], v if isinstance(v, str) is False and 0 else (len(v) if isinstance(v, str) else (v["type"], v["html_bytes"], len(v["paragraphs"])))) for k, v in out["documents"].items()])

for ticker in sys.argv[1:]:
    try:
        fetch(ticker)
    except Exception:
        print("FAILED", ticker); traceback.print_exc()
