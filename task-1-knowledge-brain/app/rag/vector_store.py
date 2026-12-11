"""Lightweight local ChromaDB + FastEmbed vector store (no PyTorch, no external API key)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings

from app.config import settings


class FastEmbedFunction(EmbeddingFunction[Documents]):
    """ChromaDB embedding function backed by fastembed (ONNX)."""

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5") -> None:
        self._model_name = model_name
        self._model: Any = None

    def _get_model(self) -> Any:
        if self._model is None:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name=self._model_name)
        return self._model

    def __call__(self, input: Documents) -> Embeddings:
        model = self._get_model()
        return [vec.tolist() for vec in model.embed(list(input))]


class VectorStore:
    """Persistent ChromaDB collection for article chunks and expert memory."""

    def __init__(self, persist_dir: Path | None = None, collection_name: str = "knowledge_brain") -> None:
        target = persist_dir or settings.chroma_dir
        target.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(target))
        self._embed_fn = FastEmbedFunction()
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            embedding_function=self._embed_fn,
            metadata={"hnsw:space": "cosine"},
        )

    def upsert_chunks(
        self,
        chunk_ids: list[str],
        texts: list[str],
        metadatas: list[dict[str, str | int]],
    ) -> None:
        if not chunk_ids:
            return
        self._collection.upsert(
            ids=chunk_ids,
            documents=texts,
            metadatas=metadatas,
        )

    def delete_chunks(self, chunk_ids: list[str]) -> None:
        if not chunk_ids:
            return
        self._collection.delete(ids=chunk_ids)

    def query(self, query_text: str, top_k: int = 10) -> list[tuple[str, float]]:
        count = self._collection.count()
        if count == 0:
            return []
        n = min(top_k, count)
        res = self._collection.query(
            query_texts=[query_text],
            n_results=n,
            include=["distances"],
        )
        ids = res.get("ids", [[]])[0]
        distances = res.get("distances", [[]])[0]
        # Cosine distance in [0, 2] -> similarity in [0, 1]
        return [(cid, max(0.0, 1.0 - float(dist))) for cid, dist in zip(ids, distances)]


_default_store: VectorStore | None = None


def get_vector_store() -> VectorStore:
    global _default_store
    if _default_store is None:
        _default_store = VectorStore()
    return _default_store
