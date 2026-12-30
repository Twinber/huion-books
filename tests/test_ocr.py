import asyncio
import secrets
from pathlib import Path

import httpx
import pytest

from huion_books.config import Settings
from huion_books.ocr import OcrError, transcribe_image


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

        async def post(self, url, params=None, json=None):
            assert "generateContent" in url
            assert params["key"] == dummy_key
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    text, label = asyncio.run(
        transcribe_image(img, Settings(ocr_provider="gemini", gemini_api_key=dummy_key, gemini_model="gemini-2.5-flash"))
    )
    assert text == "# Apunte\n- línea 1"
    assert label == "gemini:gemini-2.5-flash"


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
