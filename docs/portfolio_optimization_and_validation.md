# Portfolio Optimization and Historical Validation

## Purpose

This layer turns the existing rule output into three configurable research allocations:

| Profile | Objective | Intended use |
| --- | --- | --- |
| Defensive | Minimize CVaR tail loss | Lower drawdown, higher liquidity, and a larger bond/cash buffer |
| Balanced | Risk budgeting | Spread risk contributions instead of letting one volatile holding dominate |
| Aggressive | Estimated maximum Sharpe | Seek higher risk-adjusted return while remaining long-only and unlevered |

These are research portfolios, not automatic orders. They never connect to a broker.

## Data and implementation

- Configuration: `optimization` in `example_config.yaml` and `example_hk_config.yaml`
- Optimizer: `src/portfolio_agent/optimization.py`
- Current snapshot output: `web/public/data/{market}/dashboard.json`
- Walk-forward engine: `src/portfolio_agent/historical_validation.py`
- Historical-membership experiment: `src/portfolio_agent/point_in_time.py`
- SEC filings by filing date: `src/portfolio_agent/filing_history.py`
- Nasdaq-100 index-core comparison: `src/portfolio_agent/strategy_comparison.py`
- Independent factor evidence: `src/portfolio_agent/academic_factors.py`
- Export command: `scripts/export_historical_validation.py`
- Published output: `web/public/data/{market}/historical_validation.json`

The optimizer uses `skfolio` with shrunk return/covariance estimates where appropriate. Each profile has an explicit candidate list, cash weight, single-stock cap, fund cap, and group cap. If a mathematical solution is infeasible, the output records the error and falls back to inverse-volatility weights.

## Reading the current allocation

For each profile:

- `Current` is the public example portfolio weight.
- `Target` is the constrained model output.
- `Gap` is target minus current.
- `ADD`, `TRIM`, and `HOLD` are research actions, not orders.
- `Why this allocation` records the objective and constraint behind the row.
- Return, volatility, Sharpe, and drawdown are trailing in-sample diagnostics.
- Turnover and estimated transaction cost show how disruptive the change would be.

Do not select a profile only because its trailing return is highest. Start with drawdown tolerance, liquidity needs, concentration, tax impact, and the walk-forward evidence.

## Selectable geographic allocations

The US portfolio editor includes four explicit reference choices in addition to the existing profiles:

| Template | US equity | International equity | Direct China | Defensive | Intended use |
| --- | ---: | ---: | ---: | ---: | --- |
| 100% QQQ Concentrated | 100% | 0% | 0% | 0% | A high-concentration benchmark, not the default recommendation |
| Global Diversified Core | 60% | 25% | 0% | 15% | A country-diversified long-term baseline |
| Global + China Tilt | 60% | 35% | 15% | 5% | Suggested starting point for a measured positive China view |
| China High Conviction | 50% | 45% | 30% | 5% | A high-risk research allocation with a 5% China-internet satellite |

International and defensive columns do not sum to 100% by themselves because cash and bonds are reported separately. The editor also estimates indirect China exposure inside VXUS using Vanguard's March 31, 2026 country allocation of 8%. This look-through percentage is dated and approximate; fund holdings change.

The China building blocks are intentionally separated:

- `MCHI` is the broad default China sleeve for companies available to international investors.
- `CNYA` adds mainland Shanghai and Shenzhen A-shares, which can behave differently from offshore listings.
- `KWEB` is a concentrated China internet satellite capped at 5% in the high-conviction template. It is not a proxy for the entire Chinese economy.
- `VXUS` supplies diversified international exposure and only a small indirect China allocation.

China equity exposure carries country-policy, regulatory, currency, accounting, capital-control, geopolitical, and shareholder-rights risks. Strong Chinese GDP or industrial performance does not guarantee that public equity investors receive the same return. These templates are research starting points rather than personal recommendations or automatic orders.

## Walk-forward protocol

The historical study uses this order:

1. Observe prices through the close of trading day `t`.
2. Calculate the signal or optimized target using only that history.
3. Charge configured turnover costs when the allocation changes.
4. Let the new target first affect returns on trading day `t+1`.
5. Compare the resulting net value with the benchmark over the same evaluation dates.

The price-rule reconstruction uses the same technical ingredients as the opportunity map:

- trailing one-year return rank
- distance from 50-day and 200-day moving averages
- 50-day average above 200-day average
- position inside the trailing 52-week range
- an extension guard that rejects prices more than 20% above the 50-day average
- a benchmark 200-day trend filter and cash buffer

The test includes transaction costs. A unit test changes future prices and confirms that all earlier price-rule results remain unchanged.

The export stops when Yahoo returns no prices for one of the configured assets. The optimizers would accept the gap and build other portfolios, and nothing in the result would show it.

## Survivorship-bias audit

