from __future__ import annotations

import unittest

from portfolio_agent.earnings_documents import (
    capital_allocation,
    exhibits,
    guidance,
    is_earnings_release,
    risk_changes,
    specialist_checks,
)
from portfolio_agent.filing_text import paragraphs, sentences


def _texts(said: list[dict]) -> list[str]:
    return [item["text"] for item in said]


def _risks(*headings: str, item: str = "Item 1A. Risk Factors") -> str:
    """A risk section with a table of contents before it and the next item behind it."""
    body = "".join(f"<p><b>{heading}</b> What this could mean for the company.</p>" for heading in headings)
    return f"<p>{item}</p><p>Item 2. Properties</p><p>{item}</p>{body}<p>Item 2. Properties</p><p>An office.</p>"


SUPPLY = "We depend on a small number of suppliers for the parts of our products."
SUPPLY_REWORDED = "We depend on a limited number of suppliers for parts of our most important products."
CONTROL = "We have identified a material weakness in our internal control over financial reporting."


class FilingTextTests(unittest.TestCase):
    def test_words_keep_together_and_hidden_values_stay_out(self) -> None:
        found = paragraphs(
            "<ix:header><p>1234 hidden</p></ix:header><p>Revenue was <b>$10.5</b>\n billion.</p><div>Next <i>line</i></div>"
        )

        self.assertEqual([paragraph.text for paragraph in found], ["Revenue was $10.5 billion.", "Next line"])

    def test_the_mark_of_a_footnote_is_not_part_of_the_sentence(self) -> None:
        found = paragraphs('<p>A ratio<sup>3</sup> of 13.9%<span style="vertical-align:super">(a)</span> was reported.</p>')

        self.assertEqual(found[0].text, "A ratio of 13.9% was reported.")
        self.assertEqual(paragraphs("<p>Capital<sup>3 </sup>of $304 billion</p>")[0].text, "Capital of $304 billion")

    def test_a_row_of_data_differs_from_a_sentence_in_a_layout_table(self) -> None:
        found = paragraphs(
            "<table><tr><td>Total revenue</td><td>$10</td><td>$9</td></tr>"
            "<tr><td>•</td><td>The board approved a new share repurchase program in May.</td></tr></table>"
        )

        self.assertEqual(
            [(paragraph.text, paragraph.is_table_row) for paragraph in found],
            [("Total revenue | $10 | $9", True), ("The board approved a new share repurchase program in May.", False)],
        )

    def test_sentences_end_at_a_full_stop_and_not_inside_a_name_or_a_number(self) -> None:
        self.assertEqual(
            sentences("U.S. sales of Example Inc. rose 4.5% to $1.2 billion. Margins fell. • A new point"),
            ["U.S. sales of Example Inc. rose 4.5% to $1.2 billion.", "Margins fell.", "A new point"],
        )


