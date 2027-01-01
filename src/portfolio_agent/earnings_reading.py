"""An optional reading of a review by a local language model.

The model sees numbered evidence from the review and nothing else. Every sentence it writes has to name the evidence
that it rests on, and every number in it has to stand in that evidence. A sentence that fails is dropped. What is left
is shown as an inference, apart from the filed facts, and no score, warning or position size reads it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any


TOPICS = {
    "guidance": "what the company expects next",
    "capital": "what it does with its money: buybacks, dividends, investment, debt",
    "main_risk": "the most important risk in this evidence",
    "what_changed": "what is different from a year before",
}
ANSWER_FORMAT = {
    "type": "object",
    "properties": {
        topic: {
            "anyOf": [
                {"type": "null"},
                {
                    "type": "object",
                    "properties": {
                        "en": {"type": "string"},
                        "zh": {"type": "string"},
                        "sources": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["en", "zh", "sources"],
                },
            ]
        }
        for topic in TOPICS
    },
    "required": list(TOPICS),
}
FIGURE_NAMES = {
    "revenue": "Revenue",
    "operating_margin": "Operating margin",
    "net_income": "Net income",
    "diluted_eps": "Earnings per share",
    "net_interest_income": "Net interest income",
    "credit_provision": "Money set aside for bad loans",
    "operating_cash_flow": "Operating cash flow",
    "capital_spending": "Capital spending",
    "free_cash_flow": "Free cash flow",
    "buybacks": "Share buybacks",
    "dividends": "Dividends paid",
    "stock_pay": "Pay in shares",
    "diluted_shares": "Diluted shares",
    "debt": "Debt",
    "cash": "Cash",
    "receivables": "Money owed by customers",
    "inventory": "Inventory",
}
ADVICE = re.compile(
    r"\b(?:buy(?! ?back)|sell|should|recommend\w*|undervalued|overvalued|bullish|bearish)\b|买入|卖出|建议|应该|应当|推荐|看涨|看跌",
    re.IGNORECASE,
)
LONGEST_SENTENCE = 400


def read_reviews(
    payload: dict[str, Any],
    ask: Callable[[str], str | None],
    model: str,
    *,
    reread: bool = False,
    save: Callable[[], None] = lambda: None,
) -> dict[str, int]:
    """Add a reading to the reviews that have none, or to all with `reread`. Returns what happened.

    `save` is called after each company, so that a run that is stopped keeps what it has.
    """
    counts = {"read": 0, "sentences": 0, "dropped": 0, "without_answer": 0}
    unanswered = 0
    for review in payload["companies"]:
        if review["reading"] and not reread:
            continue
        facts = evidence(review)
        sentences, dropped = checked_sentences(ask(prompt(review, facts)), facts, _subject(review))
        if sentences is None:
            counts["without_answer"] += 1
            unanswered += 1
            if unanswered == 2:
                break
            continue
        unanswered = 0
        counts["read"] += 1
        counts["sentences"] += len(sentences)
        counts["dropped"] += dropped
        review["reading"] = {
            "model": model,
            "written_at": datetime.now(timezone.utc).isoformat(),
            "sentences": sentences,
            "dropped": dropped,
        }
        payload["updated_at"] = datetime.now(timezone.utc).isoformat()
        save()
    return counts


def evidence(review: dict[str, Any]) -> dict[str, str]:
    """What the model may use, one short line per id."""
    lines: dict[str, str] = {}
    for number, figure in enumerate(review["figures"], 1):
        lines[f"F{number}"] = _figure_line(figure)
    # The new risks follow in full.
    for number, warning in enumerate((item for item in review["warnings"] if not item["id"].endswith(("_risk", "_risks"))), 1):
        lines[f"W{number}"] = warning["text"]["en"]
    said = [(item["context"], item["text"]) for item in review["statements"]]
    said += [(None, check["text"]) for check in review["specialist_checks"] if check["text"]]
    for number, (context, text) in enumerate(said, 1):
        lines[f"S{number}"] = f"The company says: {context + ' ' if context else ''}{text}"
    for number, heading in enumerate(review["risk_factors"]["new"][:6], 1):
        lines[f"R{number}"] = f"New in the risk section: {heading}"
    return lines


def prompt(review: dict[str, Any], facts: dict[str, str]) -> str:
    topics = "\n".join(f"- {name}: {meaning}" for name, meaning in TOPICS.items())
    listed = "\n".join(f"{name} {text}" for name, text in facts.items())
    return f"""Write one short sentence per topic about a company's newest earnings report.

