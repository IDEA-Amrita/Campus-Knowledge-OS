"""Turns text into 768-number vectors for search by meaning. Runs on this machine, without a key or a quota."""

import asyncio
import threading
from abc import ABC, abstractmethod
from functools import lru_cache
from typing import Any

import numpy as np

from app.core.config import get_settings

# The 8-bit ONNX export of BAAI/bge-base-en-v1.5: about 110 MB instead of 440 MB. Passages and questions
# must use the same file, so its revision is pinned. Changing it means embedding every passage again.
MODEL_REPOSITORY = "Xenova/bge-base-en-v1.5"
MODEL_REVISION = "4d6cd88e18e51a5e020c2c305726d76ada9c03cf"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
MAX_TOKENS = 512
BATCH = 16


class EmbeddingProvider(ABC):
    dimensions: int = 768

    @abstractmethod
    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    @abstractmethod
    async def embed_query(self, text: str) -> list[float]: ...


class LocalBGEProvider(EmbeddingProvider):
    def __init__(self, threads: int) -> None:
        self.threads = threads
        self._lock = threading.Lock()
        self._loaded: tuple[Any, Any] | None = None

    def _model(self) -> tuple[Any, Any]:
        if self._loaded is None:
            import onnxruntime
            from huggingface_hub import hf_hub_download
            from tokenizers import Tokenizer

            def fetch(name: str) -> str:
                return hf_hub_download(MODEL_REPOSITORY, name, revision=MODEL_REVISION)

            tokenizer = Tokenizer.from_file(fetch("tokenizer.json"))
            tokenizer.truncation = tokenizer.padding = None
            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = self.threads
            session = onnxruntime.InferenceSession(
                fetch("onnx/model_quantized.onnx"), options, providers=["CPUExecutionProvider"]
            )
            self._loaded = tokenizer.compile(), session
        return self._loaded

    def _embed(self, texts: list[str]) -> list[list[float]]:
        with self._lock:
            tokenizer, session = self._model()
            rows = [tokenizer.encode(text).ids for text in texts]
            # Keep the closing token when a long passage is cut.
            rows = [ids if len(ids) <= MAX_TOKENS else [*ids[: MAX_TOKENS - 1], ids[-1]] for ids in rows]
            result: list[list[float]] = [[] for _ in rows]
            # Similar lengths together, so little time goes to padding.
            order = sorted(range(len(rows)), key=lambda index: len(rows[index]))
            for start in range(0, len(order), BATCH):
                batch = order[start : start + BATCH]
                ids = np.zeros((len(batch), max(len(rows[index]) for index in batch)), dtype=np.int64)
                mask = np.zeros_like(ids)
                for line, index in enumerate(batch):
                    ids[line, : len(rows[index])] = rows[index]
                    mask[line, : len(rows[index])] = 1
                inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
                vectors = session.run(None, inputs)[0][:, 0]
                vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
                for line, index in enumerate(batch):
                    result[index] = vectors[line].tolist()
            return result

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self._embed, texts)

    async def embed_query(self, text: str) -> list[float]:
        return (await asyncio.to_thread(self._embed, [QUERY_PREFIX + text]))[0]


@lru_cache
def get_embeddings() -> EmbeddingProvider:
    settings = get_settings()
    if settings.embedding_provider != "local_bge":
        raise RuntimeError(f"The embedding provider {settings.embedding_provider} is not built yet")
    return LocalBGEProvider(settings.embedding_threads)
