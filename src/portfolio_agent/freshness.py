"""Decide when a published snapshot is out of date.

The refresh runs after the US close on every weekday, holidays included. A snapshot therefore stays
fresh until the refresh after the next close has had time to finish. The export stores that moment as
`fresh_until`, so the website only has to compare one timestamp with the reader's clock.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo


NEW_YORK = ZoneInfo("America/New_York")
MARKET_CLOSE = time(16, 0)
REFRESH_DEADLINE = time(20, 0)


def fresh_until(generated_at: datetime) -> datetime:
    """Return the moment by which a newer snapshot must exist."""
    local = generated_at.astimezone(NEW_YORK)
    day = local.date()
    if local.time() >= MARKET_CLOSE:
        day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return datetime.combine(day, REFRESH_DEADLINE, tzinfo=NEW_YORK)


def find_problems(health: dict[str, Any], now: datetime) -> list[str]:
    """Return what is wrong with a published snapshot, in plain words. An empty list means it is fresh."""
    problems: list[str] = []
    if health.get("mode") != "real":
        problems.append("The snapshot holds sandbox prices, not real ones.")

    generated_at = datetime.fromisoformat(str(health["generated_at"]))
    due = fresh_until(generated_at)
    if now > due:
        problems.append(f"The newest snapshot is from {_label(generated_at)}. The next one was due by {_label(due)}.")

    if not health.get("price_as_of"):
        problems.append("The snapshot has no price date.")
    elif health.get("stale_price"):
        problems.append(
            f"The prices end on {health['price_as_of']}, "
            f"{health.get('days_since_price')} days before the snapshot was made."
        )

    # The broad screen covers US stocks only, so other markets report it as unavailable by design.
    if health.get("market") == "us" and health.get("market_screen_status") != "available":
        problems.append("The US market screen failed, so the snapshot has no buy, hold or sell candidates.")
    return problems


def _label(moment: datetime) -> str:
    local = moment.astimezone(NEW_YORK)
    return f"{local:%a %b} {local.day}, {local.year}, {local:%H:%M} New York time"
