"""tests/test_agent_llm.py — agent/llm.py (provider chain) + agent/cache.py.

Every test forces a fully offline/mocked environment: `DOCKMIND_LLM_MODE`/`LLM_PROVIDER`/API-key
env vars are reset per test, the on-disk cache is redirected to a throwaway tmp file, and every
`httpx.Client` is monkeypatched out — no test in this file ever opens a real socket.
"""
from __future__ import annotations

import httpx
import pytest

from agent import cache as cache_mod
from agent import llm as llm_mod


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """Point the cache at a throwaway per-test file so tests never share or pollute state."""
    monkeypatch.setattr(cache_mod, "CACHE_PATH", tmp_path / "llm_cache.json")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Start every test from a clean slate: no leftover mode/provider/API-key env vars."""
    for var in (
        "DOCKMIND_LLM_MODE",
        "LLM_PROVIDER",
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "OPENROUTER_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)


def _fallback() -> str:
    return "deterministic fallback text"


def _forbid_network(monkeypatch):
    """Install an httpx.Client stand-in that fails the test if ever constructed."""

    def _boom(*args, **kwargs):
        raise AssertionError("httpx.Client must not be constructed — a real network call was attempted")

    monkeypatch.setattr(httpx, "Client", _boom)


# --- offline mode -----------------------------------------------------------------------------


def test_offline_mode_returns_fallback(monkeypatch):
    """DOCKMIND_LLM_MODE=offline returns the fallback with source='fallback'."""
    monkeypatch.setenv("DOCKMIND_LLM_MODE", "offline")
    result = llm_mod.complete("hello", purpose="test", fallback_fn=_fallback)
    assert result.source == "fallback"
    assert result.text == "deterministic fallback text"
    assert result.provider is None


def test_unset_mode_defaults_to_offline():
    """With DOCKMIND_LLM_MODE unset (the overnight default), complete() still returns fallback."""
    result = llm_mod.complete("hello", purpose="test", fallback_fn=_fallback)
    assert result.source == "fallback"


def test_offline_mode_never_touches_the_network(monkeypatch):
    """Offline mode must skip the provider chain entirely, even with API keys present."""
    monkeypatch.setenv("DOCKMIND_LLM_MODE", "offline")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-present-but-unused")
    _forbid_network(monkeypatch)
    result = llm_mod.complete("hello", purpose="test", fallback_fn=_fallback)
    assert result.source == "fallback"


def test_stub_provider_forces_fallback_even_in_live_mode(monkeypatch):
    """LLM_PROVIDER=stub forces the deterministic fallback path regardless of DOCKMIND_LLM_MODE."""
    monkeypatch.setenv("DOCKMIND_LLM_MODE", "live")
    monkeypatch.setenv("LLM_PROVIDER", "stub")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-present-but-unused")
    _forbid_network(monkeypatch)
    result = llm_mod.complete("hello", purpose="test", fallback_fn=_fallback)
    assert result.source == "fallback"
    assert result.provider is None


# --- mocked provider chain helpers -------------------------------------------------------------


class _FakeResponse:
    def __init__(self, json_data):
        self._json = json_data

    def raise_for_status(self):
        pass

    def json(self):
        return self._json


class _FakeClient:
    """httpx.Client stand-in: Gemini always answers successfully."""

    calls: list[str] = []

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, **kwargs):
        _FakeClient.calls.append(url)
        if "generativelanguage" in url:
            return _FakeResponse(
                {"candidates": [{"content": {"parts": [{"text": "live gemini answer"}]}}]}
            )
        raise AssertionError(f"unexpected provider called: {url}")


# --- cache -----------------------------------------------------------------------------------


def test_cache_hit_skips_provider_after_live_success(monkeypatch):
    """A cache hit returns source='cached' without re-calling the mocked provider."""
    monkeypatch.setenv("DOCKMIND_LLM_MODE", "live")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    _FakeClient.calls = []
    monkeypatch.setattr(httpx, "Client", _FakeClient)

    first = llm_mod.complete("same prompt", purpose="test", fallback_fn=_fallback)
    assert first.source == "live"
    assert first.provider == "gemini"
    assert first.text == "live gemini answer"
    assert len(_FakeClient.calls) == 1

    second = llm_mod.complete("same prompt", purpose="test", fallback_fn=_fallback)
    assert second.source == "cached"
    assert second.text == "live gemini answer"
    assert second.provider is None
    assert len(_FakeClient.calls) == 1  # no second provider call was made


def test_cache_hit_via_preseeded_file(monkeypatch, tmp_path):
    """A cache pre-seeded directly on disk is hit without any provider call at all."""
    monkeypatch.setenv("DOCKMIND_LLM_MODE", "live")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    _forbid_network(monkeypatch)

    key = cache_mod.cache_key("preseeded prompt", system=None, model=llm_mod.MODEL_ID)
    cache_mod.put(key, "preseeded answer")

    result = llm_mod.complete("preseeded prompt", purpose="test", fallback_fn=_fallback)
    assert result.source == "cached"
    assert result.text == "preseeded answer"


def test_fallback_only_response_is_not_cached(monkeypatch):
    """A fallback-only (offline) response is never written to the cache."""
    monkeypatch.setenv("DOCKMIND_LLM_MODE", "offline")
    llm_mod.complete("never cached", purpose="test", fallback_fn=_fallback)
    key = cache_mod.cache_key("never cached", system=None, model=llm_mod.MODEL_ID)
    assert cache_mod.get(key) is None


def test_cache_key_is_deterministic_and_input_sensitive():
    """cache_key() is a pure function of (model, system, prompt)."""
    k1 = cache_mod.cache_key("hello", system="sys", model="m")
    k2 = cache_mod.cache_key("hello", system="sys", model="m")
    k3 = cache_mod.cache_key("hello world", system="sys", model="m")
    assert k1 == k2
    assert k1 != k3


# --- provider fallthrough ----------------------------------------------------------------------


def test_provider_failure_falls_through_to_next_provider(monkeypatch):
    """If Gemini errors out, Groq (the next provider in the chain) is tried and its answer used."""
    monkeypatch.setenv("DOCKMIND_LLM_MODE", "live")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("GROQ_API_KEY", "fake")

    class _FailThenGroq:
        calls: list[str] = []

        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            _FailThenGroq.calls.append(url)
            if "generativelanguage" in url:
                raise httpx.ConnectTimeout("simulated timeout")
            if "groq.com" in url:
                return _FakeResponse({"choices": [{"message": {"content": "live groq answer"}}]})
            raise AssertionError(f"unexpected provider called: {url}")

    _FailThenGroq.calls = []
    monkeypatch.setattr(httpx, "Client", _FailThenGroq)
    result = llm_mod.complete("another prompt", purpose="test", fallback_fn=_fallback)
    assert result.source == "live"
    assert result.provider == "groq"
    assert result.text == "live groq answer"
    assert len(_FailThenGroq.calls) == 2  # gemini tried (failed), then groq tried (succeeded)


def test_all_providers_fail_falls_back_without_raising(monkeypatch):
    """If every provider in the chain fails, complete() returns the fallback, never an exception."""
    monkeypatch.setenv("DOCKMIND_LLM_MODE", "live")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("GROQ_API_KEY", "fake")
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")

    class _AllFail:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            raise httpx.ConnectError("simulated network failure")

    monkeypatch.setattr(httpx, "Client", _AllFail)
    result = llm_mod.complete("yet another prompt", purpose="test", fallback_fn=_fallback)
    assert result.source == "fallback"
    assert result.text == "deterministic fallback text"
    assert result.provider is None


def test_missing_api_keys_skip_straight_to_fallback(monkeypatch):
    """With no provider API keys set, live mode falls through the whole chain without any HTTP call."""
    monkeypatch.setenv("DOCKMIND_LLM_MODE", "live")
    _forbid_network(monkeypatch)
    result = llm_mod.complete("hello", purpose="test", fallback_fn=_fallback)
    assert result.source == "fallback"


def test_complete_never_raises_on_unexpected_provider_response_shape(monkeypatch):
    """A malformed/unexpected provider JSON shape is treated as a failure, not an exception."""
    monkeypatch.setenv("DOCKMIND_LLM_MODE", "live")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")

    class _MalformedClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            return _FakeResponse({"unexpected": "shape"})

    monkeypatch.setattr(httpx, "Client", _MalformedClient)
    result = llm_mod.complete("hello", purpose="test", fallback_fn=_fallback)
    assert result.source == "fallback"
    assert result.text == "deterministic fallback text"
