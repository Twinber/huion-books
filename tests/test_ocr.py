import asyncio
import secrets
from pathlib import Path

import httpx
import pytest

from huion_books.config import Settings
from huion_books.ocr import OcrError, list_gemini_models, list_ollama_models, transcribe_image


def test_ocr_disabled_raises_clear_error(tmp_path: Path):
    img = tmp_path / "p.png"
    img.write_bytes(b"png")
    with pytest.raises(OcrError, match="desactivado"):
        asyncio.run(transcribe_image(img, Settings(ocr_provider="none")))


def test_ocr_gemini_parses_response(tmp_path: Path, monkeypatch):
    img = tmp_path / "p.png"
    img.write_bytes(b"fake-png")
    dummy_key = secrets.token_urlsafe(16)

    class FakeResponse:
        status_code = 200
        text = "ok"

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "# Apunte\n- línea 1"}]}}]}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, url, headers=None, json=None):
            assert "generateContent" in url
            assert "gemini-3.5-flash-lite" in url
            assert headers["x-goog-api-key"] == dummy_key
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    text, label = asyncio.run(
        transcribe_image(img, Settings(ocr_provider="gemini", gemini_api_key=dummy_key))
    )
    assert text == "# Apunte\n- línea 1"
    assert label == "gemini:gemini-3.5-flash-lite"


def test_list_gemini_models_filters_and_sorts(monkeypatch):
    dummy_key = secrets.token_urlsafe(16)

    class FakeOkResponse:
        status_code = 200
        text = "ok"

        def json(self):
            return {
                "models": [
                    {"name": "models/gemini-3.5-flash-lite", "displayName": "Gemini 3.5 Flash-Lite", "supportedGenerationMethods": ["generateContent"]},
                    {"name": "models/gemini-3.8-flash", "displayName": "Gemini 3.8 Flash", "supportedGenerationMethods": ["generateContent"]},
                    {"name": "models/gemini-4-argon", "displayName": "Gemini 4 Argon", "supportedGenerationMethods": ["generateContent"]},
                    {"name": "models/gemini-embedding-001", "displayName": "Embedding", "supportedGenerationMethods": ["embedContent"]},
                    {"name": "models/gemini-3.1-tts", "displayName": "TTS", "supportedGenerationMethods": ["generateContent"]},
                ]
            }

    class FakeOkClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, params=None, headers=None):
            assert headers["x-goog-api-key"] == dummy_key
            return FakeOkResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeOkClient)
    res = asyncio.run(list_gemini_models(dummy_key))
    assert res["ok"] is True
    assert [m["name"] for m in res["models"]] == ["gemini-4-argon", "gemini-3.8-flash", "gemini-3.5-flash-lite"]

    empty = asyncio.run(list_gemini_models(""))
    assert empty["ok"] is False


def test_ocr_ollama_parses_response(tmp_path: Path, monkeypatch):
    img = tmp_path / "p.png"
    img.write_bytes(b"fake-png")

    class FakeResponse:
        status_code = 200
        text = "ok"

        def json(self):
            return {"message": {"content": "Idea clave"}}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, url, json=None):
            assert url == "http://localhost:11434/api/chat"
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    text, label = asyncio.run(
        transcribe_image(img, Settings(ocr_provider="ollama", ollama_model="qwen2.5vl:7b"))
    )
    assert text == "Idea clave"
    assert label == "ollama:qwen2.5vl:7b"


def test_ocr_ollama_retries_without_think_when_unsupported(tmp_path: Path, monkeypatch):
    img = tmp_path / "p.png"
    img.write_bytes(b"fake-png")
    sent_payloads = []

    class FakeResponse:
        def __init__(self, status_code, text, body):
            self.status_code = status_code
            self.text = text
            self._body = body

        def json(self):
            return self._body

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, url, json=None):
            sent_payloads.append(dict(json))
            if "think" in json:
                return FakeResponse(400, "model does not support think parameter", {})
            return FakeResponse(200, "ok", {"message": {"content": "Texto limpio"}})

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    text, label = asyncio.run(transcribe_image(img, Settings(ocr_provider="ollama", ollama_model="glm-ocr:latest")))
    assert text == "Texto limpio"
    assert label == "ollama:glm-ocr:latest"
    assert "think" in sent_payloads[0] and "think" not in sent_payloads[1]


def test_list_ollama_models_ok_and_error(monkeypatch):
    class FakeOkResponse:
        status_code = 200

        def json(self):
            return {
                "models": [
                    {"name": "qwen3-vl:4b", "size": 3_300_000_000, "details": {"family": "qwen3vl", "parameter_size": "4B"}},
                    {"name": "glm-ocr:latest", "size": 2_200_000_000, "details": {"family": "glm", "parameter_size": "1B"}},
                ]
            }

    class FakeOkClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url):
            assert url == "http://localhost:11434/api/tags"
            return FakeOkResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeOkClient)
    res = asyncio.run(list_ollama_models("http://localhost:11434"))
    assert res["ok"] is True
    assert [m["name"] for m in res["models"]] == ["glm-ocr:latest", "qwen3-vl:4b"]

    class FakeErrClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url):
            raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "AsyncClient", FakeErrClient)
    err = asyncio.run(list_ollama_models("http://localhost:11434"))
    assert err["ok"] is False
    assert err["models"] == []
