# Investment Portfolio Agent

A statistics-driven portfolio assistant for personal use.

It combines:
- signal detection using moving average, rolling standard deviation, and z-score rules
- rebalance suggestions that trim hyped/overweight exposure and reallocate to underweight/undervalued areas
- a sandbox-only execution boundary so recommendations can be simulated without placing live brokerage orders
- a lightweight ML risk model that estimates next-horizon drawdown risk from price-derived features
- a news sentiment layer that reads public RSS headlines and converts them into a market posture overlay
- constrained Defensive, Balanced, and Aggressive portfolio research profiles
- selectable QQQ, globally diversified, China-tilted, and China high-conviction research allocations
- walk-forward historical validation with transaction costs and explicit bias disclosures
- a point-in-time Nasdaq-100 test comparing QQQ, static and dynamic index cores, a public RIA-inspired risk proxy, and volatility control
- backtesting and scheduled automation workflows
- a DCA-versus-tactical timing layer for SPY, QQQ, VTI, and VXUS using transparent 50/200-day evidence
- an interactive architecture explorer linking each dashboard stage to its Data, Financial, AI, and delivery code

## Features

1. Quant signal engine
- 200-day moving average (configurable)
- rolling standard deviation and z-score
- 3-sigma style extreme detection (`extreme_z`, default `3.0`)
- sector state classification: `undervalued`, `hyped`, `cool`, `warm`, `neutral`
- valuation visuals (price vs MA and +/- 3 std bands)

2. Portfolio rebalance logic
- trims positions above target weights
- trims additional exposure when sector signal is hyped
- reallocates freed weight to underweight names, with higher priority for undervalued sectors
- enforces risk controls:
- `max_single_position_weight`
- `max_sector_weight`
- `stop_loss_pct` + `stop_trim_fraction`
- `trailing_stop_pct` + `trailing_stop_trim_fraction`

3. Backtest module
- periodic rebalance simulation (default every 21 trading days)
- transaction cost model in bps
- outputs equity curve, trade log, and performance metrics (CAGR, vol, Sharpe, max drawdown)

4. Daily automation agent
- `daily` command writes dated report folders (`outputs/daily/YYYY-MM-DD`)
- local macOS scheduler helper (`launchd`) script
- GitHub Actions scheduled workflow for cloud automation

5. Sandbox experiments
- `sandbox` command generates synthetic market regimes and runs the agent without live data
- simulated execution records are produced through a sandbox adapter
- live brokerage execution is intentionally not implemented, but the adapter boundary exists

6. ML risk scoring
- trains a transparent logistic model on rolling price features
- estimates probability of a next-horizon drawdown event
- can block adds or trim exposure when risk is elevated

7. Notifications
- Slack webhook notifications
- Telegram bot notifications
- SMTP email notifications
- `dry_run` mode for safe testing

8. Visual analytics outputs
- sector z-score chart
- valuation bands chart
- position vs target allocation chart
- sector concentration risk chart
- backtest equity curve, drawdown, and turnover charts

9. News sentiment and optional LLM analysis
- pulls public market/news RSS headlines during snapshot refresh
- scores headline tone with a transparent lexicon and theme classifier
- combines news tone with price trend evidence into `risk_on`, `neutral`, `fragile`, or `risk_off` posture
- includes an optional OpenAI-compatible LLM overlay that is disabled by default to avoid token spend

10. Constrained portfolio optimization
- uses `skfolio` for long-only CVaR minimization, risk budgeting, and estimated maximum-Sharpe research profiles
- enforces cash, position, fund, group, and no-leverage constraints
- reports current weight, target weight, action gap, turnover estimate, and bilingual reasons
- falls back visibly to a conservative inverse-volatility allocation when optimization is infeasible

11. Ten-year walk-forward validation
- calculates each target with data available at that historical close
- applies the new target starting on the following trading day
- includes configured transaction costs and compares every track with the market benchmark
- compares today's S&P 500 membership replayed backward with historical point-in-time membership under the identical rule
- takes the prices of former members that Yahoo no longer has from the SEC's fails-to-deliver files, and checks the whole set against the equal-weight fund RSP
- shows how far the result depends on the day of the month on which the rule starts
- publishes membership, removed-ticker, price-coverage, rebalance-selection, and remaining-bias audits
- adds independent Ken French/CRSP market and momentum evidence
- reads SEC filings only from the day after they were filed, and compares that with reading them too early on purpose
- labels incomplete delisting returns until research-grade data are available

12. DCA and tactical market timing
- keeps scheduled long-term investing separate from tactical exposure changes
- reports 50-day and 200-day relationships and slopes, RSI, weekly MACD, recent golden/death crosses, and sector ETF breadth
- allows staged tactical adds only around confirmed rising 50-day support
- requires a 200-day break plus multiple confirmations before reducing the tactical sleeve
- labels the method as a public-rule proxy rather than RIA's proprietary model

