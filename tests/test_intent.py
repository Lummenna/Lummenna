"""Tests for the C1 intent router contract.

The router promises one of the four documented intent classes for every query
(whitepaper 3.3). These tests cover the keyword rules, the TFC fallback, the
trained-LR path, and weight persistence.
"""

import json

import numpy as np
import pytest

from lummenna.contracts import INTENT_LABELS
from lummenna.controller import TwinForceController
from lummenna.intent import IntentRouter


@pytest.fixture
def router():
    return IntentRouter()


class TestKeywordRules:
    @pytest.mark.parametrize(
        "query",
        [
            "what is the capital of France",
            "WHAT ARE the steps",
            "remember my hotel in Kyoto",
            "who is the president",
            "where is the airport",
        ],
    )
    def test_factual_prefixes(self, router, query):
        assert router.classify(query) == "factual"

    @pytest.mark.parametrize(
        "query",
        ["why do we do this", "how does it work", "explain the tradeoffs"],
    )
    def test_exploratory_prefixes(self, router, query):
        assert router.classify(query) == "exploratory"

    @pytest.mark.parametrize(
        "query",
        [
            "is this connected to the plan",
            "is it related to the schema",
            "linked accounts here",
            "the relation is unclear",
        ],
    )
    def test_relational_prefixes(self, router, query):
        assert router.classify(query) == "relational"

    @pytest.mark.parametrize(
        "query",
        ["last tuesday", "yesterday we shipped", "three days ago", "when did that happen"],
    )
    def test_temporal_prefixes(self, router, query):
        assert router.classify(query) == "temporal"

    def test_factual_rule_wins_over_later_rules(self, router):
        # The factual check runs first: a question that also contains a
        # relational keyword still classifies factual.
        assert router.classify("what is connected to the server") == "factual"

    def test_unmatched_query_defaults_to_factual(self, router):
        assert router.classify("random words here") == "factual"

    def test_every_result_is_a_documented_label(self, router):
        for query in ("what is x", "why x", "connected to y", "last week", "zzz"):
            assert router.classify(query) in INTENT_LABELS


class TestTFCFallback:
    def test_high_attention_maps_to_exploratory(self, router):
        tfc = TwinForceController()
        tfc.state.a = 0.8
        assert router.classify("random words", tfc=tfc) == "exploratory"

    def test_low_attention_keeps_factual_default(self, router):
        tfc = TwinForceController()
        tfc.state.a = 0.2
        assert router.classify("random words", tfc=tfc) == "factual"

    def test_none_state_is_handled(self, router):
        assert router.classify("random words", tfc=None) == "factual"


class TestTrainAndPersist:
    def _two_class_data(self):
        rng = np.random.RandomState(0)
        factual = rng.randn(6, 4) + np.array([3.0, 0.0, 0.0, 0.0])
        temporal = rng.randn(6, 4) + np.array([0.0, 3.0, 0.0, 0.0])
        X = np.vstack([factual, temporal])
        y = ["factual"] * 6 + ["temporal"] * 6
        return X.astype(np.float64), y

    def test_training_persists_and_reloads(self, router, tmp_path):
        X, y = self._two_class_data()
        path = tmp_path / "intent.json"
        router.train_lr(X, y, epochs=200, save_path=str(path))
        assert path.is_file()
        assert router.lr_path == str(path)

        reloaded = IntentRouter(model_path=str(path))
        assert reloaded.get_trained_labels() == ["factual", "temporal"]
        assert np.array_equal(reloaded.lr_coef, np.array(json.loads(path.read_text())["coef"]))

    def test_classify_with_embedding_uses_trained_weights(self, router):
        X, y = self._two_class_data()
        router.train_lr(X, y, epochs=300)
        assert router.classify_with_embedding(X[0]) == "factual"
        assert router.classify_with_embedding(X[7]) == "temporal"

    def test_untrained_router_falls_back_to_lexical(self, router):
        assert router.classify_with_embedding(np.zeros(4), tfc=None) == "factual"

    def test_trained_label_is_always_documented(self, router):
        X, y = self._two_class_data()
        router.train_lr(X, y, epochs=50)
        assert router.classify_with_embedding(X[2]) in INTENT_LABELS

    def test_saving_without_training_is_refused(self, router, tmp_path):
        with pytest.raises(RuntimeError):
            router._save_lr(str(tmp_path / "weights.json"))

    def test_load_from_json_sets_state(self, tmp_path):
        path = tmp_path / "w.json"
        path.write_text(json.dumps({"coef": [[1.0, 2.0]], "classes": ["factual"]}))
        router = IntentRouter(model_path=str(path))
        assert router.get_trained_labels() == ["factual"]
        assert router.classify_with_embedding(np.array([1.0, 0.0])) == "factual"

    def test_non_json_model_path_is_ignored(self, tmp_path):
        path = tmp_path / "w.bin"
        path.write_text("not json")
        router = IntentRouter(model_path=str(path))
        assert router.get_trained_labels() is None