The US export now runs the identical monthly price rule on two different candidate sets:

1. `Current members replayed backward` intentionally uses the final S&P 500 membership throughout the past. This is the biased control.
2. `Historical membership rule` uses only the reconstructed S&P 500 membership available at each rebalance date.

Both tracks use the same signal, rebalance frequency, position cap, trend filter, and transaction cost. The difference is therefore a direct estimate of the effect of using the final survivor list in this experiment.

### Members and their prices

The member list is the MIT-licensed `fja05680/sp500`. It has 498 to 507 members on every day since 1996. The export reads its newest version. When that cannot be read or has an impossible number of members, the export uses the commit it was tested with. The list is community-reconstructed, not official S&P data.

A past member needs more than its old ticker. Yahoo keeps a company under its newest ticker only, gives an old ticker to whoever uses it now, and deletes the whole history of a company that disappears. `src/portfolio_agent/sp500_members.py` therefore looks a member up under its ticker of that time and under its later ones, and accepts Yahoo's history only if it covers the stay in the index and moved like the SEC's price of that time. When nothing on Yahoo fits, the price comes from the SEC.

The SEC's [fails-to-deliver files](https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data) list every security with undelivered shares, day by day, with its closing price of the day before. They stay online after a company is gone. A large company is listed on half to three quarters of all days, and the last price stands in on the others. The files contain no dividends and are not adjusted for splits. Splits are recognised by their size and taken out.

The first run downloads about 290 of these files (under 400 MB) into `~/.cache/portfolio_agent/point_in_time/`, and later runs only add new ones. Without `SEC_USER_AGENT`, or when the SEC does not answer, the test goes on with Yahoo alone and says so.

### What the missing stocks changed

Until December 2026 the test used another list, which had only 460 members in 2013, and looked prices up by ticker. Yahoo had none for 157 of 727 tickers. The same rule over the same ten years, 2015-08-23 to 2025-08-23, in which SPY made 15.02% a year:

| Members and prices | Members with a price at a rebalance | CAGR, first start day | CAGR, average of 21 start days | Lowest and highest |
| --- | ---: | ---: | ---: | ---: |
| Old list, Yahoo by ticker | 87.0% | 5.12% | 6.60% | 0.6% to 11.5% |
| Full list, Yahoo only | 89.1% | 4.18% | 6.30% | 0.4% to 11.8% |
| Full list, Yahoo and SEC | 99.5% | 2.86% | 4.86% | -0.7% to 11.2% |

The gaps made the rule look about 1.7 points a year better than it was. Today's members replayed backward stay at 11.0% to 11.2%, because they have complete prices either way.

Two checks say that hardly anything is missing now:

- All members held in equal parts and rebalanced every quarter made 12.08% a year. The fund RSP, which does this with real money, made 11.88% after its fee of 0.20%. With the old list and prices the same sum gave 12.88%, one point too much.
- For 471 current members the SEC's price equals Yahoo's unadjusted close of the day before on 99.4% of all days.

What is still missing:

- The dividends of the companies that are priced from the SEC, about 8% to 10% of what the rule held.
- The price of most failed companies after they left the exchange. SVB Financial, for example, keeps its last price of March 9, 2023.
- Spin-offs of these companies. The files show them as a loss: CSC on 2015-11-30, TEGNA on 2017-06-02 and Wyndham on 2018-06-01.

A research-grade result requires CRSP permanent identifiers and delisting returns, or another audited point-in-time database.

### Current result

The window of the test now ends with the newest change in the list, so it moves on every few weeks. From 2016-12-21 to 2026-12-21:

| Identical monthly price rule | CAGR | Sharpe | Max drawdown | CAGR, average of 21 start days | Lowest and highest |
| --- | ---: | ---: | ---: | ---: | ---: |
| SPY benchmark | 14.28% | 0.82 | -33.7% | | |
| Final members replayed backward | 13.19% | 0.68 | -34.0% | 13.34% | 5.2% to 18.9% |
| Historical membership | 3.80% | 0.29 | -41.1% | 5.48% | -0.3% to 14.3% |

All 699 companies of these ten years have prices, 106 of them from the SEC, and 99.6% of the members could be ranked at a rebalance. Held in equal parts they made 11.57% a year, and RSP made 11.32%.

The rule trades every 21 trading days, and nothing in it says on which day to begin. The first three columns begin on the first day of the window. Begun a few days later, the same rule can end several points higher or lower. That is luck, so the average over all start days is the number to compare. On that average the survivor list makes the rule look 7.9 points a year better than it was, and the rule made 8.8 points a year less than SPY.

## Filing-date audit

A report for the year to December is filed in February. A test that already uses it in January knows something nobody knew. This audit walks down the same monthly price ranking of the historical members in three versions:

