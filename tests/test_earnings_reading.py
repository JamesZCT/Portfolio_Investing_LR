from __future__ import annotations

import copy
import json
import unittest

from portfolio_agent.earnings_reading import answer_format, checked_sentences, evidence, prompt, read_reviews


FACTS = {
    "guidance": {"G1": "We expect sales of $1.9 to $2.1 billion."},
    "what_changed": {
        "W1": "Revenue: $1,234.5M in the quarter, up 12% from $1.1B a year before",
        "W2": "Operating margin: 20.5% in 13 weeks, down 1.5 points from 22.0% a year before",
    },
}
SUBJECT = "Example Corp (XMPL), 10-Q for the period to 2026-09-30, filed 2026-11-02"


def _sentence(en: str, zh: str = "营收增长。", sources: tuple[str, ...] = ("W1",)) -> dict:
    return {"sources": list(sources), "en": en, "zh": zh}


def _check(sentence: dict, topic: str = "what_changed") -> tuple[list[dict] | None, int]:
    return checked_sentences(json.dumps({topic: sentence}), FACTS, SUBJECT)


def _review(ticker: str = "XMPL", **changes: object) -> dict:
    return {
        "ticker": ticker,
        "name": "Example Corp",
        "report": {"form": "10-Q", "period_end": "2026-09-30", "filed": "2026-11-02"},
        "figures": [
            {"id": "revenue", "value": 1.1e9, "before": 1e9, "change": 10.0, "unit": "usd", "weeks": 13, "before_end": "2025-09-30"},
            {"id": "debt", "value": 4e8, "before": 5e8, "change": -20.0, "unit": "usd", "weeks": 0, "before_end": "2025-12-31"},
            {"id": "cash", "value": 4e8, "before": 5e8, "change": -20.0, "unit": "usd", "weeks": 0, "before_end": "2025-12-31"},
        ],
        "warnings": [
            {"id": "stock_pay", "text": {"en": "Pay in shares was 12% of revenue.", "zh": "以股票支付的薪酬占营收 12%。"}},
            {"id": "new_risks", "text": {"en": "New in the risk section (1 of 1): “A new …”", "zh": "风险部分新增 1 项"}},
        ],
        "statements": [{"topic": "guidance", "text": "Sales | $1.3 billion to $1.4 billion", "context": "Our targets:"}],
        "specialist_checks": [{"id": "reserves", "text": None}],
        "risk_factors": {"status": "new_risks", "new": ["A new law could raise our costs."]},
        "reading": None,
        **changes,
    }


class CheckedSentencesTests(unittest.TestCase):
    def test_a_sentence_stays_with_the_evidence_that_it_rests_on(self) -> None:
        kept, dropped = _check(_sentence("Revenue rose 12% to $1,234.5M.", "营收增长 12%，达到 $1,234.5M。"))

        self.assertEqual(dropped, 0)
        self.assertEqual(
            kept,
            [
                {
                    "topic": "what_changed",
                    "en": "Revenue rose 12% to $1,234.5M.",
                    "zh": "营收增长 12%，达到 $1,234.5M。",
                    "based_on": [FACTS["what_changed"]["W1"]],
                }
            ],
        )

    def test_the_line_of_a_number_is_added_when_the_model_forgot_to_name_it(self) -> None:
        kept, _ = _check(_sentence("Revenue rose 12%, and the margin fell 1.5 points."))

        self.assertEqual(kept[0]["based_on"], list(FACTS["what_changed"].values()))

    def test_the_same_number_can_be_written_in_another_way(self) -> None:
        for en, zh in (
            ("Revenue was $1.2345 billion.", "营收为 12.345 亿美元。"),
            ("Revenue was 1234.5 million dollars.", "营收为 $1234.5M。"),
            ("The margin fell 1.5 percentage points in Q3.", "营业利润率下降 1.5 个百分点，至 20.5%。"),
        ):
            with self.subTest(en):
                self.assertEqual(len(_check(_sentence(en, zh))[0]), 1)
        self.assertEqual(len(_check(_sentence("Sales of $1.9 billion to $2.1 billion.", sources=("G1",)), "guidance")[0]), 1)

    def test_a_sentence_that_cannot_be_checked_is_dropped(self) -> None:
        for reason, sentence in {
            "a number that stands nowhere": _sentence("Revenue rose 14%."),
            "a number of another kind": _sentence("The margin fell 13%."),
            "a wrong size": _sentence("Revenue was $1.1M a year before."),
            "a wrong number in Chinese only": _sentence("Revenue was $1.1B a year before.", "一年前营收为 1.1 亿美元。"),
            "a number from another topic": _sentence("Sales of $2.1 billion are expected."),
            "no number and no source that exists": _sentence("Revenue rose.", sources=("W9",)),
            "advice": _sentence("Revenue rose 12%, so buy the shares."),
            "advice in Chinese": _sentence("Revenue rose 12%.", "营收增长 12%，建议买入。"),
            "one language is missing": _sentence("Revenue rose 12%.", ""),
        }.items():
            with self.subTest(reason):
                self.assertEqual(_check(sentence), ([], 1))

    def test_an_answer_that_is_not_json_counts_as_no_answer(self) -> None:
        for answer in (None, "", "I cannot help with that.", '{"guidance": '):
            with self.subTest(answer):
                self.assertEqual(checked_sentences(answer, FACTS, SUBJECT), (None, 0))


