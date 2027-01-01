"""Review the newest earnings reports of the companies in the portfolio, from their SEC filings.

Only companies that filed something new are read again. With --model, a local model on Ollama adds a few sentences to
each review that has none yet.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from portfolio_agent.config import load_config
from portfolio_agent.earnings_reading import read_reviews
from portfolio_agent.earnings_review import update_reviews
from portfolio_agent.sec_fundamentals import SecFundamentalsClient
from portfolio_agent.sentiment import call_ollama_model


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_FILE = PROJECT_ROOT / "web" / "public" / "data" / "us" / "earnings_reviews.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(PROJECT_ROOT / "example_config.yaml"))
    parser.add_argument("--tickers", help="Companies to review, such as AAPL,MSFT. The default is the config's portfolio.")
    parser.add_argument("--out", help="The file to update. The default is the one that the dashboard shows.")
    parser.add_argument("--model", help="A model on the local Ollama server, such as qwen3:14b.")
    parser.add_argument("--reread", action="store_true", help="Let the model read every review again, such as with qwen3:30b.")
    parser.add_argument("--timeout", type=float, default=300, help="Seconds the model may take for one company.")
    args = parser.parse_args()
    if args.tickers and not args.out:
        parser.error("--tickers needs --out, because the dashboard's file holds the whole portfolio")

    if args.tickers:
        tickers = [ticker.strip().upper() for ticker in args.tickers.split(",") if ticker.strip()]
    else:
        universe = load_config(args.config).universe
        tickers = sorted({*universe.positions, *universe.target_weights})
    try:
        client = SecFundamentalsClient()
    except ValueError as exc:
        print(f"No review: {exc}")
        return 0

    path = Path(args.out) if args.out else DASHBOARD_FILE
    stored = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    payload = update_reviews(tickers, client, stored)

    def save() -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    save()
    for review in payload["companies"]:
        print(f"{review['ticker']}: {review['report']['form']} of {review['report']['filed']}. {review['takeaway']['en']}")
    for problem in payload["problems"]:
        print(f"{problem['ticker']}: {problem['problem']}")

    if args.model:

        def ask(prompt: str, answer_format: dict) -> str | None:
            return call_ollama_model(
                prompt,
                args.model,
                answer_format=answer_format,
                context_tokens=8192,
                max_tokens=1200,
                timeout=args.timeout,
            )

        print("Local model:", read_reviews(payload, ask, args.model, reread=args.reread, save=save))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
