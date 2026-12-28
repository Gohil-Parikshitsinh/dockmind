"""agent/cache.py — JSON-file cache for `agent/llm.py` live-provider responses.

Keyed by sha256(model + system + prompt): an identical request (same configured model, same
system prompt, same user prompt) is served from disk instead of calling a provider again.

Cache entries are written **only** after a successful *live* provider response (see
`agent/llm.py:complete`), never after a fallback-only response. Reasoning: the deterministic
`fallback_fn` is already instant and free to recompute, so caching it buys nothing; worse, it
would permanently mask a provider that was down for one call but would have succeeded on a
retry, since a cached fallback would keep winning over the real chain forever.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

# Module-global so tests can `monkeypatch.setattr(cache, "CACHE_PATH", tmp_path / "x.json")`
# and have get()/put() pick up the new location (they read this name at call time, not via a
# bound default argument, so the monkeypatch takes effect).
CACHE_PATH = Path(__file__).parent / "cache" / "llm_cache.json"


def cache_key(prompt: str, *, system: str | None = None, model: str = "default") -> str:
    """Return the sha256 hex digest identifying this (model, system, prompt) request."""
    raw = f"{model}\x00{system or ''}\x00{prompt}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _read_all(path: Path) -> dict:
    """Load the whole cache file, tolerating a missing or corrupt file (returns {})."""
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def get(key: str, path: Path | None = None) -> str | None:
    """Return the cached text for `key`, or None on a cache miss / unreadable cache file."""
    path = path if path is not None else CACHE_PATH
    return _read_all(path).get(key)


def put(key: str, text: str, path: Path | None = None) -> None:
    """Persist `text` under `key`, creating the cache directory/file if they don't exist yet."""
    path = path if path is not None else CACHE_PATH
    data = _read_all(path)
    data[key] = text
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
