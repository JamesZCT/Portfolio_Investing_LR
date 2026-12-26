"""Check that the published market data is fresh, and keep one GitHub issue open while it is not."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from portfolio_agent.freshness import find_problems


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MARKETS = ("us", "hk")
ISSUE_TITLE = "Market data is out of date"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default=str(PROJECT_ROOT / "web" / "public" / "data"))
    parser.add_argument(
        "--issue",
        action="store_true",
        help="Report through a GitHub issue instead of the exit code. Needs the gh command and GH_TOKEN.",
    )
    args = parser.parse_args()

    problems = check_markets(Path(args.data_dir), datetime.now(timezone.utc))
    print("\n".join(problems) if problems else "The data for both markets is fresh.")
    if args.issue:
        print(sync_issue(problems))
        return 0
    return 1 if problems else 0


def check_markets(data_dir: Path, now: datetime) -> list[str]:
    problems: list[str] = []
    for market in MARKETS:
        path = data_dir / market / "health.json"
        try:
            found = find_problems(json.loads(path.read_text(encoding="utf-8")), now)
        except (OSError, ValueError, KeyError) as exc:
            found = [f"health.json cannot be read: {exc!r}"]
        problems.extend(f"{market.upper()}: {problem}" for problem in found)
    return problems


def sync_issue(problems: list[str], gh: Callable[..., str] | None = None) -> str:
    """Open the issue when the data goes stale, keep its text current, and close it once the data is fresh."""
    gh = gh or _gh
    open_issues = json.loads(gh("issue", "list", "--state", "open", "--limit", "500", "--json", "number,title"))
    number = next((str(issue["number"]) for issue in open_issues if issue["title"] == ISSUE_TITLE), None)

    if not problems:
        if number is None:
            return "No open issue."
        gh("issue", "close", number, "--comment", "The data for both markets is fresh again.")
        return f"Closed issue #{number}."

    body = _issue_body(problems)
    if number is None:
        # Assigning the owner sends a notification even if they do not watch the repository.
        gh("issue", "create", "--title", ISSUE_TITLE, "--body", body, "--assignee", os.environ["GITHUB_REPOSITORY_OWNER"])
        return "Opened an issue."
    gh("issue", "edit", number, "--body", body)
    return f"Issue #{number} is still open."


def _issue_body(problems: list[str]) -> str:
    actions = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/refresh-web-snapshot.yml"
    return "\n".join(
        [
            *[f"- {problem}" for problem in problems],
            "",
            f"Open the latest run of [Refresh Web Snapshot]({actions}) to see why, then run it again.",
            "This issue closes by itself after the next successful refresh.",
        ]
    )


def _gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, stdout=subprocess.PIPE, text=True).stdout


if __name__ == "__main__":
    raise SystemExit(main())
