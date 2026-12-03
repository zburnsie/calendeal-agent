"""The Chroma deal index, with a tiny fake embedding model so tests don't download anything."""
import hashlib

import numpy as np
import pytest
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings

from calendeal import vectorstore
from calendeal.sources import sample

DIM = 64


class BagOfWords(EmbeddingFunction):
    """Hash each word into one of 64 buckets: similar wording -> similar vectors. Counts calls."""

    calls = 0

    def __init__(self):
        pass

    def __call__(self, input: Documents) -> Embeddings:
        BagOfWords.calls += len(input)
        out = []
        for text in input:
            v = np.zeros(DIM, dtype=np.float32)
            for w in text.lower().split():
                v[int(hashlib.md5(w.strip(".,").encode()).hexdigest(), 16) % DIM] += 1
            out.append(v / (np.linalg.norm(v) or 1))
        return out

    @staticmethod
    def name() -> str:
        return "test-bag-of-words"


@pytest.fixture(autouse=True)
def fake_index(monkeypatch):
    monkeypatch.setenv("CALENDEAL_CHROMA_DIR", "")  # in memory
    vectorstore.reset()
    BagOfWords.calls = 0
    vectorstore.collection(embedding_function=BagOfWords())
    yield
    try:
        import chromadb
        chromadb.EphemeralClient().delete_collection(vectorstore.COLLECTION)
    except Exception:
        pass
    vectorstore.reset()


def test_each_deal_is_embedded_once():
    deals = sample.fetch()
    assert vectorstore.sync(deals) == len({d.deal_id for d in deals})
    first = BagOfWords.calls
    assert vectorstore.sync(deals) == 0 and BagOfWords.calls == first  # nothing re-embedded


def test_changed_text_is_reembedded():
    d = sample.fetch()[0]
    vectorstore.sync([d])
    d.description = d.description + " now with extra guacamole"
    assert vectorstore.sync([d]) == 1


def test_scores_rank_the_matching_deal_first_and_only_cover_given_deals():
    deals = sample.fetch()
    pizza = next(d for d in deals if d.title == "Pizza 2-for-1")
    subset = [pizza] + [d for d in deals if d.category == "car"][:3]
    s = vectorstore.scores(subset, "pizza two large pizzas")
    assert len(s) == len(subset) and s[0] == max(s) and s[0] > 0
    assert vectorstore.scores([], "pizza") == [] and vectorstore.scores(subset, "  ") == [0.0] * len(subset)


def test_matcher_embed_path_uses_the_index():
    from datetime import date

    from calendeal import matcher
    from calendeal.models import UserProfile
    p = UserProfile(name="t", categories=["car"], interests=["oil change"])
    picks = matcher.retrieve(sample.fetch(), p, retriever="embed", today=date(2026, 11, 22))
    assert picks and all(d.category == "car" for d in picks)


def test_opening_the_index_from_two_threads_at_once(tmp_path, monkeypatch):
    # the agent can run two search tools in parallel on its first question; both open the index
    import threading

    monkeypatch.setenv("CALENDEAL_CHROMA_DIR", str(tmp_path / "chroma"))
    monkeypatch.setattr(vectorstore, "_default_embedding_function", BagOfWords)
    vectorstore.reset()
    start, got, errors = threading.Barrier(6), [], []

    def open_it():
        start.wait()
        try:
            got.append(vectorstore.collection())
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=open_it) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and len({id(c) for c in got}) == 1
