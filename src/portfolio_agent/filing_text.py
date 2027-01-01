"""The text of an SEC document, as paragraphs that can be quoted word for word."""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser


BLOCK_TAGS = {"p", "div", "li", "br", "hr", "ul", "ol", "table", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article"}
# Inline XBRL reports carry a hidden block with every tagged value. It is not part of what a person reads.
HIDDEN_TAGS = {"script", "style", "title", "ix:header"}
# A cell with this many words is a sentence that sits in a layout table, such as a bullet point. Shorter ones are data.
WORDS_IN_A_SENTENCE = 8


@dataclass(frozen=True)
class Paragraph:
    text: str
    is_table_row: bool = False


def paragraphs(html: str) -> list[Paragraph]:
    parser = _Paragraphs()
    parser.feed(html)
    parser.close()
    parser.end_block()
    return parser.found


def sentences(text: str) -> list[str]:
    """Split after a full stop that a new sentence follows, so that "U.S. sales" and "$4.5 billion" stay whole."""
    parts = re.split(r"(?<=[.!?])(?<!\b[A-Z]\.)(?<!\bInc\.)(?<!\bCorp\.)(?<!\bNo\.)(?<!\bvs\.)[\"”’)]?\s+(?=[\"“(]?[A-Z0-9•])", text)
    return [part.strip() for part in parts if part.strip()]


class _Paragraphs(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: list[Paragraph] = []
        self._text: list[str] = []
        self._cells: list[str] | None = None
        self._hidden = 0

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

    def handle_endtag(self, tag: str) -> None:
        if tag in HIDDEN_TAGS:
            self._hidden = max(self._hidden - 1, 0)
        elif tag == "tr":
            self._end_row()
        elif tag in {"td", "th"}:
            self._end_cell()
        elif tag in BLOCK_TAGS:
            self._break()

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self._text.append(data)

    def end_block(self) -> None:
        text = self._take()
        if text:
            self.found.append(Paragraph(text))

    def _break(self) -> None:
        # Inside a table a line break does not end the cell.
        if self._cells is None:
            self.end_block()
        else:
            self._text.append(" ")

    def _end_cell(self) -> None:
        text = self._take()
        if self._cells is None:
            if text:
                self.found.append(Paragraph(text))
        elif text:
            self._cells.append(text)

    def _end_row(self) -> None:
        self._end_cell()
        cells, self._cells = self._cells or [], None
        long_cells = [cell for cell in cells if len(cell.split()) >= WORDS_IN_A_SENTENCE]
        if long_cells and len(cells) <= 2:
            self.found.extend(Paragraph(cell) for cell in long_cells)
        elif cells:
            self.found.append(Paragraph(" | ".join(cells), is_table_row=True))

    def _take(self) -> str:
        text = re.sub(r"\s+", " ", "".join(self._text)).strip()
        self._text = []
        return text
