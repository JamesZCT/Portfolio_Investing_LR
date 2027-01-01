"""An optional reading of a review by a local language model.

Rules choose what the model is asked. A topic without evidence in the review is left out, because a model fills such a
gap with what it remembers. Every number that it writes has to stand in the evidence of the topic, or the sentence is
dropped. What is left is shown as an inference, apart from the filed facts, and no score, warning or position size
reads it.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from .earnings_documents import SEVERE_RISK


TOPICS = {
    "guidance": "what the company expects next",
    "capital": "what the company does with its money",
    "main_risk": "the warning that matters most, usually the first one",
    "what_changed": "how the business did against the year before",
}
MONEY_FIGURES = {"capital_spending": "Capital spending", "free_cash_flow": "Free cash flow", "debt": "Debt"}
PAYOUT_FIGURES = {"buybacks": "Share buybacks", "dividends": "Dividends paid"}
BUSINESS_FIGURES = {
    "revenue": "Revenue",
    "operating_margin": "Operating margin",
    "net_income": "Net income",
    "diluted_eps": "Earnings per share",
    "net_interest_income": "Net interest income",
    "credit_provision": "Money set aside for bad loans",
}
PERIODS = {
    0: "on the last day",
    **dict.fromkeys((13, 14), "in the quarter"),
    **dict.fromkeys((26, 27), "in 6 months"),
    **dict.fromkeys((39, 40), "in 9 months"),
    **dict.fromkeys((52, 53), "in the year"),
}
ADVICE = re.compile(
    r"\b(?:buy(?! ?back)|sell|should|recommend\w*|undervalued|overvalued|bullish|bearish)\b|买入|卖出|建议|应该|应当|推荐|看涨|看跌",
    re.IGNORECASE,
)
LONGEST_SENTENCE = 400
# What follows a number belongs to it: 13% is not 13 weeks, and $8.9B is not $8.9M. Chinese counts in 亿 (100 million).
# The digits in names such as Q3 and CET1 are not numbers.
NUMBER = re.compile(
    r"(?<![A-Za-z\d])(?P<digits>\d[\d,]*(?:\.\d+)?)\s*(?:(?P<unit>%|percent(?![a-z])|(?:percentage )?points?|个?百分点|weeks?|months?|周|个?月)"
    r"|(?P<size>trillion|billion|million|[tbm](?![a-z])|万亿|十亿|亿|百万|万))?",
    re.IGNORECASE,
)
SIZES = {"t": 1e12, "b": 1e9, "m": 1e6, "万亿": 1e12, "十亿": 1e9, "亿": 1e8, "百万": 1e6, "万": 1e4}


def read_reviews(
    payload: dict[str, Any],
    ask: Callable[[str, dict[str, Any]], str | None],
    model: str,
    *,
    reread: bool = False,
    save: Callable[[], None] = lambda: None,
) -> dict[str, int]:
    """Add a reading to the reviews that have none, or to all with `reread`. Returns what happened.

    `ask` gets the prompt and the JSON schema of the answer. `save` is called after each company, so that a run that
    is stopped keeps what it has.
    """
    counts = {"read": 0, "sentences": 0, "dropped": 0, "without_answer": 0}
    unanswered = 0
    for review in payload["companies"]:
        facts = evidence(review)
        if not facts or (review["reading"] and not reread):
            continue
        sentences, dropped = checked_sentences(ask(prompt(review, facts), answer_format(facts)), facts, _subject(review))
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


def evidence(review: dict[str, Any]) -> dict[str, dict[str, str]]:
    """What the model may use for each topic, one line per id. A topic without a line is left out."""
    said: dict[str, list[str]] = {"guidance": [], "capital": []}
    for statement in review["statements"]:
        said[statement["topic"]].append(" ".join(filter(None, (statement["context"], statement["text"]))))
    figures = {figure["id"]: figure for figure in review["figures"]}
    # The company's words about payouts are often for the quarter, and the figures for the year so far. Given both, the
    # model adds them up.
    payouts = said["capital"] or _figure_lines(figures, PAYOUT_FIGURES)
    risks = review["risk_factors"]["new"]
    severe = [risk for risk in risks if re.search(SEVERE_RISK, risk, re.IGNORECASE)]
    found = {
        "guidance": said["guidance"],
        "capital": payouts + _figure_lines(figures, MONEY_FIGURES),
        # The warnings about new risks are left out, because the risks stand here in full.
        "main_risk": [f"New in the risk section: {risk}" for risk in severe]
        + [warning["text"]["en"] for warning in review["warnings"] if not warning["id"].endswith(("_risk", "_risks"))]
        + [f"New in the risk section: {risk}" for risk in risks[:6] if risk not in severe],
        "what_changed": _figure_lines(figures, BUSINESS_FIGURES)
        + [check["text"] for check in review["specialist_checks"] if check["text"]],
    }
    return {
        topic: {f"{topic[0].upper()}{number}": line for number, line in enumerate(lines, 1)}
        for topic, lines in found.items()
        if lines
    }


def prompt(review: dict[str, Any], facts: dict[str, dict[str, str]]) -> str:
    topics = "\n\n".join(
        "\n".join([f"{topic}: {TOPICS[topic]}", *(f"{name} {line}" for name, line in lines.items())])
        for topic, lines in facts.items()
    )
    return f"""Summarize a company's newest earnings report for a reader who is not an accountant. Write one short sentence for each topic.

