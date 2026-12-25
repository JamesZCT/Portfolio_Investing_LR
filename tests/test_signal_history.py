from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from portfolio_agent.signal_history import SignalHistory


SESSIONS = pd.bdate_range("2026-03-02", periods=30)


def screen(date: str, generated_at: str, buy: list[str], sell: list[str] | None = None) -> dict:
    def rows(tickers: list[str]) -> list[dict]:
        return [{"ticker": ticker, "score": 90.0, "price": 100.0} for ticker in tickers]

    return {
        "status": "available",
        "generated_at": generated_at,
        "universe": {"latest_price_date": date, "analyzed_count": 95, "eligible_total": 100},
        "buy_candidates": rows(buy),
        "hold_watch": [],
        "sell_avoid": rows(sell or []),
    }


def history_of(*screens: dict) -> SignalHistory:
    with tempfile.TemporaryDirectory() as empty:
        history = SignalHistory.load(Path(empty))
    for item in screens:
        history.record(item)
    return history


def prices(**changes: dict[int, float]) -> pd.DataFrame:
    """Opening prices of 100 on every session, with some sessions changed by their position."""
    frame = pd.DataFrame(100.0, index=SESSIONS, columns=list({"SPY": {}, **changes}))
    for ticker, by_session in changes.items():
        for position, value in by_session.items():
            frame.loc[SESSIONS[position], ticker] = value
    return frame


class RecordTests(unittest.TestCase):
    def test_only_the_first_screen_after_the_close_is_recorded(self) -> None:
        history = history_of(
            screen("2026-03-02", "2026-03-02T19:47:00+00:00", ["DURING"]),
            screen("2026-03-02", "2026-03-02T22:37:00+00:00", ["AFTER"]),
            screen("2026-03-02", "2026-03-03T13:39:00+00:00", ["LATER"]),
        )
        self.assertEqual(history.signals["ticker"].tolist(), ["AFTER"])
        self.assertEqual(history.days["recorded_at"].tolist(), ["2026-03-02T22:37:00+00:00"])

    def test_the_next_morning_still_counts_when_the_evening_was_missed(self) -> None:
        history = history_of(screen("2026-03-02", "2026-03-03T13:39:00+00:00", ["A"]))
        self.assertEqual(history.days["date"].tolist(), ["2026-03-02"])

    def test_a_failed_screen_is_not_recorded(self) -> None:
        self.assertTrue(history_of({"status": "unavailable", "universe": {"latest_price_date": None}}).days.empty)

    def test_the_record_survives_saving_and_loading(self) -> None:
        # NA is a real ticker, and must not be read back as a missing value.
        history = history_of(screen("2026-03-02", "2026-03-02T22:00:00+00:00", ["NA", "B"]))
        history.fill_returns(prices(NA={2: 110.0}, B={2: 90.0}))
        with tempfile.TemporaryDirectory() as tmp:
            history.save(Path(tmp))
            loaded = SignalHistory.load(Path(tmp))
        pd.testing.assert_frame_equal(loaded.signals, history.signals)
        pd.testing.assert_frame_equal(loaded.days, history.days)


class ReturnTests(unittest.TestCase):
    def test_returns_start_at_the_next_open(self) -> None:
        history = history_of(screen("2026-03-02", "2026-03-02T22:00:00+00:00", ["A"]))
        # The jump from the signal day (0) to the next open (1) cannot be earned, so it must not count.
        history.fill_returns(prices(A={0: 50.0, 2: 110.0, 6: 120.0, 22: 80.0}))
        self.assertEqual(history.signals.loc[0, ["return_1d", "return_5d", "return_21d"]].tolist(), [0.1, 0.2, -0.2])

    def test_returns_wait_until_their_day_has_come(self) -> None:
        history = history_of(screen("2026-03-02", "2026-03-02T22:00:00+00:00", ["A"]))
        history.fill_returns(prices(A={2: 110.0}).iloc[:3])
        self.assertEqual(history.signals.loc[0, "return_1d"], 0.1)
        self.assertTrue(history.signals.loc[0, ["return_5d", "return_21d"]].isna().all())
        self.assertEqual(history.tickers_to_price(), ["A", "SPY"])

    def test_a_filled_return_is_never_changed(self) -> None:
        history = history_of(screen("2026-03-02", "2026-03-02T22:00:00+00:00", ["A"]))
        history.fill_returns(prices(A={2: 110.0}))
        history.fill_returns(prices(A={2: 500.0}))
        self.assertEqual(history.signals.loc[0, "return_1d"], 0.1)
        self.assertEqual(history.tickers_to_price(), ["SPY"])


