# Earnings review

For each US company in the portfolio the dashboard shows two lines about its newest 10-Q or 10-K: what changed against the year before, and the most serious warning. Opening a company shows the figures, the company's own words, the risks that are new, and a link to every document.

The review describes. It changes no score, signal, target weight or position size, and it is not advice.

## Where each part comes from

| Part | Source | How the page marks it |
| --- | --- | --- |
| Figures | The SEC's data set of tagged values (`companyfacts`). Only values that the reviewed report itself filed are used, so both sides of a comparison come from the same document. | Reported |
| Operating margin, free cash flow, debt | Worked out from those figures. Companies tag different parts of their debt, so the largest reading counts. | Calculated |
| Guidance, use of capital, checks for a kind of business | Whole sentences, list items and table rows from the newest earnings release (the exhibit of the 8-K with item 2.02). Rules choose them and never rewrite one. | In quotation marks |
| New risks | Headings in the report's risk section that the annual report before it did not have. | In quotation marks |
| AI reading (optional) | A local model that sees only the parts above. | Inference, with the evidence below each sentence |

## Warnings

A rule runs only when the report has the figures that it needs. The page says how many ran.

| Warning | Raised when |
| --- | --- |
| New risk about the accounts | The risk section has a new heading about a material weakness, a restatement or the company's survival |
| Loss | Net income is below zero |
| Lower profit | Net income fell by 10% or more |
| Lower revenue | Revenue fell by 2% or more |
| Credit costs (banks) | Money set aside for bad loans rose by 25% or more |
| Lower margin | The operating margin fell by 1 point or more |
| Cash below profit | Operating cash flow is less than 80% of net income, for the year so far |
| More debt | Debt rose by 25% or more since the last fiscal year, and by 5% of a year's sales |
| Unpaid bills, inventory | Each rose by 25% or more, faster than sales, and by 1% of a year's sales |
| More capital spending | It rose by 50% or more, and by 2% of a year's sales |
| Payouts above cash | Buybacks and dividends are more than 5% above the free cash flow |
| Slower growth | Revenue grows 5 points slower than in the last fiscal year. A fall of 2% or more has its own warning |
| Dilution | The share count rose by 2% or more |
| Pay in shares | It is 10% of revenue or more |
| Other new risks | The risk section has other new headings |

Cash flow and debt are not judged for banks, insurers, other financial companies and REITs, because money or property is what they trade in. The thresholds are this project's own judgment. They have not been tested against later returns.

For some kinds of business the general figures are not enough. The page then asks for these points, and says so when it did not find one in the release:

- Banks: CET1 capital ratio, net interest income or margin, credit quality
- Insurers: claims ratio, reserves
- REITs: FFO or AFFO, occupancy, debt maturities
- Software: recurring revenue (ARR or RPO)

## The AI reading

The model writes one sentence each on guidance, use of capital, the main risk and what changed, in English and Chinese.

- Rules choose the evidence for each topic. A topic without evidence is not asked for. In a trial, `qwen3:14b` filled such a gap with what it remembered, such as an oil-price risk that the review did not contain.
- A sentence is dropped when one of its numbers is not in the evidence of its topic, or when it gives advice. Numbers are compared with their units, also in Chinese: $130.0 billion and 1300 亿美元 are the same, 13% and 13 weeks are not.
- The page shows the evidence under each sentence. The check catches a wrong number, not a wrong word or emphasis, so the reading is called an inference.

Without a local model the page works the same, only without these sentences.

## What it cannot do

- It has no call transcripts. Most companies do not file them with the SEC, and this project copies none from other services. Guidance that was only given on the call is missing.
- An earnings release comes out before the report. Until the report is filed, the quotes are from the newer results and the figures from the report before. The page says so.
- Some figures reach the SEC's data set late, and a company can use a tag of its own. The figure is then missing and fewer rules run. A review without any figures is tried again on every run.
- Rules can miss guidance that stands in an unusual layout. The page therefore says "None found".
- New risks are found by comparing headings. A new risk under an old heading is missed, and an old risk in new words can be called new.
- Companies that file no 10-Q or 10-K, such as foreign ones that file a 20-F, have no review.

## Running it

Both refresh workflows run the script. Only a company that filed something new since the last run is read again.

```bash
export SEC_USER_AGENT="your name and contact email"
python scripts/review_earnings.py                         # the companies in example_config.yaml
python scripts/review_earnings.py --tickers NVDA,JPM --out review.json
python scripts/review_earnings.py --model qwen3:14b       # adds the AI reading to reviews that have none
python scripts/review_earnings.py --model qwen3:30b --reread
```

For a deep review without the command line, start `Refresh Web Snapshot Local LLM` by hand, set the model to `qwen3:30b` and tick "Deep review".

| Code | Part |
| --- | --- |
| `src/portfolio_agent/filing_text.py` | Turns an SEC document into paragraphs |
| `src/portfolio_agent/earnings_documents.py` | Chooses the quotes and finds the new risks |
| `src/portfolio_agent/earnings_review.py` | Figures, warnings and the two lines |
| `src/portfolio_agent/earnings_reading.py` | The prompt for the local model and the check of its answer |
| `web/src/EarningsReviewPanel.tsx` | The panel on the dashboard |