class EvidenceTests(unittest.TestCase):
    def test_each_topic_gets_its_own_lines(self) -> None:
        self.assertEqual(
            evidence(_review()),
            {
                "guidance": {"G1": "Our targets: Sales | $1.3 billion to $1.4 billion"},
                "capital": {"C1": "Debt: $400.0M on the last day, down 20% from $500.0M on 2025-12-31"},
                "main_risk": {
                    "M1": "Pay in shares was 12% of revenue.",
                    "M2": "New in the risk section: A new law could raise our costs.",
                },
                "what_changed": {"W1": "Revenue: $1.1B in the quarter, up 10% from $1.0B a year before"},
            },
        )

    def test_payouts_come_from_the_company_or_from_the_figures_and_never_from_both(self) -> None:
        buybacks = {"id": "buybacks", "value": 3e9, "before": None, "change": None, "unit": "usd", "weeks": 39, "before_end": None}
        said = {"topic": "capital", "text": "We returned $1.2 billion to shareholders in the quarter.", "context": None}

        figures_only = evidence(_review(figures=[buybacks], statements=[]))
        both = evidence(_review(figures=[buybacks], statements=[said]))

        self.assertEqual(figures_only["capital"], {"C1": "Share buybacks: $3.0B in 9 months"})
        self.assertEqual(both["capital"], {"C1": said["text"]})

    def test_the_model_is_not_asked_about_a_topic_without_evidence(self) -> None:
        review = _review(statements=[], warnings=[], risk_factors={"status": "unchanged", "new": []})
        facts = evidence(review)

        self.assertEqual(list(facts), ["capital", "what_changed"])
        self.assertEqual(answer_format(facts)["required"], ["capital", "what_changed"])
        self.assertNotIn("guidance", prompt(review, facts))


class ReadReviewsTests(unittest.TestCase):
    def test_the_model_sees_the_evidence_and_changes_nothing_but_the_reading(self) -> None:
        payload = {"updated_at": "before", "companies": [_review()]}
        before = copy.deepcopy(payload["companies"][0])
        seen: list[str] = []

        def ask(text: str, schema: dict) -> str:
            seen.append(text)
            return json.dumps({"what_changed": _sentence("Revenue rose 10%.", "营收增长 10%。")})

        counts = read_reviews(payload, ask, "test-model")

        self.assertEqual(counts, {"read": 1, "sentences": 1, "dropped": 0, "without_answer": 0})
        review = payload["companies"][0]
        self.assertEqual(review["reading"]["model"], "test-model")
        self.assertEqual({**review, "reading": None}, before)
        for lines in evidence(before).values():
            for name, line in lines.items():
                self.assertIn(f"{name} {line}", seen[0])

    def test_the_prompt_gives_each_amount_in_chinese(self) -> None:
        review = _review()

        self.assertIn(
            "$1.3 billion = 13 亿美元, $1.4 billion = 14 亿美元, $400.0M = 4 亿美元, $500.0M = 5 亿美元, $1.1B = 11 亿美元, $1.0B = 10 亿美元\n",
            prompt(review, evidence(review)),
        )

    def test_a_review_is_read_once_unless_it_is_asked_for_again(self) -> None:
        payload = {"updated_at": "before", "companies": [_review()]}
        answer = json.dumps({"what_changed": _sentence("Revenue rose 10%.", "营收增长 10%。")})
        saved: list[str] = []

        for model, reread in (("small", False), ("large", False), ("large", True)):
            read_reviews(payload, lambda *_: answer, model, reread=reread, save=lambda: saved.append("saved"))
            self.assertEqual(payload["companies"][0]["reading"]["model"], "large" if reread else "small")

        self.assertEqual(len(saved), 2)

    def test_a_model_that_is_switched_off_changes_nothing_and_is_not_asked_five_times(self) -> None:
        payload = {"updated_at": "before", "companies": [_review(ticker) for ticker in "ABCDE"]}
        before = copy.deepcopy(payload)
        asked: list[str] = []

        counts = read_reviews(payload, lambda text, schema: asked.append(text), "test-model")

        self.assertEqual(payload, before)
        self.assertEqual((len(asked), counts["without_answer"]), (2, 2))

    def test_a_review_without_any_evidence_is_left_alone(self) -> None:
        empty = _review(figures=[], statements=[], warnings=[], risk_factors={"status": "no_section", "new": []})

        counts = read_reviews({"companies": [empty]}, lambda *_: self.fail("asked without evidence"), "test-model")

        self.assertEqual(counts["read"], 0)


if __name__ == "__main__":
    unittest.main()