class ScoreTests(unittest.TestCase):
    def score(self, history: SignalHistory, opens: pd.DataFrame) -> tuple[dict, dict[str, dict]]:
        history.fill_returns(opens)
        scores = history.scores(opens.index.strftime("%Y-%m-%d").tolist())
        return scores, {group["group"]: group for group in scores["groups"]}

    def test_excess_and_hit_rate_are_measured_against_the_benchmark(self) -> None:
        history = history_of(screen("2026-03-02", "2026-03-02T22:00:00+00:00", ["UP", "FLAT"], ["DOWN"]))
        opens = prices(SPY={2: 101.0}, UP={2: 105.0}, FLAT={}, DOWN={2: 90.0})
        _scores, groups = self.score(history, opens)
        buy, sell = groups["buy_candidate"]["horizons"][0], groups["sell_avoid"]["horizons"][0]
        self.assertAlmostEqual(buy["average_excess"], 0.015)
        self.assertEqual(buy["hit_rate"], 0.5)
        self.assertAlmostEqual(sell["average_excess"], -0.11)
        self.assertEqual(sell["hit_rate"], 1.0)

    def test_a_stock_without_a_price_is_counted_as_missing(self) -> None:
        history = history_of(screen("2026-03-02", "2026-03-02T22:00:00+00:00", ["A", "GONE"]))
        _scores, groups = self.score(history, prices(A={2: 110.0}))
        day_one = groups["buy_candidate"]["horizons"][0]
        self.assertEqual((day_one["signals"], day_one["missing"]), (1, 1))
        self.assertEqual(history.tickers_to_price(), ["GONE", "SPY"])

    def test_turnover_drawdown_and_coverage(self) -> None:
        history = history_of(
            screen("2026-03-02", "2026-03-02T22:00:00+00:00", ["A", "B"]),
            screen("2026-03-03", "2026-03-03T22:00:00+00:00", ["A", "C"]),
            screen("2026-03-05", "2026-03-05T22:00:00+00:00", ["X", "Y"]),
        )
        # Held one session each: +10% on both stocks, then -20%, then flat.
        rise, fall = {2: 110.0, 3: 88.0, 4: 88.0, 5: 88.0}, {}
        opens = prices(A=rise, B={2: 110.0}, C={2: 110.0, 3: 88.0}, X=fall, Y=fall)
        scores, groups = self.score(history, opens)
        buy = groups["buy_candidate"]
        # One of two names changed on March 3. March 5 follows a day without a record, so it is left out.
        self.assertEqual(buy["turnover"], 0.5)
        self.assertAlmostEqual(buy["drawdown"], -0.2)
        self.assertEqual((scores["recorded_days"], scores["market_days"]), (3, 30))
        self.assertEqual(scores["universe_coverage"], 0.95)

    def test_overlapping_periods_are_counted_once(self) -> None:
        dates = [day.strftime("%Y-%m-%d") for day in SESSIONS[:7]]
        history = history_of(*[screen(date, f"{date}T22:00:00+00:00", ["A"]) for date in dates])
        _scores, groups = self.score(history, prices(A={}))
        one, five, month = groups["buy_candidate"]["horizons"]
        self.assertEqual([one["days"], five["days"], month["days"]], [7, 7, 7])
        self.assertEqual([one["separate_periods"], five["separate_periods"], month["separate_periods"]], [7, 2, 1])


if __name__ == "__main__":
    unittest.main()
