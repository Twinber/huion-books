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


async def list_ollama_models(ollama_url: str, timeout: float = 3.0) -> dict:
    """Query Ollama `/api/tags` and return available local/remote models."""
    base = ollama_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(f"{base}/api/tags")
        if resp.status_code >= 400:
            return {
                "ok": False,
                "url": base,
                "models": [],
                "error": f"Ollama devolvió HTTP {resp.status_code}",
            }
        data = resp.json()
    except Exception as exc:
        return {
            "ok": False,
            "url": base,
            "models": [],
            "error": str(exc),
        }

    models: list[dict] = []
    for item in data.get("models") or []:
        name = item.get("name") or item.get("model") or ""
        if not name:
            continue
        size_bytes = int(item.get("size") or 0)
        details = item.get("details") or {}
        models.append(
            {
                "name": name,
                "size_bytes": size_bytes,
                "size_gb": round(size_bytes / (1024 ** 3), 2) if size_bytes else 0.0,
                "family": details.get("family") or "",
                "parameter_size": details.get("parameter_size") or "",
            }
        )
    models.sort(key=lambda m: m["name"])
    return {"ok": True, "url": base, "models": models, "error": None}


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
        model = settings.ollama_model.strip() or "qwen3-vl:4b"
        url = f"{base}/api/chat"
        payload = {
            "model": model,
            "stream": False,
            "think": False,
            "messages": [
                {
                    "role": "user",
                    "content": OCR_PROMPT,
                    "images": [img_b64],
                }
            ],
        }
        async with httpx.AsyncClient(timeout=300.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code == 400 and "think" in resp.text.lower():
                fallback_payload = dict(payload)
                fallback_payload.pop("think", None)
                resp = await client.post(url, json=fallback_payload)
        if resp.status_code >= 400:
            raise OcrError(f"Ollama devolvió HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        text = ((data.get("message") or {}).get("content") or "").strip()
        if not text:
            raise OcrError("Ollama no devolvió texto transcrito.")
        return text, f"ollama:{model}"

    raise OcrError(f"Proveedor OCR no soportado: {provider}")
