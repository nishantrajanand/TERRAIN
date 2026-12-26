"""Lightweight local TTL cache with stale-read fallback and disk persistence."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("mirror.geography.cache")


class LocalTTLCache:
    """Thread/async-safe local cache storing JSON payloads under data/cache/."""

    def __init__(self, cache_dir: str | Path | None, ttl_seconds: int = 86400) -> None:
        self._ttl_seconds = ttl_seconds
        self._cache_dir = Path(cache_dir) if cache_dir else None
        self._memory: dict[str, tuple[float, Any]] = {}

    def _make_key_hash(self, namespace: str, key: str) -> str:
        raw = f"{namespace}:{key}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:24]

    def _disk_path(self, namespace: str, key_hash: str) -> Path | None:
        if self._cache_dir is None:
            return None
        return self._cache_dir / namespace / f"{key_hash}.json"

    def get_with_meta(
        self, namespace: str, key: str, *, allow_stale: bool = False
    ) -> tuple[Any | None, bool]:
        """Return (value, is_stale). Never deletes expired entry if allow_stale is possible."""
        key_hash = self._make_key_hash(namespace, key)
        now = time.time()

        mem_entry = self._memory.get(f"{namespace}:{key_hash}")
        if mem_entry is not None:
            expires_at, value = mem_entry
            if expires_at > now:
                return value, False
            if allow_stale:
                return value, True

        path = self._disk_path(namespace, key_hash)
        if path is not None and path.is_file():
            try:
                envelope = json.loads(path.read_text(encoding="utf-8"))
                expires_at = float(envelope.get("expires_at", 0))
                if "value" in envelope:
                    value = envelope["value"]
                    self._memory[f"{namespace}:{key_hash}"] = (expires_at, value)
                    if expires_at > now:
                        return value, False
                    if allow_stale:
                        return value, True
            except Exception as exc:
                logger.debug("Ignoring unreadable cache entry %s: %s", path, exc)
        return None, False

    def get(self, namespace: str, key: str) -> Any | None:
        value, _ = self.get_with_meta(namespace, key, allow_stale=False)
        return value

    def get_stale(self, namespace: str, key: str) -> Any | None:
        value, _ = self.get_with_meta(namespace, key, allow_stale=True)
        return value

    def set(self, namespace: str, key: str, value: Any) -> None:
        key_hash = self._make_key_hash(namespace, key)
        expires_at = time.time() + self._ttl_seconds
        self._memory[f"{namespace}:{key_hash}"] = (expires_at, value)

        path = self._disk_path(namespace, key_hash)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            envelope = {"expires_at": expires_at, "saved_at": time.time(), "value": value}
            tmp_path = path.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(envelope, ensure_ascii=False), encoding="utf-8")
            tmp_path.replace(path)
        except Exception as exc:
            logger.debug("Could not persist cache entry %s: %s", path, exc)