13. Interactive architecture explorer
- maps collection, analysis, decision, validation, snapshot, and publishing stages
- identifies the Financial, AI/ML, Data Engineering, and automation ownership of each module
- opens the relevant GitHub source files from each selected module
- see `docs/system_architecture.md` for the durable code-level reference

14. Earnings review
- shows what changed in each company's newest 10-Q or 10-K and the most serious of 16 kinds of warning, in two lines
- quotes guidance, use of capital and new risks word for word, with a link to each SEC document
- marks every part as reported, calculated, quoted or inferred by the local model
- changes no score, signal or position size, and works without the local model
- see `docs/earnings_review.md` for the sources, the rules and the limits

## Installation

```bash
cd /Users/jameszhu/Documents/New\ project
./scripts/bootstrap.sh
source .venv/bin/activate
```

`scripts/bootstrap.sh` creates `.venv` and installs all required packages from `requirements.txt` and `pyproject.toml`.

## Full-stack local run

1. Run the backend API:

```bash
portfolio-agent-api
```

2. Run the frontend:

```bash
cd web
npm ci
npm run dev
```

3. Open `http://127.0.0.1:5173`.

Docker is also supported:

```bash
docker compose up --build
```

The API exposes:
- `/api/dashboard`
- `/api/backtest`
- `/api/strategies/compare`
- `/api/ohlc`
- `/api/quotes`
- `/api/news-sentiment`
- `/api/rules`

## Commands

1. Run latest analysis

```bash
portfolio-agent run --config config.yaml --out outputs
```

2. Run backtest

```bash
portfolio-agent backtest --config config.yaml --out outputs --lookback-days 1200 --rebalance-days 21 --transaction-cost-bps 5
```

3. Run daily agent once

```bash
portfolio-agent daily --config config.yaml --out outputs
```

4. Run with local prices CSV (offline mode)

```bash
portfolio-agent run --config config.yaml --prices-csv your_prices.csv --out outputs
```

5. Run toy sandbox experiment

```bash
portfolio-agent sandbox --config example_config.yaml --out outputs/sandbox --days 900
```

6. Run API server

```bash
portfolio-agent-api
```

7. Run frontend dashboard

```bash
cd web
npm install
npm run dev
```

8. Export a static web snapshot for Netlify or offline viewing

```bash
python scripts/export_web_snapshot.py --config example_config.yaml --mode real --lookback-days 900
```

9. Send notifications on run/backtest

```bash
portfolio-agent run --config config.yaml --out outputs --notify
portfolio-agent backtest --config config.yaml --out outputs --notify
```

Note: `daily` always attempts notification dispatch through configured notification settings.

CSV format requirements:
- one `Date` column (`YYYY-MM-DD`)
- one close-price column per ticker used in your config

## Scheduling automation

1. Local macOS daily scheduler (09:00 local time)

```bash
./scripts/setup_daily_launchd.sh
```

2. GitHub Actions daily workflow
- file: `.github/workflows/daily-portfolio-agent.yml`
- manual demo smoke run only
- uses `example_config.yaml`
- workflow outputs are uploaded as artifacts

3. Public dashboard refresh on GitHub's machines
- `.github/workflows/refresh-web-snapshot.yml`
- 08:30 America/New_York on weekdays: pre-open news and information signs
- 17:30 America/New_York on weekdays: post-close prices, rules, opportunities, and portfolio analysis
- new data is checked before it replaces the old data, then GitHub Pages is deployed
- each evening adds the day's market-screen lists to the signal record and scores the older ones
- reviews the newest earnings report of each company that has filed one since the last run
- run it by hand with `publish=false` for a trial that changes nothing and keeps the files as an artifact

4. Data freshness check
- `.github/workflows/data-freshness.yml`, 20:15 America/New_York on weekdays
- opens one issue, "Market data is out of date", on the evening a refresh is missed, and closes it when the data is fresh again
- the dashboard shows the same warning at the top of the page
- the rule is in `src/portfolio_agent/freshness.py`

5. Windows 3090 Ti extras, when the PC is on
- `.github/workflows/refresh-web-snapshot-local-llm.yml` runs half an hour after each cloud refresh and publishes the same data with local LLM interpretation, including a reading of each new earnings review
- `.github/workflows/weekly-historical-validation.yml` runs after the Friday trading week to refresh the ten-year walk-forward study
- nothing else waits for the PC, so the daily data stays current while it is off

## Netlify hosting

The dashboard can run on Netlify without a local FastAPI server. Netlify serves:
- the React dashboard from `web/dist`
- same-origin API routes from `web/netlify/functions/api.ts`
- generated model snapshots from `web/public/data/*.json`