1. `Historical membership rule` uses prices only. It is the second track of the audit above.
2. `Historical members, filings known that day` skips companies whose SEC filings miss the live page's minimum scores: 55 for quality, 45 for financial strength and 50 for earnings. A figure counts from the day after it was filed, and a correction only once the correction was filed.
3. `Historical members, filings read too early` is the biased control. A figure counts from the day after its period ends, already in its final version.

The scores come from the function that the live opportunity map uses, called with the figures known on that day. It differs from the live page in three ways:

- There is no value score. It would need share prices and share counts from before later splits, which are not available here.
- The earnings score has no analyst estimates, because past estimates are not available.
- Banks, insurers, REITs and companies without recent filings are not judged and stay in the ranking. The live page also leaves the first three to a person. Dropping companies without filings would bring back the survivorship bias, because they are mostly companies that later disappeared.

The minimum scores are the ones the live page already used. None of them was tuned on this test. A company's industry is the one the SEC lists today. Tickers are matched to companies by the SEC's list of today. The companies whose prices come from the SEC's fails-to-deliver files are no longer in that list, so they are not judged either.

Over the same ten years:

| Version | CAGR | Sharpe | Max drawdown | Passed, next month | Failed, next month | Gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Historical membership, prices only | 3.80% | 0.29 | -41.1% | | | |
| Filings known that day | 1.93% | 0.20 | -40.0% | 1.06% | 0.97% | 0.09% (t = 0.3) |
| Filings read too early | 1.33% | 0.16 | -38.1% | 1.09% | 0.96% | 0.13% (t = 0.4) |

The last three columns compare every stock that the price ranking liked, not only the eight that were bought: 2,822 candidates passed, 6,785 failed and 3,000 could not be judged, over 119 months. They say more than the return of one portfolio of eight stocks.

What this shows:

- The filing check does not pick winners among stocks that the price ranking already likes. The stocks that passed did about as well in the next month as the stocks that failed.
- Reading filings too early did not flatter the result in this window. That could not be known without the dates.
- The portfolio return is sensitive to small changes. While the reading of the SEC figures was being corrected, the middle version came out at 5.8%, 5.1% and 4.0% a year. The gap between passed and failed candidates stayed within chance each time (t between -0.8 and -0.2).

The filing check can still be useful as a brake against weak companies, but these ten years give no evidence that it adds return.

## QQQ challenger and risk-control experiment

The US export also compares five tracks over one identical ten-year window:

1. Passive QQQ.
2. A static 50% SPY, 25% QQQ, 15% active sleeve, and 10% Treasury-bill proxy.
3. A dynamic challenger that can move only among pre-declared risk-on, neutral, and defensive allocations.
4. An RIA-inspired public SPY/BIL proxy.
5. A no-leverage QQQ volatility-control benchmark targeting 15% trailing volatility.

The active sleeve uses only Nasdaq-100 members known on each rebalance date. It ranks those members by trailing 12-2 momentum, distance above the 200-day average, lower 126-day volatility, and drawdown resilience. The historical membership source is the MIT-licensed `jmccarrell/n100tickers` project pinned to commit `9a23023b59707c5372ae1fff4ed983b3ad025c74`.

The dynamic allocation can use only these ranges:

| Sleeve | Minimum | Maximum |
| --- | ---: | ---: |
| SPY broad-market core | 40% | 60% |
| QQQ growth core | 15% | 35% |
| Point-in-time active sleeve | 5% | 25% |
| BIL Treasury-bill proxy | 5% | 30% |

Risk-on, neutral, and defensive states are determined from SPY and QQQ 200-day trends, the QQQ 50/200-day relationship, point-in-time Nasdaq breadth, and trailing 63-day QQQ volatility. The thresholds, allocation ranges, monthly rebalance schedule, 15% volatility target, and 8-basis-point transaction cost were fixed before reading the result. Signals use close `t` and first affect returns on `t+1`.

The 2016-06-22 through 2026-06-22 snapshot produced:

| Strategy | CAGR | Sharpe | Max drawdown | Excess CAGR vs QQQ |
| --- | ---: | ---: | ---: | ---: |
| Passive QQQ | 22.19% | 1.01 | -35.12% | 0.00% |
| Static index core | 15.70% | 0.95 | -28.89% | -6.50% |
| Dynamic QQQ challenger | 15.43% | 0.94 | -29.84% | -6.77% |
| RIA-inspired public proxy | 11.51% | 0.81 | -33.72% | -10.68% |
| QQQ volatility control | 15.69% | 0.94 | -27.12% | -6.51% |

The dynamic challenger did not beat QQQ in this window. It reduced maximum drawdown by about 5.3 percentage points, but captured only about 72% of both QQQ up days and down days. That trade-off explains why risk controls can improve the ride while lagging a long, concentrated technology bull market.