Company: {_subject(review)}

Evidence:
{listed}

Topics:
{topics}

Rules:
- Use only the evidence above. When it says nothing about a topic, answer null for that topic.
- "sources" holds the ids of the evidence that the sentence rests on, such as ["F1", "S2"].
- Copy every number exactly as the evidence writes it, in both languages: $115.8B stays $115.8B in Chinese.
- "en" has at most 30 words. "zh" says the same in Simplified Chinese.
- Describe. Give no advice and no view on buying, selling or the share price.

Answer with JSON: {{"guidance": {{"en": "...", "zh": "...", "sources": ["..."]}}, "capital": ..., "main_risk": ..., "what_changed": ...}}"""


def checked_sentences(
    answer: str | None, facts: dict[str, str], subject: str
) -> tuple[list[dict[str, Any]] | None, int]:
    """The sentences whose sources exist and hold all their numbers, and how many failed. None without an answer."""
    start, end = (answer or "").find("{"), (answer or "").rfind("}")
    try:
        written = json.loads((answer or "")[start : end + 1])
    except ValueError:
        return None, 0
    kept, dropped = [], 0
    for topic in TOPICS:
        item = written.get(topic)
        if not item:
            continue
        sources = [name for name in item.get("sources", []) if name in facts] if isinstance(item, dict) else []
        texts = [str(item.get(language, "")).strip() for language in ("en", "zh")] if sources else []
        allowed = _numbers(" ".join([subject, *(facts[name] for name in sources)]))
        if texts and all(
            0 < len(text) <= LONGEST_SENTENCE and _numbers(text) <= allowed and not ADVICE.search(text) for text in texts
        ):
            kept.append({"topic": topic, "en": texts[0], "zh": texts[1], "based_on": [facts[name] for name in sources]})
        else:
            dropped += 1
    return kept, dropped


def _subject(review: dict[str, Any]) -> str:
    report = review["report"]
    return f"{review['name']} ({review['ticker']}), {report['form']} for the period to {report['period_end']}, filed {report['filed']}"


def _figure_line(figure: dict[str, Any]) -> str:
    def written(value: float) -> str:
        if figure["unit"] == "percent":
            return f"{value:.1f}%"
        if figure["unit"] == "usd_per_share":
            return f"${value:.2f}"
        size, letter = next((pair for pair in ((1e9, "B"), (1e6, "M")) if abs(value) >= pair[0]), (1, ""))
        return f"{'-' if value < 0 else ''}{'' if figure['unit'] == 'shares' else '$'}{abs(value) / size:,.1f}{letter}"

    when = f"in {figure['weeks']} weeks" if figure["weeks"] else "on the last day"
    line = f"{FIGURE_NAMES[figure['id']]}: {written(figure['value'])} {when}"
    if figure["before"] is not None:
        line += f", {written(figure['before'])} {'a year before' if figure['weeks'] else 'on ' + str(figure['before_end'])}"
    if figure["change"] is not None:
        change = f"{figure['change']:+.0f}" if abs(figure["change"]) >= 10 else f"{figure['change']:+.1f}"
        line += f", {change}{' points' if figure['unit'] == 'percent' else '%'}"
    return line


def _numbers(text: str) -> set[str]:
    """Every number, written one way: 1,234.50 and 1234.5 are the same."""
    found = set()
    for number in re.findall(r"\d[\d,]*(?:\.\d+)?", text):
        plain = number.replace(",", "")
        found.add(plain.rstrip("0").rstrip(".") if "." in plain else plain)
    return found
