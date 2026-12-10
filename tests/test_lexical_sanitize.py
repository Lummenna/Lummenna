"""Tests for the BM25 lexical channel's FTS5 query sanitizer."""

import sqlite3

import pytest

from lummenna.data.schema import init_db
from lummenna.force.mnemonic.retrieval_lexical import LexicalChannel


@pytest.fixture
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    init_db(db)
    yield db
    db.close()


class TestSanitize:
    @pytest.mark.parametrize(
        "query",
        [
            "what is a 'quoted' phrase?",
            'how "exactly" do I do it*',
            "a ~tilde ^caret +plus -minus",
            "parens (and) braces {test}",
            "brackets [around] things",
            "colon: semicolon; comma, period.",
            "at@hash#dollar$percent%amp&=",
            "slash/back\\pipe|backtick`",
            "bang! question?",
            "newline\nand\ttab",
        ],
    )
    def test_special_characters_are_stripped(self, query):
        cleaned = LexicalChannel._sanitize(query)
        for ch in "\"'*~^()+.,:;!@#$%&=<>/\\|`{}[]\n\r\t-?":
            assert ch not in cleaned, f"{ch!r} survived sanitizing {query!r}"

    def test_single_token_is_returned_bare(self):
        assert LexicalChannel._sanitize("memory") == "memory"

    def test_multiple_tokens_join_with_or(self):
        assert LexicalChannel._sanitize("alpha beta") == "alpha OR beta"

    def test_whitespace_is_collapsed(self):
        assert LexicalChannel._sanitize("  alpha   beta  ") == "alpha OR beta"

    def test_punctuation_only_input_yields_empty_query(self):
        assert LexicalChannel._sanitize("?!.,;") == ""

    def test_empty_input_yields_empty_query(self):
        assert LexicalChannel._sanitize("") == ""

    def test_mixed_tokens_and_punctuation(self):
        assert LexicalChannel._sanitize("what is 'this'?") == "what OR is OR this"

    def test_fts5_keywords_become_plain_terms(self):
        # AND/OR/NOT/NEAR must degrade to literal terms: stripping the
        # punctuation from "a NEAR/3 b" leaves a query whose operators cannot
        # alter the boolean shape the caller intended.
        out = LexicalChannel._sanitize("a NEAR/3 b")
        assert out == "a OR NEAR OR 3 OR b"


class TestSearchWithHostileInput:
    def test_empty_query_returns_empty_list(self, conn):
        assert LexicalChannel(conn).search("") == []

    def test_punctuation_only_query_returns_empty_list(self, conn):
        channel = LexicalChannel(conn)
        for query in ("*", "?", "^x^", "a*b", "!.,;:"):
            assert channel.search(query) == []

    def test_ordinary_terms_are_searchable(self, conn):
        channel = LexicalChannel(conn)
        channel.index_chunk(1, "hello world of memories")
        hits = channel.search("world", k=5)
        assert [h.chunk_id for h in hits] == [1]
