import asyncio
import base64
import io
import json
from pathlib import Path

from mcp.types import ImageContent, TextContent
from PIL import Image

from huion_books.cli import build_parser
from huion_books.config import Settings
from huion_books.mcp_server import create_mcp_server
from huion_books.store import BookStore


def _make_raw_page(page_idx: int, x_offset: int) -> dict:
    return {
        "page": page_idx,
        "max_x": 1000.0,
        "max_y": 1400.0,
        "max_press": 8191.0,
        "strokes": [
            [
                {"x": 100 + x_offset, "y": 100, "press": 4500, "pen_down": True},
                {"x": 300 + x_offset, "y": 240, "press": 6000, "pen_down": True},
            ]
        ],
    }


def _call_blocks(mcp, name: str, args: dict | None = None) -> list:
    result = asyncio.run(mcp.call_tool(name, args or {}))
    if hasattr(result, "content"):
        return list(result.content)
    if isinstance(result, tuple):
        return list(result[0])
    return list(result)


def _call_json(mcp, name: str, args: dict | None = None) -> dict:
    result = asyncio.run(mcp.call_tool(name, args or {}))
    if hasattr(result, "structured_content") and isinstance(result.structured_content, dict):
        if "result" not in result.structured_content:
            return result.structured_content
    content = list(result.content) if hasattr(result, "content") else (list(result[0]) if isinstance(result, tuple) else list(result))
    text_blocks = [b for b in content if isinstance(b, TextContent)]
    assert text_blocks, f"No TextContent returned for tool {name}: {result!r}"
    return json.loads(text_blocks[0].text)


def test_mcp_list_search_get_and_update_notes(tmp_path: Path, monkeypatch):
    settings = Settings(
        obsidian_root=str(tmp_path / "obsidian" / "Cuadernos"),
        data_dir=str(tmp_path / "data"),
        ocr_provider="gemini",
    )
    store = BookStore(settings)
    book = store.create_book("Arquitectura")

    p1, _ = store.ingest_page_with_status(_make_raw_page(0, 0), source="ble", device_page_index=0, captured_at="2026-12-30T10:00:00+00:00")
    p1 = store.file_page_to_book(p1["id"], book["id"], title="Gateway 100%_ok", tags=["arch", "api"])
    store.update_page(p1["id"], ocr_text="API Gateway -> Auth Service", ocr_provider="gemini:test", notes="Nota inicial")

    p2, _ = store.ingest_page_with_status(_make_raw_page(1, 50), source="ble", device_page_index=1, captured_at="2026-12-30T11:00:00+00:00")
    p2 = store.file_page_to_book(p2["id"], book["id"], title="Event Bus", tags=["kafka"])

    p_inbox, _ = store.ingest_page_with_status(_make_raw_page(2, 100), source="ble", device_page_index=2, captured_at="2026-12-30T09:00:00+00:00")

    mcp = create_mcp_server(settings_loader=lambda: settings)

    # 1. list_books
    books_res = _call_json(mcp, "list_books")
    assert books_res["inbox_count"] == 1
    assert len(books_res["books"]) == 1
    assert books_res["books"][0]["name"] == "Arquitectura"

    # 2. list_pages (inbox, by name, by slug, unknown book)
    inbox_res = _call_json(mcp, "list_pages", {"inbox_only": True})
    assert inbox_res["count"] == 1
    assert inbox_res["pages"][0]["id"] == p_inbox["id"]

    arch_res = _call_json(mcp, "list_pages", {"book": "arquitectura"})
    assert arch_res["ok"] is True
    assert arch_res["count"] == 2

    missing_res = _call_json(mcp, "list_pages", {"book": "no-existe"})
    assert missing_res["ok"] is False
    assert "Arquitectura" in missing_res["available_books"]

    # 3. search_pages with LIKE wildcards escaped literally
    srch = _call_json(mcp, "search_pages", {"query": "100%_ok"})
    assert srch["count"] == 1
    assert srch["pages"][0]["id"] == p1["id"]

    srch_none = _call_json(mcp, "search_pages", {"query": "100X_ok"})
    assert srch_none["count"] == 0

    # 4. get_page(latest=True, book="Arquitectura") returns p2 WITH valid PNG ImageContent
    blocks = _call_blocks(mcp, "get_page", {"book": "Arquitectura", "latest": True, "include_image": True})
    text_blocks = [b for b in blocks if isinstance(b, TextContent)]
    img_blocks = [b for b in blocks if isinstance(b, ImageContent)]
    assert len(text_blocks) == 1
    assert f"ID #{p2['id']}" in text_blocks[0].text
    assert len(img_blocks) == 1
    assert img_blocks[0].mime_type == "image/png"
    raw_png = base64.b64decode(img_blocks[0].data)
    with Image.open(io.BytesIO(raw_png)) as im:
        assert im.format == "PNG"
        assert im.size[0] > 0 and im.size[1] > 0

    # include_image=False omits ImageContent
    blocks_no_img = _call_blocks(mcp, "get_page", {"page_id": p1["id"], "include_image": False})
    assert all(isinstance(b, TextContent) for b in blocks_no_img)
    assert "API Gateway -> Auth Service" in blocks_no_img[0].text

    # 5. transcribe_page cached vs force=True
    calls = 0

    async def fake_transcribe(_path, _settings):
        nonlocal calls
        calls += 1
        return "Transcripción nueva", "gemini:mock"

    monkeypatch.setattr("huion_books.mcp_server.transcribe_image", fake_transcribe)

    cached = _call_json(mcp, "transcribe_page", {"page_id": p1["id"], "force": False})
    assert cached["ok"] is True and cached["cached"] is True and calls == 0

    forced = _call_json(mcp, "transcribe_page", {"page_id": p1["id"], "force": True})
    assert forced["ok"] is True and forced["cached"] is False and calls == 1
    assert forced["ocr_text"] == "Transcripción nueva"

    # 6. update_page_notes with append_notes preserves existing notes & updates Obsidian .md
    upd = _call_json(
        mcp,
        "update_page_notes",
        {"page_id": p1["id"], "append_notes": "## Especificación\nUsar JWT + mTLS"},
    )
    assert upd["ok"] is True
    assert "Nota inicial" in upd["notes"]
    assert "Usar JWT + mTLS" in upd["notes"]
    md_text = Path(upd["page"]["md_path"]).read_text(encoding="utf-8")
    assert "Nota inicial" in md_text and "Usar JWT + mTLS" in md_text


def test_cli_parser_mcp():
    parser = build_parser()
    a1 = parser.parse_args(["mcp"])
    assert a1.cmd == "mcp" and a1.transport == "stdio" and a1.port == 8766

    a2 = parser.parse_args(["mcp", "--transport", "streamable-http", "--port", "9100"])
    assert a2.cmd == "mcp" and a2.transport == "streamable-http" and a2.port == 9100