Company: {_subject(review)}

Topics, each with its evidence:

{topics}

Rules:
- Use only the evidence of the topic. Choose the one to three lines that matter most, put their ids in "sources", and write the sentence from these lines.
- Say only what the lines say. Add no cause, consequence or opinion, and give no advice.
- Copy numbers as they are. Do not work out new ones. Lines can cover different periods: name the period of an amount that is not for the quarter.
- "en" has at most 30 words. "zh" says the same in natural Simplified Chinese.
- Amounts in Chinese: {_amounts_in_chinese(topics)}

Example for another company:
"what_changed": {{"sources": ["W1", "W3"], "en": "Revenue rose 12% to $4.1B, while net income fell 5% to $610.0M.", "zh": "营收增长 12%，达到 41 亿美元；净利润下降 5%，降至 6.1 亿美元。"}}

Answer with JSON that has these keys: {", ".join(facts)}."""


def answer_format(facts: dict[str, dict[str, str]]) -> dict[str, Any]:
    """The JSON schema of the answer. The sources come first, so that the model chooses before it writes."""
    return {
        "type": "object",
        "properties": {
            topic: {
                "type": "object",
                "properties": {
                    "sources": {"type": "array", "items": {"type": "string", "enum": list(lines)}, "minItems": 1, "maxItems": 3},
                    "en": {"type": "string"},
                    "zh": {"type": "string"},
                },
                "required": ["sources", "en", "zh"],
            }
            for topic, lines in facts.items()
        },
        "required": list(facts),
    }


def checked_sentences(
    answer: str | None, facts: dict[str, dict[str, str]], subject: str
) -> tuple[list[dict[str, Any]] | None, int]:
    """The sentences that pass, each with its evidence, and how many were dropped. None without an answer."""
    start, end = (answer or "").find("{"), (answer or "").rfind("}")
    try:
        written = json.loads((answer or "")[start : end + 1])
    except ValueError:
        return None, 0
    kept, dropped = [], 0
    for topic, lines in facts.items():
        item = written.get(topic)
        if not isinstance(item, dict):
            continue
        texts = [str(item.get(language, "")).strip() for language in ("en", "zh")]
        based_on = _based_on(texts, item.get("sources") or [], lines, subject)
        if based_on and all(0 < len(text) <= LONGEST_SENTENCE and not ADVICE.search(text) for text in texts):
            kept.append({"topic": topic, "en": texts[0], "zh": texts[1], "based_on": based_on})
        else:
            dropped += 1
    return kept, dropped


def _based_on(texts: list[str], named: list[str], lines: dict[str, str], subject: str) -> list[str]:
    """The lines that the model named, and those that hold its other numbers. None at all when a number stands nowhere."""
    chosen = [name for name in lines if name in named]
    for number in _numbers(" ".join(texts)):
        if any(_holds(text, number) for text in (subject, *(lines[name] for name in chosen))):
            continue
        holder = next((name for name, line in lines.items() if _holds(line, number)), None)
        if holder is None:
            return []
        chosen.append(holder)
    return [lines[name] for name in chosen]


def _holds(text: str, number: tuple[float, float, str]) -> bool:
    """Whether the number stands in the text. Without a unit, as in "$19.5 to $20.5 billion", only its digits count."""
    digits, value, kind = number
    return any(
        kind == other_kind and math.isclose(value, other_value) if kind and other_kind else digits == other_digits
        for other_digits, other_value, other_kind in _numbers(text)
    )


def _numbers(text: str) -> list[tuple[float, float, str]]:
    return [_number(match) for match in NUMBER.finditer(text)]


def _number(match: re.Match[str]) -> tuple[float, float, str]:
    """A number as its digits, its value and its kind, so that $130.0 billion, $130B and 1300 亿 are the same."""
    digits = float(match["digits"].replace(",", ""))
    unit, size = (match["unit"] or "").lower(), (match["size"] or "").lower()
    if size:
        return digits, digits * (SIZES.get(size) or SIZES[size[0]]), "amount"
    if unit in {"%", "percent"}:
        return digits, digits, "percent"
    return digits, digits, "points" if unit.endswith(("point", "points", "百分点")) else unit and "time"


def _amounts_in_chinese(text: str) -> str:
    """"$4.1B = 41 亿美元" for each dollar amount. Without it, a small model is often wrong by a factor of ten."""
    found = {}
    for match in NUMBER.finditer(text):
        _, value, kind = _number(match)
        if kind == "amount" and text[match.start() - 1] == "$":
            in_chinese = f"{value / 1e8:g} 亿美元" if value >= 1e8 else f"{value / 1e4:g} 万美元"
            found[text[match.start() - 1 : match.end()]] = in_chinese
    return ", ".join(f"{amount} = {in_chinese}" for amount, in_chinese in found.items())


def _subject(review: dict[str, Any]) -> str:
    report = review["report"]
    return f"{review['name']} ({review['ticker']}), {report['form']} for the period to {report['period_end']}, filed {report['filed']}"


def _figure_lines(figures: dict[str, dict[str, Any]], names: dict[str, str]) -> list[str]:
    """Lines such as "Revenue: $4.1B in the quarter, up 12% from $3.7B a year before"."""
    return [f"{label}: {_figure_text(figures[name])}" for name, label in names.items() if name in figures]


def _figure_text(figure: dict[str, Any]) -> str:
    def written(value: float) -> str:
        if figure["unit"] == "percent":
            return f"{value:.1f}%"
        if figure["unit"] == "usd_per_share":
            return f"{'-' if value < 0 else ''}${abs(value):.2f}"
        size, letter = next((pair for pair in ((1e9, "B"), (1e6, "M")) if abs(value) >= pair[0]), (1, ""))
        return f"{'-' if value < 0 else ''}${abs(value) / size:,.1f}{letter}"

    weeks, before, change = figure["weeks"], figure["before"], figure["change"]
    text = f"{written(figure['value'])} {PERIODS.get(weeks, f'in {weeks} weeks')}"
    if before is None:
        return text
    earlier = f"{written(before)} {'a year before' if weeks else 'on ' + str(figure['before_end'])}"
    if change is None:
        return f"{text}, {earlier}"
    size = f"{abs(change):.0f}" if abs(change) >= 10 else f"{abs(change):.1f}"
    return f"{text}, {'down' if change < 0 else 'up'} {size}{' points' if figure['unit'] == 'percent' else '%'} from {earlier}"
