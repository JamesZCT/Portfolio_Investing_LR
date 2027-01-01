# System Architecture

## Purpose

The project separates market data, deterministic financial rules, machine learning, local LLM commentary, historical validation, and public delivery. The React dashboard contains an interactive version of this map: hovering or selecting a module reveals its inputs, outputs, guardrails, and source files.

```mermaid
flowchart LR
    schedule["GitHub Actions schedules"] --> data["Market and public-data adapters"]
    data --> signals["Trend, sector, fundamental and earnings analysis"]
    data --> ai["Local ML risk and Ollama commentary"]
    signals --> rules["Portfolio rules and constrained optimizer"]
    ai --> rules
    rules --> validate["Backtest and point-in-time validation"]
    signals --> snapshot["Typed JSON snapshot contract"]
    rules --> snapshot
    validate --> snapshot
    ai --> snapshot
    snapshot --> web["React dashboard"]
    web --> pages["GitHub Pages"]
```

The arrow from AI to portfolio rules is constrained. The transparent ML risk model may block or reduce sizing when configured risk thresholds fire. News sentiment and Ollama commentary have zero target-weight authority and cannot create orders.

## Data engineering

| Stage | Primary code | Responsibility |
| --- | --- | --- |
| Configuration | `src/portfolio_agent/config.py` | Validates indicators, risk limits, portfolio inputs, optimization profiles, and data universe. |
| Price adapters | `src/portfolio_agent/data.py` | Fetches adjusted close and OHLC history or loads a local CSV. |
| Public information | `src/portfolio_agent/information_signs.py` | Collects dated Federal Reserve/FRED context and Lance/RIA commentary as information-only signs. |
| Broad screen | `src/portfolio_agent/market_screener.py` | Fetches the eligible liquid US universe and builds momentum, 50/200-day, and entry-posture fields. |
| SEC research | `src/portfolio_agent/sec_fundamentals.py` | Adds sector-aware filings, earnings, quality, value, cash-flow, and financial-strength evidence. Reads the tag a company uses now. A figure that is missing or older than 550 days stays unknown and is never counted as zero. |
| Earnings documents | `src/portfolio_agent/filing_text.py`, `src/portfolio_agent/earnings_documents.py` | Reads 10-Q, 10-K and 8-K documents, quotes guidance and use of capital, and finds risks that the last annual report did not name. |
| Snapshot export | `scripts/export_web_snapshot.py` | Composes dashboard, news, opportunities, validation, health, and history JSON for static hosting. |
| Signal record | `src/portfolio_agent/signal_history.py`, `scripts/record_signals.py` | Records the screen's lists after each close and measures them against SPY 1, 5 and 21 sessions later. |
| Freshness | `src/portfolio_agent/freshness.py`, `scripts/check_data_freshness.py` | Decides when a published snapshot is out of date, blocks stale data before publication, and keeps a GitHub issue open while the site is behind. |
| API | `src/portfolio_agent/api.py` | Serves the same analysis contract for local interactive runs. |

## Financial analysis

| Module | Primary code | Decision role |
| --- | --- | --- |
| Indicators | `src/portfolio_agent/indicators.py` | Moving averages, rolling dispersion, and z-scores. |
| Market and sectors | `src/portfolio_agent/signals.py` | Benchmark regime, momentum, drawdown, volatility, and sector extension. |
| Earnings review | `src/portfolio_agent/earnings_review.py`, `scripts/review_earnings.py` | Compares each company's newest report with the year before and raises warnings. Information only, see `docs/earnings_review.md`. |
| DCA and tactical timing | `src/portfolio_agent/market_timing.py` | SPY/QQQ/VTI/VXUS 50/200-day relationships, slopes, RSI, weekly MACD, cross events, and sector breadth. |
| Portfolio rules | `src/portfolio_agent/portfolio.py` | Concentration caps, target gaps, trend filter, stops, cash buffer, and bounded ADD/TRIM/HOLD research actions. |
| Optimizer | `src/portfolio_agent/optimization.py` | Long-only constrained defensive, balanced, and aggressive research allocations. |
| Backtest | `src/portfolio_agent/backtest.py` | Transaction-cost-aware portfolio simulation. |
| Historical validation | `src/portfolio_agent/historical_validation.py` | Next-day-effective walk-forward testing and integrity disclosures. |
| Membership controls | `src/portfolio_agent/point_in_time.py` | Runs the same rule on the members of each past day and on today's members, to measure survivor-list bias. |
| Past members and prices | `src/portfolio_agent/sp500_members.py`, `src/portfolio_agent/sec_prices.py` | Follows each S&P 500 member through ticker changes and finds its prices on Yahoo or, for companies Yahoo has deleted, in the SEC's files. |
| Filing dates | `src/portfolio_agent/filing_history.py` | Scores a company from the SEC filings that were known on a past date, and measures what reading them too early would change. |
| QQQ comparison | `src/portfolio_agent/strategy_comparison.py` | Tests passive QQQ, dynamic allocation, RIA-inspired public proxy, and volatility control. |

The timing layer keeps two decisions separate:

1. `continue_core_dca` means a scheduled long-term contribution is still governed by the investor's written horizon and risk plan.
2. Tactical actions decide whether additional cash is eligible for a staged add, should wait, should not chase an extended trend, or should reduce only the tactical sleeve after a confirmed 200-day break.

This is a public-rule research proxy. It is not RIA's proprietary Money Flow Buy/Sell model.

## AI and machine learning

| Module | Primary code | Authority |
| --- | --- | --- |
| ML risk | `src/portfolio_agent/ml.py` | Estimates forward drawdown-event probability from price-derived features. It may constrain sizing but cannot trade. |
| News sentiment | `src/portfolio_agent/sentiment.py` | Applies a transparent headline lexicon and produces an information posture. News does not change target weights. |
| Research digest | `src/portfolio_agent/research_digest.py` | Bounds private notes and sourced public information before LLM analysis. |
| Local LLM | Ollama, normally `qwen3:14b` | Produces plain-language commentary and research questions. It has zero target-weight authority. |
| Earnings reading | `src/portfolio_agent/earnings_reading.py` | Lets the local model add up to four sentences to an earnings review. Rules choose the evidence for each, and a sentence with a number that is not in it is dropped. No authority over scores or weights. |
| Execution boundary | `src/portfolio_agent/execution.py` | Converts suggestions only into sandbox records. Live brokerage is disabled. |

## Frontend and delivery

- `web/src/api.ts` defines the typed browser contract.
- `web/src/main.tsx` composes the dashboard modules.
- `web/src/MarketTimingPanel.tsx` presents DCA and tactical evidence separately.
- `web/src/EarningsReviewPanel.tsx` presents the earnings reviews with their sources.
- `web/src/ArchitectureExplorer.tsx` provides the interactive module and code map.
- `web/src/styles.css` owns responsive desktop, tablet, and mobile behavior.
- `.github/workflows/refresh-web-snapshot-local-llm.yml` runs the local GPU refresh and deploys GitHub Pages.
- `.github/workflows/weekly-historical-validation.yml` refreshes the slower historical study weekly.

The public site contains example portfolio inputs. Real positions, entry prices, credentials, and private research must remain outside the public repository and generated public snapshots.
