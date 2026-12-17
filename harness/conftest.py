"""Shared fixtures for the crewAI x VektorFlow integration test suite.

All traffic goes to a loopback mock server (mock_backends.py). No paid API
keys, no external network, telemetry disabled.
"""

from __future__ import annotations

import os
import sys

os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_DISABLE_TRACKING", "true")
os.environ.setdefault("CREWAI_TESTING", "true")
os.environ.setdefault("CREWAI_DISABLE_VERSION_CHECK", "true")

import pytest  # noqa: E402

sys.path.insert(0, os.path.dirname(__file__))

import mock_backends  # noqa: E402
from crewai import LLM  # noqa: E402


@pytest.fixture(scope="session")
def mock_server():
    server, base = mock_backends.start(0)
    yield base
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def reset_mock():
    mock_backends.STATE.reset()
    yield


@pytest.fixture()
def mock_base(mock_server):
    return mock_server


def _openai_clone(model: str, base: str) -> LLM:
    # crewAI's native OpenAI-compatible route (no LiteLLM needed)
    return LLM(
        model=model,
        custom_openai=True,
        base_url=f"{base}/v1",
        api_key="sk-mock-not-a-real-key",
        temperature=0.0,
    )


@pytest.fixture()
def opencode_llm(mock_server):
    return _openai_clone("opencode-clone", mock_server)


@pytest.fixture()
def muse_llm(mock_server):
    return _openai_clone("muse-clone", mock_server)


@pytest.fixture()
def gemini_llm(mock_server):
    pytest.importorskip("google.genai", reason="google-genai SDK not installed")
    return LLM(
        model="gemini-clone",
        provider="gemini",
        api_key="mock-gemini-key",
        client_params={
            "http_options": {
                "base_url": mock_server,
                "api_version": "v1beta",
            }
        },
        temperature=0.0,
    )


@pytest.fixture()
def backend_llm(request, opencode_llm, muse_llm, gemini_llm):
    """Parametrized fixture over the three provider clones."""
    name = request.param
    return {"opencode": opencode_llm, "muse": muse_llm, "gemini": gemini_llm}[name]