The hosted `/api/*` contract is:
- `/api/health`: Netlify Function health check
- `/api/bootstrap?market=us|hk`: combined dashboard, backtest, strategy, rules, OHLC, and quote snapshot
- `/api/dashboard?market=us|hk`: latest generated dashboard snapshot
- `/api/backtest?market=us|hk`: latest generated backtest snapshot
- `/api/strategies/compare?market=us|hk`: latest generated strategy comparison snapshot
- `/api/rules?market=us|hk`: rules catalog snapshot
- `/api/ohlc?market=us|hk`: benchmark OHLC snapshot
- `/api/quotes?market=us|hk`: live quote lookup with snapshot fallback
- `/api/news-sentiment?market=us|hk`: headline sentiment, themes, market posture, and optional AI overlay

Static snapshots also include `information_signs.json`, which records public Lance/RIA commentary and official Federal Reserve/FRED context as information-only evidence with zero portfolio-decision weight. `market_opportunities.json` screens the full eligible liquid US equity universe into buy-candidate, hold/watch, and sell/avoid-review research lists with coverage and methodology disclosed in the payload and dashboard.

The recommended free/low-friction path is:

1. Generate public demo data from `example_config.yaml`:

```bash
python scripts/export_web_snapshot.py --config example_config.yaml --mode real --lookback-days 900
```

2. Build the frontend:

```bash
cd web
npm ci
npm run build
```

3. Deploy with Netlify using the root `netlify.toml`.

Netlify builds from `web/`, publishes `web/dist`, and sets `VITE_DATA_MODE=api` with a blank `VITE_API_BASE` so the browser calls the same-origin `/api/*` functions. The frontend still falls back to `/data/*.json` snapshots if an API request fails.

Keep personal `config.yaml` data private. If you generate snapshots from your real portfolio, treat the generated `web/public/data/*.json` files as sensitive unless the repo and Netlify site are private.

This public repository is demo-only. Do not wire personal holdings or brokerage exports into public scheduled workflows. Use a separate private repo or local-only config for your real portfolio.

## GitHub and CI/CD

The repository includes:
- `.github/workflows/ci.yml`: runs Python compile checks, unit tests, API sandbox smoke tests, snapshot export, and frontend build on push/PR.
- `.github/workflows/refresh-web-snapshot.yml`: refreshes `web/public/data/*.json` twice each weekday on GitHub's machines, or by manual trigger.
- `.github/workflows/data-freshness.yml`: opens an issue when a refresh is missed and closes it when the data is fresh again.
- `.github/workflows/refresh-web-snapshot-local-llm.yml`: optional second refresh on a self-hosted `local-llm` runner that enables Ollama/OpenAI-compatible sentiment only when the local model health check passes.
- `.github/workflows/weekly-historical-validation.yml`: refreshes the US/HK ten-year walk-forward validation on the 3090 Ti runner and republishes GitHub Pages.
- `.github/workflows/daily-portfolio-agent.yml`: runs the research agent and uploads report artifacts.

Required private repository secrets for hands-free deploys:
- `NETLIFY_AUTH_TOKEN`: Netlify personal access token used by GitHub Actions to deploy the rebuilt site.
- `NETLIFY_SITE_ID`: Netlify site id for deployment.

Repository secret for SEC filings research:
- `SEC_USER_AGENT`: a name and a monitored contact email, which the SEC requires. Without it the snapshot is still published, without SEC research.

Optional private repository secrets:
- `PORTFOLIO_CONFIG_YAML`: use this only in a private repo/fork. Public workflows in this repo intentionally use `example_config.yaml`.

The current Netlify site id is:

```text
fb8a2f11-95d3-45e9-bc1b-6357eb48a5bb
```

The project source repository is:

```text
https://github.com/JamesZCT/Portfolio_Investing_LR
```

The scheduled snapshot workflow commits refreshed public demo market data to `main`. Netlify production deploys are manual-only to avoid Free-plan credit burn.

The broad US market screen is implemented in `src/portfolio_agent/market_screener.py`. It queries US-listed equities above $2B market capitalization and 1M shares of three-month average daily volume, then ranks every eligible name with complete Yahoo trend fields. The labels are research shortlists, not personalized recommendations or automated orders.

`src/portfolio_agent/signal_history.py` keeps a forward record of those shortlists in `web/public/data/us/signals.csv` (one row per stock and day) and `signal_days.csv` (one row per day, with universe coverage and SPY). `scripts/record_signals.py` adds a day once, after the close, and never changes it. Returns after 1, 5 and 21 sessions are filled in when they exist and start at the next session's open. `signal_scores.json` holds the summary that the dashboard shows. See `docs/portfolio_optimization_and_validation.md` for how to read it.

## Free static hosting

