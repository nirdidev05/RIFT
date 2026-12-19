"""Tests of the condition C lexical branch (reconstructed BM25 retriever and tokenizer)."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from scripts import bm25_retriever as bm25
from scripts.dense_retriever import CorpusExample


def examples(*texts: str, start: int = 1) -> list[CorpusExample]:
    return [
        CorpusExample(f"train-{index:04d}", text) for index, text in enumerate(texts, start=start)
    ]


class FakeIndex:
    """Test double of the BM25 object: fixed scores, records what it receives."""

    def __init__(self, scores):
        self.scores = scores
        self.queries: list[list[str]] = []

    def get_scores(self, tokens):
        self.queries.append(list(tokens))
        return self.scores


class TokenizerTests(unittest.TestCase):
    def test_accents_and_case_are_neutralised(self):
        self.assertEqual(bm25.tokenize_bm25("Réservation"), bm25.tokenize_bm25("reservation"))
        self.assertEqual(bm25.tokenize_bm25("RÉSERVATION"), ["reservation"])
        self.assertEqual(bm25.tokenize_bm25("ÉTÉ À Noël"), ["ete", "a", "noel"])
        for variant in ("PARIS", "Paris", "paris"):
            self.assertEqual(bm25.tokenize_bm25(variant), ["paris"])

    def test_unicode_compatibility_and_casefold_specials(self):
        self.assertEqual(bm25.tokenize_bm25("ﬁn"), ["fin"])  # NFKD expands the ligature
        self.assertEqual(bm25.tokenize_bm25("Straße"), ["strasse"])  # casefold, not lower
        self.assertEqual(bm25.tokenize_bm25("x²"), ["x2"])  # NFKD maps the superscript to a digit
        self.assertEqual(bm25.tokenize_bm25("İstanbul"), ["istanbul"])  # dotted I: Mn removed last

    def test_numeric_dates_are_single_tokens_for_every_separator(self):
        for date in ("31/12/2026", "31-12-2026", "31.12.2026", "2027-06-12", "1-1-1"):
            with self.subTest(date=date):
                self.assertEqual(bm25.tokenize_bm25(date), [date])

    def test_mixed_separators_are_one_token(self):
        self.assertEqual(bm25.tokenize_bm25("31-12/2026"), ["31-12/2026"])
        self.assertEqual(bm25.tokenize_bm25("31.12-2026"), ["31.12-2026"])

    def test_date_inside_text_keeps_order(self):
        self.assertEqual(
            bm25.tokenize_bm25("Départ le 2027-06-12, retour 19/06/2027."),
            ["depart", "le", "2027-06-12", "retour", "19/06/2027"],
        )

    def test_component_length_bounds(self):
        self.assertEqual(bm25.tokenize_bm25("1234-12-1234"), ["1234-12-1234"])  # maximal lengths
        # one component too long: never captured partially as a date
        self.assertEqual(bm25.tokenize_bm25("12345-12-12"), ["12345", "12", "12"])
        self.assertEqual(bm25.tokenize_bm25("123-123-1"), ["123", "123", "1"])
        self.assertEqual(bm25.tokenize_bm25("2027-06-12345"), ["2027", "06", "12345"])

    def test_dates_are_lexical_not_calendar_checked(self):
        for impossible in ("99/99/9999", "00-00-0000", "31/02/2027"):
            with self.subTest(date=impossible):
                self.assertEqual(bm25.tokenize_bm25(impossible), [impossible])

    def test_digit_boundary_only_applies_to_digits(self):
        # The frozen lookarounds forbid a neighbouring DIGIT, not a neighbouring letter.
        self.assertEqual(bm25.tokenize_bm25("x31/12/2026"), ["x", "31/12/2026"])

    def test_alphanumeric_identifiers(self):
        self.assertEqual(bm25.tokenize_bm25("ABC123"), ["abc123"])
        self.assertEqual(bm25.tokenize_bm25("PNR7A"), ["pnr7a"])
        self.assertEqual(bm25.tokenize_bm25("AB1234"), ["ab1234"])
        self.assertEqual(bm25.tokenize_bm25("AB-1234"), ["ab", "1234"])

    def test_punctuation_separates_tokens(self):
        self.assertEqual(
            bm25.tokenize_bm25("Paris, Rome (aller-retour)!"), ["paris", "rome", "aller", "retour"]
        )
        self.assertEqual(bm25.tokenize_bm25("l'aller"), ["l", "aller"])
        self.assertEqual(bm25.tokenize_bm25("Réservation ABC123, hôtel!"), ["reservation", "abc123", "hotel"])
        self.assertEqual(bm25.tokenize_bm25("1 500,50 €"), ["1", "500", "50"])

    def test_stopwords_numbers_and_no_stemming(self):
        self.assertEqual(bm25.tokenize_bm25("le la de the of"), ["le", "la", "de", "the", "of"])
        self.assertEqual(bm25.tokenize_bm25("voyages voyageurs"), ["voyages", "voyageurs"])
        self.assertEqual(bm25.tokenize_bm25("2 adultes 15"), ["2", "adultes", "15"])

    def test_empty_and_symbol_only_inputs(self):
        self.assertEqual(bm25.tokenize_bm25(""), [])
        self.assertEqual(bm25.tokenize_bm25("  !!! ?? --- "), [])

    def test_non_string_is_rejected(self):
        with self.assertRaises(TypeError):
            bm25.tokenize_bm25(None)  # type: ignore[arg-type]


class RetrieverTests(unittest.TestCase):
    def _background(self, count: int = 10, start: int = 100) -> list[str]:
        return [f"autre demande numero {index} sans rapport" for index in range(count)]

    def test_ranks_are_one_based_and_scores_strictly_positive(self):
        corpus = examples("vol Paris Rome juin", "vol Lisbonne Madrid mai", *self._background())
        hits = bm25.BM25Retriever(corpus).retrieve("Paris Rome")
        self.assertEqual([hit.rank for hit in hits], list(range(1, len(hits) + 1)))
        self.assertTrue(hits)
        self.assertTrue(all(hit.score > 0 for hit in hits))
        self.assertEqual(hits[0].example_id, "train-0001")

    def test_exact_score_ties_are_ordered_by_example_id(self):
        texts = ["vol Paris Rome", "vol Paris Rome", *self._background()]
        corpus = [
            CorpusExample("train-0002", texts[0]),
            CorpusExample("train-0001", texts[1]),
            *[CorpusExample(f"train-{i:04d}", t) for i, t in enumerate(texts[2:], start=3)],
        ]
        hits = bm25.BM25Retriever(corpus).retrieve("Paris Rome")
        self.assertEqual([hit.example_id for hit in hits[:2]], ["train-0001", "train-0002"])
        self.assertEqual(hits[0].score, hits[1].score)

    def test_unknown_tokens_give_an_empty_list_without_padding(self):
        corpus = examples("vol Paris Rome", *self._background())
        retriever = bm25.BM25Retriever(corpus)
        self.assertEqual(retriever.retrieve("zzzqqq inconnu"), [])
        self.assertEqual(retriever.retrieve("!!!"), [])  # no token at all

    def test_documents_without_a_matching_token_are_excluded(self):
        corpus = examples("vol Paris Rome", *self._background())
        hits = bm25.BM25Retriever(corpus).retrieve("Paris")
        self.assertEqual([hit.example_id for hit in hits], ["train-0001"])

    def test_at_most_twenty_candidates(self):
        corpus = examples(*[f"vol Paris numero {i}" for i in range(25)], *self._background(75))
        hits = bm25.BM25Retriever(corpus).retrieve("Paris")
        self.assertEqual(len(hits), 20)
        self.assertEqual([hit.rank for hit in hits], list(range(1, 21)))

    def test_zero_negative_and_non_finite_scores(self):
        corpus = examples("a", "b", "c", "d")
        index = FakeIndex([0.0, -1.5, 2.0, 1.0])
        retriever = bm25.BM25Retriever(corpus, bm25_factory=lambda _: index)
        self.assertEqual([hit.example_id for hit in retriever.retrieve("a")], ["train-0003", "train-0004"])
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(bad=bad):
                broken = bm25.BM25Retriever(
                    corpus, bm25_factory=lambda _: FakeIndex([1.0, bad, 1.0, 1.0])
                )
                with self.assertRaisesRegex(bm25.BM25RetrievalError, "non-finite"):
                    broken.retrieve("a")

    def test_no_positive_score_returns_empty_list(self):
        corpus = examples("a", "b")
        retriever = bm25.BM25Retriever(corpus, bm25_factory=lambda _: FakeIndex([0.0, -2.0]))
        self.assertEqual(retriever.retrieve("a"), [])

    def test_wrong_number_of_scores_is_an_error(self):
        retriever = bm25.BM25Retriever(examples("a", "b"), bm25_factory=lambda _: FakeIndex([1.0]))
        with self.assertRaisesRegex(bm25.BM25RetrievalError, "scores"):
            retriever.retrieve("a")

    def test_documents_and_queries_share_the_same_tokenizer(self):
        seen = {}

        def factory(tokenized_corpus):
            seen["corpus"] = tokenized_corpus
            return FakeIndex([1.0, 1.0])

        texts = ["Réservation ABC123 le 31/12/2026", "AB-1234, PARIS"]
        retriever = bm25.BM25Retriever(examples(*texts), bm25_factory=factory)
        self.assertEqual(seen["corpus"], [bm25.tokenize_bm25(text) for text in texts])
        index = retriever._index
        retriever.retrieve("reservation abc123 31/12/2026")
        # a document and a request holding the same string yield the same token sequence
        self.assertEqual(index.queries[0], ["reservation", "abc123", "31/12/2026"])
        # the same string held by a document or by a request gives the same token sequence
        self.assertEqual(seen["corpus"][0][:2], index.queries[0][:2])
        self.assertEqual(seen["corpus"][0][-1], index.queries[0][-1])

    def test_candidates_expose_no_gold_and_corpus_is_validated(self):
        retriever = bm25.BM25Retriever(examples("vol Paris", *self._background()))
        self.assertFalse(hasattr(retriever.retrieve("Paris")[0], "gold_output"))
        with self.assertRaisesRegex(bm25.BM25RetrievalError, "duplicate"):
            bm25.BM25Retriever(
                [CorpusExample("train-0001", "a"), CorpusExample("train-0001", "b")],
                bm25_factory=lambda _: FakeIndex([1.0, 1.0]),
            )
        with self.assertRaisesRegex(bm25.BM25RetrievalError, r"train-\*"):
            bm25.BM25Retriever(
                [CorpusExample("test-0001", "a")], bm25_factory=lambda _: FakeIndex([1.0])
            )
        with self.assertRaisesRegex(bm25.BM25RetrievalError, "empty"):
            bm25.BM25Retriever([], bm25_factory=lambda _: FakeIndex([]))
        with self.assertRaisesRegex(ValueError, "non-empty"):
            retriever.retrieve("   ")

    def test_pinned_library_version_is_enforced(self):
        with patch("scripts.bm25_retriever.importlib.metadata.version", return_value="0.2.1"):
            with self.assertRaisesRegex(bm25.BM25RetrievalError, "0.2.2"):
                bm25.BM25Retriever(examples("a"))

    def test_manifest_records_frozen_parameters(self):
        manifest = bm25.BM25Retriever(examples("vol Paris", *self._background())).manifest()
        self.assertEqual(manifest["k1"], 1.5)
        self.assertEqual(manifest["b"], 0.75)
        self.assertEqual(manifest["epsilon"], 0.25)
        self.assertEqual(manifest["library"], "rank-bm25==0.2.2")
        self.assertEqual(manifest["top_k"], 20)
        self.assertTrue(manifest["positive_scores_only"])

    def test_real_library_matches_the_frozen_parameters(self):
        from rank_bm25 import BM25Okapi

        index = bm25.BM25Retriever(examples("vol Paris", *self._background()))._index
        self.assertIsInstance(index, BM25Okapi)
        self.assertEqual((index.k1, index.b, index.epsilon), (1.5, 0.75, 0.25))


class FrozenCorpusTests(unittest.TestCase):
    def test_frozen_corpus_is_indexed_and_searchable(self):
        retriever = bm25.BM25Retriever.from_frozen_corpus()
        self.assertEqual(len(retriever.corpus), 1250)
        first = retriever.corpus[0]
        hits = retriever.retrieve(first.query_text)
        self.assertLessEqual(len(hits), 20)
        self.assertIn(first.example_id, [hit.example_id for hit in hits[:5]])
        self.assertTrue(all(hit.example_id.startswith("train-") for hit in hits))
        self.assertEqual(retriever.manifest()["corpus_sha256"], bm25.FROZEN_CORPUS_SHA256)


if __name__ == "__main__":
    unittest.main()