The RIA-inspired track is not Lance Roberts' or RIA's proprietary Money Flow Buy/Sell model and is not a representation of client performance. Public descriptions of trend, positive-week participation, breadth, and exposure management are converted into a transparent research proxy. The page labels this distinction explicitly.

Members that were also in the S&P 500 use the prices of the audit above. Of all members at a rebalance, 1.7% have no price: Yahoo has deleted them, and the S&P 500 list does not cover them. They are mainly Seagen, Ctrip, Splunk, Qurate, Shire and, until 2017, Maxim. Before December 2026 it was 11.6%.

This comparison still does not eliminate all survivorship bias. The membership history is community-reconstructed, a failed company's price after it left the exchange is mostly unknown, and the active sleeve does not yet use point-in-time filing fundamentals. It is a reproducible public-data test, not a forecast that any strategy will outperform QQQ next decade.

## Independent factor evidence

The dashboard also downloads the Kenneth R. French Data Library's CRSP-based daily market and momentum portfolios. This layer does not use this application's ticker list.

The public momentum rule sorts eligible NYSE, AMEX, and Nasdaq stocks by prior 2-12 month return and holds the highest decile. Over 2016-05-31 through 2026-05-29:

| CRSP research portfolio | CAGR | Sharpe | Max drawdown |
| --- | ---: | ---: | ---: |
| US market | 15.66% | 0.88 | -34.2% |
| High prior-return decile | 20.25% | 0.80 | -43.1% |
| Low prior-return decile | 9.43% | 0.43 | -55.8% |

Momentum beat the market in raw return during this window, but with a lower Sharpe ratio and a materially deeper drawdown. These academic returns do not deduct this project's trading costs, taxes, or implementation shortfall and do not guarantee future outperformance.

## Honest limitations

The published validation is deliberately labeled `exploratory_not_production`.

- The optimizer profile tracks still use their configured current candidate lists, so those tracks retain survivorship and selection bias.
- The historical-membership experiment reduces that bias, but it does not know what most failed companies were worth after they left the exchange.
- The filing-date audit covers quality, financial strength and growth. It has no value score, no analyst estimates and no judgement on banks, insurers and REITs.
- The tests therefore reconstruct the price gates and most filing gates, not the complete current opportunity-map score.
- Taxes, changing bid-ask spreads, market impact, and intraday execution are not modeled.

Because of these limits, a high historical CAGR is a hypothesis to investigate, not proof that the strategy will repeat.

## Forward record of the market screen

The backtests above rebuild the past. The signal record does the opposite: it writes down what the screen said on a day, then waits.

- A day is recorded once, from the first screen that was run after the 16:00 New York close, and is never changed afterwards.
- The record covers the visible lists only: the 12 strongest names of the buy, hold and sell groups.
- A return starts at the open of the next session, the first price a reader of the list could have paid, and ends at the open 1, 5 or 21 sessions later. SPY is measured over the same opens. Prices are adjusted for splits and dividends.
- Excess return is the average, over days, of the list's equal-weight return minus SPY. The hit rate is the share of single signals on the side their label claims: buy above SPY, sell below SPY. Hold makes no claim, so it has no hit rate.
- Turnover is the share of names replaced from one recorded session to the next. Drawdown is the deepest fall of a portfolio that holds each day's list for one session.
- A return that is due but has no price, for example after a delisting, stays empty and is counted as missing.
- The days up to December 24, 2026 come from screens that were committed to this repository on the day itself (`scripts/record_signals.py --from-git-history`). Days on which the refresh did not run are absent and cannot be rebuilt.

Limits: returns are before costs and taxes. Neighbouring days hold mostly the same names over mostly the same sessions, so the number of periods that do not overlap says more about the evidence than the number of signals.

## Automation schedule

GitHub's machines perform:

- Weekdays 08:30 America/New_York: pre-open information refresh.
- Weekdays 17:30 America/New_York: post-close market and portfolio refresh.
- Weekdays 20:15 America/New_York: a check that opens an issue if the published data is out of date.

The Windows self-hosted runner adds, when the PC is on:

- Weekdays 09:00 and 18:00 America/New_York: the same refresh with local LLM interpretation.
- Saturday after the US trading week: US and Hong Kong ten-year validation refresh.

Each refresh commits public example JSON and deploys GitHub Pages. Netlify is manual-only. Ollama runs locally on the 3090 Ti; the hosted site serves the resulting JSON and does not host the model.

## Private portfolio boundary

The repository is public. Keep real holdings, account identifiers, brokerage exports, private research, OAuth tokens, and API keys outside it.

The intended personal version is:

1. Public repository for reusable code and public demo snapshots.
2. Private repository or local folder for personal configuration and records.
3. The private layer imports the public package or pins a public release.
4. Only aggregate, intentionally publishable results may cross back into the public demo.
