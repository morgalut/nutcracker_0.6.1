"""Batch optional key extraction and embedding for stored entries."""
from __future__ import annotations

import time
import warnings
from typing import Callable, Iterable, Optional, Sequence

from ..errors import NutCrackerError
from ..types import Entry


class KeyEnricher:
    def __init__(self, extractor: Optional[Callable[[list[str]], Sequence[Sequence[str]]]]) -> None:
        self._extractor = extractor
        self._keyed: set[int] = set()

    def mark_keyed(self, entry_id: int) -> None:
        self._keyed.add(entry_id)

    def sync(
        self,
        max_entries: Optional[int],
        batch: int,
        *,
        entries: Callable[[], Iterable[Entry]],
        restore: Callable[[int], str],
        add_keys: Callable[[int, list[str]], None],
    ) -> int:
        if self._extractor is None:
            return 0
        pending = [
            entry for entry in entries()
            if entry.id not in self._keyed and entry.kind != "summary" and entry.quarantined is None
        ]
        if max_entries is not None:
            pending = pending[:max_entries]
        done = 0
        for start in range(0, len(pending), max(1, batch)):
            chunk = pending[start:start + batch]
            try:
                out = self._extractor([restore(e.id) for e in chunk])
                if len(out) != len(chunk):
                    raise ValueError("key_extractor returned a different number of results than texts")
            except Exception as exc:  # the extractor is user code or a network call
                warnings.warn(
                    f"key_extractor failed ({type(exc).__name__}); keys not added for {len(pending) - start} entries",
                    RuntimeWarning,
                    stacklevel=3,
                )
                return done
            for e, ks in zip(chunk, out):
                ks = [str(k).strip() for k in (ks or []) if str(k).strip()][:64 - e.keys]
                if ks:
                    add_keys(e.id, [k[:2000] for k in ks])
                    done += 1
                self.mark_keyed(e.id)
        return done


def sample_chunks(text: str, size: int, max_chunks: int) -> list[str]:
    parts = [text[i : i + size] for i in range(0, len(text), size)] or [text]
    if len(parts) > max_chunks:
        k = max_chunks
        idx = sorted({round(i * (len(parts) - 1) / (k - 1)) for i in range(k)}) if k > 1 else [0]
        parts = [parts[i] for i in idx]
    return parts


class EmbeddingIndex:
    def __init__(
        self,
        embedder: Optional[Callable[[list[str]], Sequence[Sequence[float]]]],
        chunk_chars: int,
        max_chunks: int,
        batch: int,
    ) -> None:
        self._embedder = embedder
        self._chunk_chars = max(200, int(chunk_chars))
        self._max_chunks = max(1, int(max_chunks))
        self._batch = max(1, int(batch))
        self._embedded: set[int] = set()
        self._retry_at = 0.0

    @property
    def enabled(self) -> bool:
        return self._embedder is not None

    def invalidate(self, entry_id: int) -> None:
        self._embedded.discard(entry_id)

    def chunks(self, text: str) -> list[str]:
        return sample_chunks(text, self._chunk_chars, self._max_chunks)

    def warn(self, exc: BaseException, *, stacklevel: int = 4) -> None:
        self._retry_at = time.monotonic() + 30.0
        warnings.warn(
            f"embedder failed ({type(exc).__name__}); search continues on keywords for 30 s",
            RuntimeWarning,
            stacklevel=stacklevel,
        )

    def embed_query(self, query: str, *, sync: Callable[[], int]) -> Optional[list[float]]:
        if time.monotonic() < self._retry_at:
            return None
        embedder = self._embedder
        if embedder is None:
            return None
        sync()
        try:
            return [float(x) for x in embedder([query])[0]]
        except Exception as exc:
            self.warn(exc)
            return None

    def sync(
        self,
        max_entries: Optional[int],
        *,
        entry_count: Callable[[], int],
        get: Callable[[int], Entry],
        restore: Callable[[int], str],
        chunks: Callable[[str], list[str]],
        set_vectors: Callable[[int, list[list[float]]], None],
    ) -> int:
        embedder = self._embedder
        if embedder is None or time.monotonic() < self._retry_at:
            return 0
        done = 0
        pending = [i for i in range(1, entry_count() + 1) if i not in self._embedded]
        if max_entries is not None:
            pending = pending[:max_entries]
        batch: list[tuple[int, list[str]]] = []

        def flush() -> bool:
            nonlocal done
            if not batch:
                return True
            texts = [t for _, cs in batch for t in cs]
            try:
                vecs = embedder(texts)
                if len(vecs) != len(texts):
                    raise ValueError("embedder returned a different number of vectors than texts")
            except Exception as exc:
                self.warn(exc, stacklevel=5)
                batch.clear()
                return False
            pos = 0
            for eid, cs in batch:
                part = [list(map(float, v)) for v in vecs[pos : pos + len(cs)]]
                pos += len(cs)
                try:
                    set_vectors(eid, part)
                except NutCrackerError as exc:
                    self.warn(exc, stacklevel=5)
                    batch.clear()
                    return False
                self._embedded.add(eid)
                done += 1
            batch.clear()
            return True

        for eid in pending:
            info = get(eid)
            if info.kind == "summary" or info.quarantined is not None:
                self._embedded.add(eid)
                continue
            batch.append((eid, chunks(restore(eid))))
            if sum(len(cs) for _, cs in batch) >= self._batch and not flush():
                return done
        flush()
        return done