The public demo is also designed to run as a pure static site on free static hosts:

- Cloudflare Pages production: `https://portfolio-investing-lr.pages.dev`
- GitHub Pages: `https://jameszct.github.io/Portfolio_Investing_LR/`
- Netlify: retained as a backup/manual production channel while credits are limited

GitHub Pages uses `VITE_DATA_MODE=static`, so it reads the committed `web/public/data/*.json` snapshots directly and does not call Netlify Functions or any hosted LLM. When a refresh workflow pushes new JSON to `main`, it also republishes GitHub Pages from that commit.

Usage controls:
- The hosted dashboard loads its default real-data view through `/api/bootstrap`, reducing startup function calls from several requests to one.
- The refresh workflows update the data but do not deploy to Netlify on every run.
- Netlify production deploys happen only when `deploy_to_netlify=true` is selected manually.
- `/api/quotes` provides live quotes on demand, while heavier strategy and backtest data comes from refreshed snapshots.
- News RSS is fetched during snapshot refresh, not on every page load.

Optional LLM overlay:
- Default: off. No token usage.
- Set `LLM_SENTIMENT_ENABLED=true` to opt in.
- Set `LLM_SENTIMENT_PROVIDER=ollama` for local Ollama, or `openai_compatible` for remote/cloud endpoints.
- Set `LLM_SENTIMENT_MODEL` to the model you want to use.
- For Ollama, optionally set `OLLAMA_BASE_URL`.
- For OpenAI-compatible endpoints, set `OPENAI_API_KEY` and optionally `OPENAI_BASE_URL`.

If the LLM call is unavailable, the system falls back to the deterministic news sentiment readout.

For an NVIDIA PC workflow, install a GitHub self-hosted runner with the `windows` and `local-llm` labels and run `Refresh Web Snapshot Local LLM`. That workflow uses `scripts/check_local_llm.py` before export, so Netlify receives generated JSON results without hosting or calling the model itself.

See `docs/local_llm_deployment.md` for Mac local, Windows/Linux NVIDIA GPU, and cloud deployment routes. See `docs/windows_nvidia_local_llm_setup.md` for the detailed Windows 3090 Ti / 3060 Ti setup runbook.
See `docs/public_private_split.md` for the public demo/private personal portfolio boundary.
See `docs/research_sources_integration.md` for adding private Gmail/Substack/newsletter research overlays such as Lance Roberts / Real Investment Advice.
See `docs/portfolio_optimization_and_validation.md` for optimization constraints, the validation protocol, known biases, and interpretation guidance.
The local research reader accepts normalized JSON/Markdown/text plus Gmail `.eml` and Google Takeout `.mbox` files from `C:\portfolio-research-digest`. Raw private messages are never committed by the public workflow.

## Market profiles

The dashboard supports one-click switching between:
- `us`: US equities from `example_config.yaml`
- `hk`: Hong Kong equities from `example_hk_config.yaml`

The scheduled refresh workflow exports both profiles:

```bash
python scripts/export_web_snapshot.py --config config.yaml --out-dir web/public/data/us --mode real --lookback-days 900
python scripts/export_web_snapshot.py --config example_hk_config.yaml --out-dir web/public/data/hk --mode real --lookback-days 900
```

Hong Kong tickers use Yahoo Finance symbols such as `0700.HK`, `9988.HK`, and `2800.HK`.

The frontend also includes a local research portfolio editor. Edited weights are stored only in browser `localStorage`; they are not uploaded and do not represent brokerage execution.

## Config

Use `config.yaml` (or start from `example_config.yaml`):
- `positions`: current portfolio weights (sum near `1.0`)
- `target_weights`: strategic weights (sum near `1.0`)
- `ticker_sector`: ticker to sector mapping
- `sector_etfs`: sector proxy tickers for signal detection
- `entry_prices`: used by stop-loss logic
- `notifications`: channel environment variable names and dry-run toggle

## Output structure

- `outputs/sector_signals.csv`
- `outputs/rebalance_suggestions.csv`
- `outputs/ml_risk_predictions.csv`
- `outputs/summary.md`
- `outputs/charts/sector_zscores.png`
- `outputs/charts/valuation_bands.png`
- `outputs/charts/position_vs_target.png`
- `outputs/charts/sector_concentration.png`
- `outputs/backtest/backtest_equity_curve.csv`
- `outputs/backtest/backtest_trades.csv`
- `outputs/backtest/backtest_summary.md`
- `outputs/backtest/charts/equity_curve.png`
- `outputs/backtest/charts/drawdown.png`
- `outputs/backtest/charts/turnover.png`
- `outputs/daily/YYYY-MM-DD/...`

## Disclaimer

This is educational workflow tooling, not financial advice.
Validate tax, liquidity, risk, and execution constraints before trading.
