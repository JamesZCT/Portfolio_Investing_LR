"""What a company says in its earnings release and in the risk section of its report, in its own words.

Rules pick whole sentences. They never rewrite one, so each can be found word for word in the linked document.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from .filing_text import Paragraph, sentences


AMOUNT = r"(?:\$\s?\d|\d\s?%|\b\d[\d,.]*\s(?:percent|billion|million|basis points)\b)"
AHEAD = r"\b(?:expects?|expected to|expecting|outlook|guidance|anticipates?|forecasts?|targets?|estimated)\b"
RESULTS = r"\b(?:revenues?|sales|earnings|EPS|income|margins?|expenses?|expenditures|cash flow|per share|ARR)\b"
# Definitions, notes and legal text that use the same words without saying anything about this quarter.
NOT_A_STATEMENT = (
    r"forward[- ]looking|differ materially|risks and uncertainties|no obligation|undertakes? no|reconcil|conference call"
    r"|webcast|non-GAAP (?:financial )?measures?\b|\bsee (?:page|note)|refer to|securities act|exchange act|www\.|https?:"
    r"|trademark|is defined as|is equal to|has the same economic effect|amounts? include|excludes? the impact"
)
BULLET = re.compile(r"^(?:n|o|–|—|-|\*|·)\s+")
END_OF_RELEASE = r"^(?:cautionary|forward[- ]looking|safe harbor|notice to investors|use of non-GAAP|non-GAAP (?:financial )?measures)"
CAPITAL_ACTION = (
    r"\b(?:repurchased|returned|declared|authori[sz]ed|approved|paid|will pay|increased|raised|returning|announced|signed|completed"
    r"|agree(?:d|ment) to acquire|definitive agreement)\b|\bdividends? of \$|\breturn \$|\brepurchases? (?:of|and) |\bnet repurchases"
)
CAPITAL_SUBJECT = r"\b(?:dividends?|repurchase[sd]?|buybacks?|shareholders|stockholders|to acquire|acquisition of|divestiture of)\b"
# What a general figure cannot show for these businesses, so a person must see it before trusting the rest.
SPECIALIST_CHECKS: dict[str, tuple[tuple[str, str], ...]] = {
    "bank": (
        ("capital_ratio", r"(?:\bCET1\b|common equity tier 1).*\bratio.*%"),
        ("interest_margin", r"\bnet interest (?:income|margin|yield)\b|\bNII\b"),
        ("credit_quality", r"\bnet charge-offs?\b|\bprovision for credit losses\b|\bnonperforming\b"),
    ),
    "insurance": (
        ("claims_ratio", r"\bmedical (?:care|cost|loss|benefits?) ratio\b|\bcombined ratio\b|\bloss ratio\b"),
        ("reserves", r"\breserve development\b|\bprior (?:accident|year|period)s?\b.*\b(?:reserve|development)"),
    ),
    "reit": (
        ("funds_from_operations", r"\bA?FFO\b|\bfunds from operations\b"),
        ("occupancy", r"\boccupan\w+|\boccupied\b"),
        ("debt_maturities", r"\bdebt maturit|\bweighted average (?:remaining )?(?:term|maturity)\b|\bmatur(?:es|ing) (?:in|through)\b"),
    ),
    "software": (("recurring_revenue", r"\bARR\b|\brecurring revenue\b|\bremaining performance obligations?\b|\bc?RPO\b"),),
}
SEVERE_RISK = r"material weakness|going concern|restate(?:ment|d)?\b"

ITEM_HEADING = re.compile(r"^(?:part\s+i+\W*)?item\s*(\d+[a-c]?)\b", re.IGNORECASE)
NO_CHANGE = re.compile(r"\bno(?:t been any)? material(?:ly)? (?:different|changes?)", re.IGNORECASE)
EXCEPT_BELOW = re.compile(r"\b(?:other than|except (?:as|for))\b", re.IGNORECASE)


def is_earnings_release(document: list[Paragraph]) -> bool:
    """Whether an exhibit is the release itself. Some companies list slides or tables before it."""
    opening = " ".join(paragraph.text for paragraph in document[:8])[:1500]
    return bool(re.search(r"press release|for immediate release|\b(?:announce|report)[sed]*\b.{0,120}\b(?:results|earnings|income)\b", opening, re.IGNORECASE))


def guidance(release: list[Paragraph], limit: int = 4) -> list[dict[str, str | None]]:
    """What the company expects. `context` is the sentence that announces a table, for a row taken from it."""
    found: list[tuple[int, str]] = []
    contexts = {}
    for text in _statements(release):
        if re.search(AHEAD, text, re.IGNORECASE) and re.search(RESULTS, text, re.IGNORECASE):
            score = 2 * bool(re.search(r"\b(?:revenues?|sales)\b", text, re.IGNORECASE))
            score += bool(re.search(r"\b(?:EPS|per share|margins?)\b", text, re.IGNORECASE))
            score += bool(re.search(r"\b(?:quarter|year|fiscal|FY\d\d|20\d\d)\b", text, re.IGNORECASE))
            found.append((score, text))
    for context, row in _guidance_rows(release):
        contexts[row] = context
        found.append((3, row))
    return [{"text": text, "context": contexts.get(text)} for text in _best(found, limit)]


def capital_allocation(release: list[Paragraph], limit: int = 2) -> list[dict[str, str | None]]:
    found = []
    for text in _statements(release):
        if re.search(CAPITAL_ACTION, text, re.IGNORECASE) and re.search(CAPITAL_SUBJECT, text, re.IGNORECASE):
            score = 2 * bool(re.search(r"\b(?:authori[sz]|approved|declared|increase|raised|to acquire)", text, re.IGNORECASE))
            score += bool(re.search(r"\b(?:returned|repurchased?)\b", text, re.IGNORECASE))
            found.append((score, text))
    return [{"text": text, "context": None} for text in _best(found, limit)]


def specialist_checks(release: list[Paragraph], business_model: str) -> list[dict[str, Any]]:
    """One entry per check. `text` is None when the release does not say it, which a person then has to look up."""
    said = list(_statements(release))
    rows = [paragraph.text for paragraph in release if paragraph.is_table_row and re.search(r"\d", paragraph.text)]
    checks = []
    for name, pattern in SPECIALIST_CHECKS.get(business_model, ()):
        matches = [(match.start(), text) for text in said if (match := re.search(pattern, text, re.IGNORECASE))]
        # The sentence that is about the subject names it early.
        text = min(matches, key=lambda match: match[0])[1] if matches else None
        named_rows = (row for row in rows if re.search(pattern, row.split(" | ")[0], re.IGNORECASE))
        checks.append({"id": name, "text": text or next(named_rows, None)})
    return checks


def exhibits(index_page: str) -> list[str]:
    """The addresses of the "EX-99" documents, which hold the earnings release, in the order of the filing."""
    found = []
    for row in re.findall(r"<tr.*?</tr>", index_page, re.DOTALL | re.IGNORECASE):
        link = re.search(r'href="(/Archives/[^"]+\.(?:htm|html|txt))"', row, re.IGNORECASE)
        if link and re.search(r">\s*EX-99[^<]*<", row):
            found.append(f"https://www.sec.gov{link.group(1)}")
    return found


def risk_section(report: list[Paragraph]) -> list[Paragraph]:
    """Item 1A. Its name also stands in the table of contents and on top of some pages, so the longest part counts."""
    longest: list[Paragraph] = []
    for start, paragraph in enumerate(report):
        if _item(paragraph) != "1a":
            continue
        rest = range(start + 1, len(report))
        end = next((i for i in rest if _item(report[i]) not in {None, "1a"}), len(report))
        if end - start > len(longest):
            longest = report[start:end]
    return longest


def compares_with_annual_report(report: list[Paragraph]) -> bool:
    return bool(_headings(risk_section(report)))


def risk_changes(report: list[Paragraph], annual_report: list[Paragraph] | None) -> dict[str, Any]:
    """Which risks the report names that the annual report before it did not."""
    section = risk_section(report)
    text = " ".join(paragraph.text for paragraph in section)
    headings = _headings(section)
    if not section:
        return {"status": "no_section", "new": []}
    if not headings:
        unchanged = NO_CHANGE.search(text) and not EXCEPT_BELOW.search(text)
        return {"status": "unchanged" if unchanged else "points_to_annual_report", "new": []}
    before = risk_section(annual_report or [])
    if not before:
        return {"status": "not_compared", "new": []}
    known_headings = [_words(heading) for heading in _headings(before)]
    known_phrases = _phrases(" ".join(paragraph.text for paragraph in before))
    new = [heading for heading in headings if not _is_known(heading, known_headings, known_phrases)]
    return {"status": "new_risks" if new else "no_new_risks", "new": new}


def _statements(release: list[Paragraph]) -> Iterator[str]:
    """Sentences with an amount in them, up to the legal part of the release."""
    for written in _whole_lines(release):
        if re.match(END_OF_RELEASE, written, re.IGNORECASE):
            return
        for sentence in sentences(written):
            text = BULLET.sub("", sentence).strip("“”\" ")
            if 30 <= len(text) <= 420 and re.search(AMOUNT, text) and not re.search(NOT_A_STATEMENT, text, re.IGNORECASE):
                yield text


def _whole_lines(release: list[Paragraph]) -> list[str]:
    """The written paragraphs, with a sentence that runs on in the next line put together again."""
    lines: list[str] = []
    for paragraph in release:
        if paragraph.is_table_row:
            continue
        runs_on = paragraph.text[:1].islower() and not BULLET.match(paragraph.text)
        if runs_on and lines and lines[-1][-1] not in ".!?:;":
            lines[-1] = f"{lines[-1]} {paragraph.text}"
        else:
            lines.append(paragraph.text)
    return lines


def _guidance_rows(release: list[Paragraph]) -> Iterator[tuple[str, str]]:
    """Rows such as "Total revenue | $7.30 billion to $7.35 billion", each with the sentence that announces the table."""
    announcement = ""
    for paragraph in release:
        if not paragraph.is_table_row:
            announcement = paragraph.text
        elif re.search(r"\b(?:guidance|targets|outlook)\b", announcement, re.IGNORECASE):
            subject = re.match(r"[^|%]{0,40}\b(?:revenues?|sales|earnings per share|EPS|FFO per share)\b[^|%]{0,20}\|", paragraph.text)
            if subject and re.search(r"\d[\d.,]*\s*(?:billion|%)?\s*(?:to|–|-)\s*~?\$?\d", paragraph.text):
                yield announcement, paragraph.text


def _best(found: list[tuple[int, str]], limit: int) -> list[str]:
    """The highest scores, without repeats of the same amounts, in the order of the document."""
    chosen: list[tuple[int, str]] = []
    for position, (_, text) in sorted(enumerate(found), key=lambda item: (-item[1][0], item[0])):
        amounts = set(re.findall(r"\d[\d,.]*\d|\d", text))
        if all(len(amounts - set(re.findall(r"\d[\d,.]*\d|\d", other))) > len(amounts) / 2 for _, other in chosen):
            chosen.append((position, text))
        if len(chosen) == limit:
            break
    return [text for _, text in sorted(chosen)]


def _item(paragraph: Paragraph) -> str | None:
    match = ITEM_HEADING.match(paragraph.text)
    return match.group(1).lower() if match else None


def _headings(section: list[Paragraph]) -> list[str]:
    """The bold or italic sentences that name one risk each. Titles of groups of risks are shorter."""
    return [
        paragraph.lead
        for paragraph in section[1:]
        if not paragraph.is_table_row
        and 8 <= len(paragraph.lead.split()) <= 70
        and (paragraph.lead.endswith(".") or paragraph.lead == paragraph.text)
    ]


def _is_known(heading: str, known_headings: list[set[str]], known_phrases: set[tuple[str, ...]]) -> bool:
    words, phrases = _words(heading), _phrases(heading)
    if any(len(words & known) >= 0.6 * min(len(words), len(known)) for known in known_headings if known and words):
        return True
    return len(phrases & known_phrases) >= 0.5 * len(phrases)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]{4,}", text.lower()))


def _phrases(text: str, length: int = 4) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z]+", text.lower())
    return {tuple(words[i : i + length]) for i in range(len(words) - length + 1)}
