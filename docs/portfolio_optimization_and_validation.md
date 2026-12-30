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

## Survivorship-bias audit

The US export now runs the identical monthly price rule on two different candidate sets:

1. `Current members replayed backward` intentionally uses the final S&P 500 membership throughout the past. This is the biased control.
2. `Historical membership rule` uses only the reconstructed S&P 500 membership available at each rebalance date.

Both tracks use the same signal, rebalance frequency, position cap, trend filter, and transaction cost. The difference is therefore a direct estimate of the effect of using the final survivor list in this experiment.

The historical membership source is the MIT-licensed `hanshof/sp500_constituents` dataset pinned to a recorded Git commit. It is community-reconstructed, not official S&P data. Yahoo adjusted-close history is cached outside the repository and the published result reports:

- unique historical and final members
- removed members retained in the candidate history
- tickers with any available price history
- price-eligible observations at rebalance dates
- the last 24 rebalance dates and the stocks selected using information available then

This substantially reduces survivor-list bias but does not eliminate it. Yahoo lacks complete history and delisting returns for some removed or renamed securities. A research-grade result requires CRSP permanent identifiers and delisting returns, or another audited point-in-time database.

The 2015-08-23 through 2025-08-23 research snapshot produced:

| Identical monthly price rule | CAGR | Sharpe | Max drawdown |
| --- | ---: | ---: | ---: |
| SPY benchmark | 15.02% | 0.86 | -33.7% |
| Final members replayed backward | 10.80% | 0.63 | -34.9% |
| Historical membership | 4.31% | 0.32 | -39.2% |

The measured survivor-list CAGR gap was 6.49 percentage points. Price-history coverage was 81.3% by ticker and 88.9% across rebalance eligibility observations, so the historical-membership return is an incomplete free-data estimate rather than a final performance claim.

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
| Static index core | 15.70% | 0.95 | -28.83% | -6.50% |
| Dynamic QQQ challenger | 15.47% | 0.94 | -29.76% | -6.72% |
| RIA-inspired public proxy | 11.45% | 0.80 | -33.72% | -10.74% |
| QQQ volatility control | 15.69% | 0.94 | -27.12% | -6.51% |

The dynamic challenger did not beat QQQ in this window. It reduced maximum drawdown by about 5.36 percentage points, but captured only about 72% of both QQQ up days and down days. That trade-off explains why risk controls can improve the ride while lagging a long, concentrated technology bull market.

The RIA-inspired track is not Lance Roberts' or RIA's proprietary Money Flow Buy/Sell model and is not a representation of client performance. Public descriptions of trend, positive-week participation, breadth, and exposure management are converted into a transparent research proxy. The page labels this distinction explicitly.

This comparison still does not eliminate all survivorship bias. The membership history is community-reconstructed, Yahoo does not provide complete delisting returns, and the active sleeve does not yet use point-in-time filing fundamentals. It is a reproducible public-data test, not a forecast that any strategy will outperform QQQ next decade.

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
- The historical-membership experiment reduces that bias but still lacks complete delisting returns.
- Historical point-in-time SEC filing fundamentals are not yet included.
- The technical track therefore reconstructs the price gates, not the complete current opportunity-map score.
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
