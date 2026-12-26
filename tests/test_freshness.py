from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from portfolio_agent.freshness import NEW_YORK, find_problems, fresh_until


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from check_data_freshness import ISSUE_TITLE, check_markets, sync_issue  # noqa: E402


def ny(day: int, hour: int, minute: int = 0, month: int = 12) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=NEW_YORK)


def health(generated_at: datetime, **changes) -> dict:
    return {
        "generated_at": generated_at.isoformat(),
        "market": "us",
        "mode": "real",
        "price_as_of": "2026-12-23",
        "days_since_price": 0,
        "stale_price": False,
        "market_screen_status": "available",
        **changes,
    }


class FreshUntilTests(unittest.TestCase):
    def test_post_close_snapshot_lasts_until_the_next_weekday_evening(self) -> None:
        self.assertEqual(fresh_until(ny(22, 17, 41)), ny(23, 20))

    def test_pre_open_snapshot_only_lasts_until_the_same_evening(self) -> None:
        self.assertEqual(fresh_until(ny(22, 8, 41)), ny(22, 20))

    def test_friday_evening_snapshot_covers_the_weekend(self) -> None:
        self.assertEqual(fresh_until(ny(18, 17, 41)), ny(21, 20))

    def test_summer_and_winter_time_use_the_new_york_clock(self) -> None:
        self.assertEqual(fresh_until(ny(6, 17, 41, month=3)).isoformat(), "2026-03-09T20:00:00-04:00")
        self.assertEqual(fresh_until(ny(30, 17, 41, month=10)).isoformat(), "2026-11-02T20:00:00-05:00")


class FindProblemsTests(unittest.TestCase):
    def test_fresh_snapshot_has_no_problems(self) -> None:
        self.assertEqual(find_problems(health(ny(23, 17, 41)), ny(24, 19, 59)), [])

    def test_a_missed_post_close_refresh_shows_the_same_evening(self) -> None:
        problems = find_problems(health(ny(24, 8, 41)), ny(24, 20, 15))
        self.assertEqual(
            problems,
            [
                "The newest snapshot is from Thu Dec 24, 2026, 08:41 New York time. "
                "The next one was due by Thu Dec 24, 2026, 20:00 New York time."
            ],
        )

    def test_old_prices_sandbox_data_and_a_failed_screen_are_reported(self) -> None:
        now = ny(24, 18)
        self.assertIn("6 days", find_problems(health(now, stale_price=True, days_since_price=6), now)[0])
        self.assertIn("sandbox", find_problems(health(now, mode="sandbox"), now)[0])
        self.assertIn("screen failed", find_problems(health(now, market_screen_status="unavailable"), now)[0])
        self.assertEqual(find_problems(health(now, market="hk", market_screen_status="unavailable"), now), [])

    def test_missing_market_file_is_a_problem_of_that_market(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "us").mkdir()
            (Path(tmp) / "us" / "health.json").write_text(json.dumps(health(ny(24, 17, 41))), encoding="utf-8")
            problems = check_markets(Path(tmp), ny(24, 21))
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("HK: health.json cannot be read"))


class SyncIssueTests(unittest.TestCase):
    def setUp(self) -> None:
        patch = mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "owner/lab", "GITHUB_REPOSITORY_OWNER": "owner"})
        patch.start()
        self.addCleanup(patch.stop)
        self.calls: list[tuple[str, ...]] = []

    def gh(self, open_issues: list[dict]):
        def run(*args: str) -> str:
            self.calls.append(args)
            return json.dumps(open_issues) if args[:2] == ("issue", "list") else ""

        return run

    def test_stale_data_opens_one_issue_for_the_owner(self) -> None:
        sync_issue(["US: The snapshot has no price date."], self.gh([{"number": 2, "title": "Something else"}]))
        create = self.calls[-1]
        self.assertEqual(create[:4], ("issue", "create", "--title", ISSUE_TITLE))
        self.assertIn("- US: The snapshot has no price date.", create[5])
        self.assertEqual(create[-2:], ("--assignee", "owner"))

    def test_an_open_issue_is_updated_and_not_repeated(self) -> None:
        sync_issue(["US: still old"], self.gh([{"number": 7, "title": ISSUE_TITLE}]))
        self.assertEqual(self.calls[-1][:3], ("issue", "edit", "7"))

    def test_fresh_data_closes_the_issue(self) -> None:
        sync_issue([], self.gh([{"number": 7, "title": ISSUE_TITLE}]))
        self.assertEqual(self.calls[-1][:3], ("issue", "close", "7"))

    def test_fresh_data_without_an_issue_changes_nothing(self) -> None:
        sync_issue([], self.gh([]))
        self.assertEqual(len(self.calls), 1)


if __name__ == "__main__":
    unittest.main()
