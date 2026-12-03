"""The deal vector index: Chroma + all-MiniLM-L6-v2, built once and reused (Lab 1's semantic search).

- Model: Chroma's built-in embedding function, which is the same all-MiniLM-L6-v2 model Lab 1 loads
  with SentenceTransformer, run with ONNX Runtime instead of PyTorch. Same vectors' meaning, about
  1 GB less to install, and small enough to run on a free 512 MB server (Render). Chroma downloads
  the model (~80 MB) the first time it's used.
- Each deal is embedded once, keyed by its stable `deal_id`; if a deal's text changes, it's re-embedded.
  A search only embeds the question (or the profile) and asks Chroma for the nearest deals among the
  ones the caller passes in (already filtered by category, avoid list, expiry, ...).
- Stored on disk at CALENDEAL_CHROMA_DIR (default data/chroma, git-ignored) so restarts don't
  re-embed. Set CALENDEAL_CHROMA_DIR= (empty) to keep it in memory.
- CALENDEAL_MODEL_DIR (optional) keeps the downloaded model inside the project instead of ~/.cache,
  so a server's build step can download it once.

Build the index ahead of time (Render's build step does this, so the running app only embeds questions):

    python -m calendeal.vectorstore build            # the latest snapshot
    python -m calendeal.vectorstore build 2026-12-01
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from calendeal.models import Deal

ROOT = Path(__file__).resolve().parents[1]
COLLECTION = "deals"
EMBED_BATCH = 4  # the model pads every text to full length: 32 at once peaked ~730 MB, 4 at once ~390 MB

_collection = None
_embedder = None


def _default_embedding_function():
    """Chroma's all-MiniLM-L6-v2 (ONNX Runtime), loaded lean so the app fits a 512 MB server.

    Same model and same vectors as chromadb's DefaultEmbeddingFunction. The only change is how ONNX
    Runtime runs it: no pre-allocated memory pools and one thread (a free server has ~0.1 CPU anyway).
    """
    from functools import cached_property

    from chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2 import ONNXMiniLM_L6_V2

    class LeanMiniLM(ONNXMiniLM_L6_V2):
        model_dir = os.getenv("CALENDEAL_MODEL_DIR", "").strip()
        if model_dir:
            DOWNLOAD_PATH = (Path(model_dir) if Path(model_dir).is_absolute() else ROOT / model_dir) / "all-MiniLM-L6-v2"

        @cached_property
        def model(self):
            import os as _os

            so = self.ort.SessionOptions()
            so.log_severity_level = 3
            so.graph_optimization_level = self.ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            so.enable_cpu_mem_arena = False
            so.enable_mem_pattern = False
            so.intra_op_num_threads = 1
            so.inter_op_num_threads = 1
            return self.ort.InferenceSession(
                _os.path.join(self.DOWNLOAD_PATH, self.EXTRACTED_FOLDER_NAME, "model.onnx"),
                providers=["CPUExecutionProvider"],
                sess_options=so,
            )

    return LeanMiniLM()


_lock = threading.Lock()


def collection(embedding_function=None):
    """The deals collection (created on first use). Pass an embedding_function only in tests.

    Locked: the agent can run two search tools at once, and two threads opening Chroma at the same
    moment crash it (KeyError on the data/chroma path).
    """
    global _collection, _embedder
    with _lock:
        return _open(embedding_function)


def _open(embedding_function=None):
    global _collection, _embedder
    if _collection is None or embedding_function is not None:
        import chromadb
        from chromadb.config import Settings

        settings = Settings(anonymized_telemetry=False)
        path = os.getenv("CALENDEAL_CHROMA_DIR", str(ROOT / "data" / "chroma")).strip()
        client = chromadb.PersistentClient(path=path, settings=settings) if path else chromadb.EphemeralClient(settings=settings)
        _embedder = embedding_function or _default_embedding_function()
        _collection = client.get_or_create_collection(
            COLLECTION, embedding_function=_embedder, metadata={"hnsw:space": "cosine"},
        )
    return _collection


def reset() -> None:
    """Forget the cached collection (tests, or after changing CALENDEAL_CHROMA_DIR)."""
    global _collection, _embedder
    _collection = None
    _embedder = None


def sync(deals: list[Deal]) -> int:
    """Make sure every deal is in the index with its current text. Returns how many were (re)embedded."""
    col = collection()
    by_id = {d.deal_id: d for d in deals}
    if not by_id:
        return 0
    stored = col.get(ids=list(by_id), include=["documents"])
    have = dict(zip(stored["ids"], stored["documents"] or []))
    todo = [i for i, d in by_id.items() if have.get(i) != d.text()]
    for start in range(0, len(todo), EMBED_BATCH):
        chunk = todo[start:start + EMBED_BATCH]
        texts = [by_id[i].text() for i in chunk]
        col.upsert(
            ids=chunk,
            embeddings=_embedder(texts),  # a few at a time: big batches need a lot of working memory
            documents=texts,
            metadatas=[{"category": by_id[i].category or "", "source": by_id[i].source or "",
                        "store": by_id[i].store or ""} for i in chunk],
        )
    return len(todo)


def scores(deals: list[Deal], query: str) -> list[float]:
    """Cosine similarity of each deal to the query (same order as `deals`); 0.0 if nothing matched."""
    if not deals or not query.strip():
        return [0.0] * len(deals)
    sync(deals)
    ids = list(dict.fromkeys(d.deal_id for d in deals))
    res = collection().query(query_texts=[query], ids=ids, n_results=len(ids), include=["distances"])
    sim = {i: 1.0 - dist for i, dist in zip(res["ids"][0], res["distances"][0])}
    return [round(sim.get(d.deal_id, 0.0), 6) for d in deals]


def build(snapshot_name: str = "latest") -> int:
    """Embed every deal in a snapshot into the index ahead of time. Returns how many were embedded."""
    from calendeal import snapshot

    try:
        deals = snapshot.load(snapshot_name)
    except SystemExit as e:  # no snapshot yet: nothing to build, the app will fetch live sources
        print(f"[vectorstore] {e}")
        return 0
    n = sync(deals)
    print(f"[vectorstore] {len(deals)} deals in snapshot '{snapshot_name}', {n} newly embedded")
    return n


if __name__ == "__main__":
    import sys

    if len(sys.argv) >= 2 and sys.argv[1] == "build":
        build(sys.argv[2] if len(sys.argv) > 2 else "latest")
    else:
        print(__doc__)