class CompanyWordsTests(unittest.TestCase):
    def test_guidance_is_quoted_and_legal_text_is_not(self) -> None:
        release = paragraphs(
            "<p>Revenue for the third quarter was $10.0 billion, up 9%.</p>"
            "<p>For the fourth quarter, we expect revenue of $11.0 billion to $11.5 billion.</p>"
            "<p>Our results may differ materially from the revenue of $11.0 billion that we expect.</p>"
            "<p>Forward-Looking Statements</p><p>We expect revenue of $99 billion in 2099.</p>"
        )

        self.assertEqual(
            _texts(guidance(release)), ["For the fourth quarter, we expect revenue of $11.0 billion to $11.5 billion."]
        )

    def test_a_row_of_a_target_table_comes_with_the_sentence_that_announces_it(self) -> None:
        release = paragraphs(
            "<p>These are our targets for fiscal 2027:</p><table>"
            "<tr><td>Revenue</td><td>$7.30 billion to $7.35 billion</td></tr>"
            "<tr><td>Tax rate</td><td>18% to 19%</td></tr></table>"
        )

        self.assertEqual(
            guidance(release),
            [{"text": "Revenue | $7.30 billion to $7.35 billion", "context": "These are our targets for fiscal 2027:"}],
        )

    def test_a_list_of_targets_is_read_and_a_list_of_results_is_not(self) -> None:
        release = paragraphs(
            "<p>Example Corp reports third quarter results and raises its guidance</p>"
            "<p>• Revenue of $10.0 billion, up 9%</p>"
            "<p>For the fourth quarter, we anticipate:</p>"
            "<p>• Bookings of $63.25 billion to $65.25 billion;</p><p>• Opening 15 new stores</p>"
            "<p>About Example Corp</p><p>• Sales offices in 30% of all countries</p>"
        )

        self.assertEqual(
            guidance(release),
            [{"text": "Bookings of $63.25 billion to $65.25 billion", "context": "For the fourth quarter, we anticipate:"}],
        )

    def test_the_use_of_money_is_quoted(self) -> None:
        release = paragraphs(
            "<p>The board declared a quarterly dividend of $0.25 per share.</p>"
            "<p>Shareholders asked 25% more questions than last year.</p>"
        )

        self.assertEqual(
            _texts(capital_allocation(release)), ["The board declared a quarterly dividend of $0.25 per share."]
        )

    def test_a_check_for_a_kind_of_business_says_when_the_release_is_silent(self) -> None:
        release = paragraphs(
            "<p>Our CET1 capital ratio was 13.9% at the end of the quarter.</p>"
            "<p>Net interest income rose 8% to $16.1 billion in the quarter.</p>"
        )
        table = paragraphs("<table><tr><td>Common Equity Tier 1 (CET1) ratio</td><td>10.3</td><td>11.0</td></tr></table>")

        self.assertEqual(
            {check["id"]: check["text"] for check in specialist_checks(release, "bank")},
            {
                "capital_ratio": "Our CET1 capital ratio was 13.9% at the end of the quarter.",
                "interest_margin": "Net interest income rose 8% to $16.1 billion in the quarter.",
                "credit_quality": None,
            },
        )
        self.assertEqual(specialist_checks(table, "bank")[0]["text"], "Common Equity Tier 1 (CET1) ratio | 10.3 | 11.0")
        self.assertEqual(specialist_checks(release, "general"), [])

    def test_the_release_is_found_among_the_documents_of_a_filing(self) -> None:
        index_page = (
            '<tr><td><a href="/Archives/a/8k.htm">8k.htm</a></td><td>8-K</td></tr>'
            '<tr><td><a href="/Archives/a/ex991.htm">ex991.htm</a></td><td>EX-99.1</td></tr>'
            '<tr><td><a href="/Archives/a/logo.jpg">logo.jpg</a></td><td>GRAPHIC</td></tr>'
            '<tr><td><a href="/Archives/a/ex992.htm">ex992.htm</a></td><td>EX-99.2</td></tr>'
        )

        self.assertEqual(
            exhibits(index_page), ["https://www.sec.gov/Archives/a/ex991.htm", "https://www.sec.gov/Archives/a/ex992.htm"]
        )
        self.assertTrue(is_earnings_release(paragraphs("<p>Example Corp Reports Third Quarter Results</p>")))
        self.assertFalse(is_earnings_release(paragraphs("<p>Supplemental tables</p><p>Page 1</p>")))


class RiskSectionTests(unittest.TestCase):
    def test_only_a_risk_that_the_annual_report_did_not_name_is_new(self) -> None:
        found = risk_changes(paragraphs(_risks(SUPPLY_REWORDED, CONTROL)), paragraphs(_risks(SUPPLY)))

        self.assertEqual(found, {"status": "new_risks", "new": [CONTROL]})

    def test_a_reworded_risk_is_not_new(self) -> None:
        for reworded, before in (
            (SUPPLY_REWORDED, SUPPLY),
            (
                "The company is subject to the risks of adverse impacts from legal proceedings and investigations.",
                "Our financial condition could be adversely impacted by unfavorable results of a legal proceeding or investigation.",
            ),
        ):
            with self.subTest(reworded):
                found = risk_changes(paragraphs(_risks(reworded)), paragraphs(_risks(before)))
                self.assertEqual(found, {"status": "no_new_risks", "new": []})

    def test_risks_that_share_only_the_usual_words_are_different(self) -> None:
        new = "New tariffs could materially and adversely affect our business, financial condition and results of operations."
        known = "A data breach could materially and adversely affect our business, financial condition and results of operations."

        self.assertEqual(risk_changes(paragraphs(_risks(new)), paragraphs(_risks(known)))["new"], [new])

    def test_the_heading_of_the_next_item_is_not_a_risk(self) -> None:
        # The number has a cell of its own here, as in the reports of Amazon and AMD.
        next_item = "Unregistered Sales of Equity Securities, Use of Proceeds and Purchases"
        report = f"<p>Item 1A. Risk Factors</p><p><b>{SUPPLY}</b></p><table><tr><td>Item 2.</td><td><b>{next_item}</b></td></tr></table>"

        self.assertEqual(risk_changes(paragraphs(report), paragraphs(_risks(SUPPLY))), {"status": "no_new_risks", "new": []})

    def test_a_short_section_is_read_for_what_it_says(self) -> None:
        for text, status in (
            ("There have been no material changes to the risk factors in our annual report.", "unchanged"),
            ("Except for the risk below, there were no material changes to our risk factors.", "names_none"),
            ("See the risk factors in our annual report.", "names_none"),
        ):
            with self.subTest(text):
                report = paragraphs(f"<p>Item 1A. Risk Factors</p><p>{text}</p><p>Item 2. Properties</p>")
                self.assertEqual(risk_changes(report, None)["status"], status)

    def test_a_missing_side_is_named_and_not_taken_for_no_change(self) -> None:
        self.assertEqual(risk_changes(paragraphs("<p>Item 2. Properties</p>"), None)["status"], "no_section")
        self.assertEqual(risk_changes(paragraphs(_risks(SUPPLY)), None)["status"], "not_compared")


if __name__ == "__main__":
    unittest.main()
