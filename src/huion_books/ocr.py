"""Pluggable handwriting OCR: disabled (`none`), Gemini API, or Ollama vision."""
from __future__ import annotations

import base64
from pathlib import Path

import httpx

from huion_books.config import Settings

OCR_PROMPT = (
    "Transcribe con máxima fidelidad el texto manuscrito de esta página en español "
    "a Markdown limpio. Conserva títulos, listas, flechas o esquemas breves si los hay. "
    "No añadas explicaciones ni comentarios fuera de la transcripción."
)


class OcrError(Exception):
    """Raised when OCR is disabled, misconfigured, or fails upstream."""


async def transcribe_image(png_path: Path, settings: Settings) -> tuple[str, str]:
    """Return `(markdown_text, provider_label)`."""
    if not png_path.is_file():
        raise OcrError(f"Imagen no encontrada: {png_path}")

    provider = settings.ocr_provider
    if provider == "none":
        raise OcrError("OCR desactivado. Elige Gemini API u Ollama en Ajustes.")

    img_b64 = base64.b64encode(png_path.read_bytes()).decode("ascii")

    if provider == "gemini":
        api_key = settings.effective_gemini_key()
        if not api_key:
            raise OcrError("Falta GEMINI_API_KEY en Ajustes o en el entorno.")
        model = settings.gemini_model.strip() or "gemini-2.5-flash"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": OCR_PROMPT},
                        {"inline_data": {"mime_type": "image/png", "data": img_b64}},
                    ]
                }
            ]
        }
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(url, params={"key": api_key}, json=payload)
        if resp.status_code >= 400:
            raise OcrError(f"Gemini devolvió HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        candidates = data.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        text = "".join(p.get("text", "") for p in parts).strip()
        if not text:
            raise OcrError("Gemini no devolvió texto transcrito.")
        return text, f"gemini:{model}"

    if provider == "ollama":
        base = settings.ollama_url.rstrip("/")
        model = settings.ollama_model.strip() or "qwen2.5vl:7b"
        url = f"{base}/api/chat"
        payload = {
            "model": model,
            "stream": False,
            "messages": [
                {
                    "role": "user",
                    "content": OCR_PROMPT,
                    "images": [img_b64],
                }
            ],
        }
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(url, json=payload)
        if resp.status_code >= 400:
            raise OcrError(f"Ollama devolvió HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        text = ((data.get("message") or {}).get("content") or "").strip()
        if not text:
            raise OcrError("Ollama no devolvió texto transcrito.")
        return text, f"ollama:{model}"

    raise OcrError(f"Proveedor OCR no soportado: {provider}")
