"""agent/llm.py — the ONLY place in this codebase allowed to make LLM calls (CLAUDE.md).

Mode precedence, checked once per `complete()` call:

1. ``LLM_PROVIDER=stub``        -> always `fallback_fn()`, `source="fallback"`. Deterministic
                                    test mode (ARCHITECTURE.md §8 "Deterministic tests"); skips
                                    the cache and the network entirely.
2. ``DOCKMIND_LLM_MODE=offline`` -> same effect as stub: skip the provider chain entirely and
   (or unset — the overnight default)  call `fallback_fn()` directly. This is the default so a
                                    forgotten env var never makes a network call.
3. ``DOCKMIND_LLM_MODE=live``   -> check the cache first; on a miss, try the provider chain
                                    Gemini -> Groq -> OpenRouter in order. The first provider to
                                    answer successfully is cached and returned as
                                    `source="live"`. If every provider is missing its API key,
                                    errors, or times out, fall through to `fallback_fn()`
                                    (`source="fallback"`, not cached).

`complete()` never raises to its caller: every provider call (network error, timeout, bad JSON
shape) is caught and treated as that provider failing, falling through to the next one.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Callable, Literal

import httpx

from agent.cache import cache_key, get as cache_get, put as cache_put

TIMEOUT_S = 15.0  # hard per-provider-call timeout (ARCHITECTURE.md §8 "LLM fallback timeout")

# Stable tag folded into the cache key. The chain order is fixed, so a cache hit found under this
# tag is valid regardless of which provider in the chain originally produced it.
MODEL_ID = "dockmind-agent-v1"


@dataclass
class LLMResult:
    """Result of an `agent/llm.py` `complete()` call. Not a SCHEMA.md type — agent-local only."""

    text: str
    source: Literal["live", "cached", "fallback"]
    provider: str | None = None


LAST_ERRORS: dict[str, str] = {}


def _record_error(provider: str, exc: Exception) -> None:
    """Keep the latest failure per provider (keys redacted) for /api/llm/status and the logs."""
    msg = f"{type(exc).__name__}: {exc}"
    for env in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        val = os.environ.get(env)
        if val:
            msg = msg.replace(val, "***")
    LAST_ERRORS[provider] = msg[:300]
    logging.getLogger("dockmind.llm").warning("LLM provider %s failed: %s", provider, LAST_ERRORS[provider])


def llm_status() -> dict:
    """Non-secret diagnostics: mode, model, which keys are set, last error per provider."""
    return {
        "mode": os.environ.get("DOCKMIND_LLM_MODE", "offline"),
        "gemini_model": os.environ.get("GEMINI_MODEL", "gemini-3.8-flash"),
        "keys_set": {k: bool(os.environ.get(k)) for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY")},
        "last_errors": dict(LAST_ERRORS),
    }


def _gemini(system: str | None, prompt: str, json_schema: dict | None) -> str:
    """Call Gemini's generateContent endpoint. Raises on any failure (caller catches it)."""
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY not set")
    # Model is configurable: Google retires Gemini model names over time (gemini-1.5-flash is gone),
    # so read GEMINI_MODEL and default to a current Flash model.
    model = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={key}"
    )
    body: dict = {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    with httpx.Client(timeout=TIMEOUT_S) as client:
        resp = client.post(url, json=body)
        resp.raise_for_status()
        data = resp.json()
    parts = data["candidates"][0]["content"]["parts"]
    # Newer models may return thought parts first; keep only the answer text.
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    if not text.strip():
        raise RuntimeError("Gemini returned no text")
    return text


def _groq(system: str | None, prompt: str, json_schema: dict | None) -> str:
    """Call Groq's OpenAI-compatible chat completions endpoint. Raises on any failure."""
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        raise RuntimeError("GROQ_API_KEY not set")
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    body = {"model": "llama-3.1-8b-instant", "messages": messages}
    headers = {"Authorization": f"Bearer {key}"}
    with httpx.Client(timeout=TIMEOUT_S) as client:
        resp = client.post(
            "https://api.groq.com/openai/v1/chat/completions", json=body, headers=headers
        )
        resp.raise_for_status()
        data = resp.json()
    return data["choices"][0]["message"]["content"]


def _openrouter(system: str | None, prompt: str, json_schema: dict | None) -> str:
    """Call OpenRouter's OpenAI-compatible chat completions endpoint. Raises on any failure."""
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY not set")
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    body = {"model": "openrouter/auto", "messages": messages}
    headers = {"Authorization": f"Bearer {key}"}
    with httpx.Client(timeout=TIMEOUT_S) as client:
        resp = client.post(
            "https://openrouter.ai/api/v1/chat/completions", json=body, headers=headers
        )
        resp.raise_for_status()
        data = resp.json()
    return data["choices"][0]["message"]["content"]


# Fixed fallthrough order: Gemini -> Groq -> OpenRouter (ARCHITECTURE.md "LLM / VLM" row).
_PROVIDER_CHAIN: list[tuple[str, Callable[[str | None, str, dict | None], str]]] = [
    ("gemini", _gemini),
    ("groq", _groq),
    ("openrouter", _openrouter),
]


def complete(
    prompt: str,
    *,
    system: str | None = None,
    json_schema: dict | None = None,
    purpose: str,
    fallback_fn: Callable[[], str],
) -> LLMResult:
    """Return an `LLMResult` for `prompt`, respecting mode / cache / provider-chain / fallback.

    `purpose` is a short tag (e.g. "summary", "qa", "nl_rule") identifying the caller for
    logging/observability; it is deliberately NOT part of the cache key, so the exact same
    prompt+system reused by two callers still shares a cache entry.

    `fallback_fn` takes no arguments and must return deterministic text — it is the only thing
    ever invoked in offline/stub mode, and the last resort when every live provider fails.

    `json_schema`, if given, documents the shape the caller expects back; `complete()` itself
    does not enforce it (callers such as `agent/qa.py`/`agent/nl_rules.py` validate the text
    against their own Pydantic models and must not trust it blindly — see CLAUDE.md prompt-
    injection hygiene rule).

    Never raises: any exception anywhere in the provider chain is caught and treated as that
    provider failing.
    """
    provider_mode = os.environ.get("LLM_PROVIDER", "").strip().lower()
    llm_mode = os.environ.get("DOCKMIND_LLM_MODE", "offline").strip().lower()

    if provider_mode == "stub" or llm_mode != "live":
        return LLMResult(text=fallback_fn(), source="fallback", provider=None)

    key = cache_key(prompt, system=system, model=MODEL_ID)
    cached = cache_get(key)
    if cached is not None:
        return LLMResult(text=cached, source="cached", provider=None)

    for name, call in _PROVIDER_CHAIN:
        try:
            text = call(system, prompt, json_schema)
        except Exception as exc:  # record why, with API keys redacted, then try the next provider
            _record_error(name, exc)
            continue
        if not text:
            continue
        try:
            cache_put(key, text)
        except Exception:
            pass  # a cache-write failure must not turn a successful live answer into an error
        return LLMResult(text=text, source="live", provider=name)

    return LLMResult(text=fallback_fn(), source="fallback", provider=None)
