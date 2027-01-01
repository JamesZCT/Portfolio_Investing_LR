"""The text of an SEC document, as paragraphs that can be quoted word for word."""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser


BLOCK_TAGS = {"p", "div", "li", "br", "hr", "ul", "ol", "table", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article"}
# Inline XBRL reports carry a hidden block with every tagged value. It is not part of what a person reads.
HIDDEN_TAGS = {"script", "style", "title", "ix:header"}
VOID_TAGS = {"br", "hr", "img", "input", "link", "meta", "col", "wbr"}
# A cell with this many words is a sentence in a layout table, such as a bullet point. Shorter ones are data.
WORDS_IN_A_SENTENCE = 8
ABBREVIATION = re.compile(r"(?:\b[A-Z]|\b(?:Inc|Corp|Co|Ltd|No|vs|Mr|Ms|Dr|St|approx))\.$")
# Some releases are slides with the text of a whole page in one piece, where only dashes part one point from the next.
LONGEST_PARAGRAPH = 1500


@dataclass(frozen=True)
class Paragraph:
    text: str
    is_table_row: bool = False
    # The bold or italic words that open the paragraph. Reports set their headings like this.
    lead: str = ""


def paragraphs(html: str) -> list[Paragraph]:
    parser = _Paragraphs()
    parser.feed(html)
    parser.close()
    parser.end_block()
    return parser.found


def sentences(text: str) -> list[str]:
    """Split at bullets, and after a full stop that a new sentence follows.

    "U.S. sales", "Broadcom Inc. reported" and "$4.5 billion" stay whole.
    """
    found: list[str] = []
    points = r"\s*[•▪■●◦]\s*|\s–\s(?=[A-Z$])" if len(text) > LONGEST_PARAGRAPH else r"\s*[•▪■●◦]\s*"
    for point in re.split(points, text):
        open_sentence = False
        for part in re.split(r"(?:(?<=[.!?])|(?<=[.!?][\"”’)]))\s+(?=[\"“(]?[A-Z0-9])", point.strip()):
            if open_sentence and part[0] not in "\"“":
                found[-1] = f"{found[-1]} {part}"
            elif part:
                found.append(part)
            open_sentence = bool(ABBREVIATION.search(part))
    return found


class _Paragraphs(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: list[Paragraph] = []
        self._text: list[tuple[str, bool]] = []
        self._cells: list[Paragraph] | None = None
        self._hidden = 0
        self._open: list[tuple[str, bool, bool]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in HIDDEN_TAGS:
            self._hidden += 1
        elif tag == "tr":
            # A table inside a cell starts a row before the outer one has ended.
            if self._cells is None:
                self.end_block()
            else:
                self._end_row()
            self._cells = []
        elif tag in {"td", "th"}:
            self._end_cell()
        elif tag in BLOCK_TAGS:
            self._break()
        if tag not in VOID_TAGS:
            style = dict(attrs).get("style") or ""
            raised = tag == "sup" or bool(re.search(r"vertical-align:\s*super|(?<![\w-])top:\s*-\d", style))
            self._open.append((tag, self._emphasis(tag, style), raised or bool(self._open and self._open[-1][2])))

    def handle_endtag(self, tag: str) -> None:
        if tag in HIDDEN_TAGS:
            self._hidden = max(self._hidden - 1, 0)
        elif tag == "tr":
            self._end_row()
        elif tag in {"td", "th"}:
            self._end_cell()
        elif tag in BLOCK_TAGS:
            self._break()
        for position in range(len(self._open) - 1, -1, -1):
            if self._open[position][0] == tag:
                del self._open[position:]
                break

    def handle_data(self, data: str) -> None:
        # A raised number is the mark of a footnote. Kept, it would turn "a ratio of 13.9%" into "a ratio3 of 13.9%".
        if bool(self._open) and self._open[-1][2] and re.fullmatch(r"[\s\d,()*a-zA-Z†‡]{0,6}", data):
            data = " " if re.search(r"\s", data) else ""
        if not self._hidden:
            self._text.append((data, bool(self._open) and self._open[-1][1]))

    def end_block(self) -> None:
        paragraph = self._take()
        if paragraph.text:
            self.found.append(paragraph)

    def _emphasis(self, tag: str, style: str) -> bool:
        if tag in {"b", "strong", "i", "em"} or re.search(r"font-style:\s*italic|font-weight:\s*(?:bold|[6-9]00)", style):
            return True
        if re.search(r"font-weight:\s*(?:normal|[1-5]00)", style):
            return False
        return bool(self._open) and self._open[-1][1]

    def _break(self) -> None:
        # Inside a table a line break does not end the cell.
        if self._cells is None:
            self.end_block()
        else:
            self._text.append((" ", False))

    def _end_cell(self) -> None:
        if self._cells is None:
            self.end_block()
            return
        cell = self._take()
        if cell.text:
            self._cells.append(cell)

    def _end_row(self) -> None:
        self._end_cell()
        cells, self._cells = self._cells or [], None
        written = [cell for cell in cells if len(cell.text.split()) >= WORDS_IN_A_SENTENCE]
        if written and len(cells) <= 2:
            # A bullet beside the sentence says nothing. Words do, such as "Item 2." beside a long heading.
            self.found.extend(cell for cell in cells if re.search(r"[A-Za-z]{2}", cell.text))
        elif cells:
            self.found.append(Paragraph(" | ".join(cell.text for cell in cells), is_table_row=True))

    def _take(self) -> Paragraph:
        text = "".join(chunk for chunk, _ in self._text)
        lead = ""
        for chunk, emphasised in self._text:
            if chunk.strip() and not emphasised:
                break
            lead += chunk
        self._text = []
        return Paragraph(_one_line(text), lead=_one_line(lead))


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u200b", "")).strip()
