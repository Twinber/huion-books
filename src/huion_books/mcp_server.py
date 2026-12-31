"""Multimodal MCP server for Huion Books (stdio & streamable-http).

Lets any AI agent browse notebooks, search transcribed notes, inspect the actual
hand-drawn page PNG image (so sketches and architecture diagrams are readable
directly), trigger OCR, and append developed notes back into Obsidian.
"""
from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Callable, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ImageContent, TextContent
from PIL import Image

from huion_books.config import Settings, load_settings
from huion_books.drive_sync import sync_to_drive
from huion_books.ocr import OcrError, transcribe_image
from huion_books.store import BookStore

DEFAULT_MCP_HOST = "127.0.0.1"
DEFAULT_MCP_PORT = 8766


def _preview(text: str, max_len: int = 180) -> str:
    compact = " ".join((text or "").split())
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 1].rstrip() + "…"


def _page_summary(page: dict) -> dict:
    ocr = page.get("ocr_text") or ""
    notes = page.get("notes") or ""
    return {
        "id": page["id"],
        "title": page["title"],
        "book_id": page["book_id"],
        "book_name": page["book_name"],
        "position": page["position"],
        "tags": page["tags"],
        "strokes_count": page["strokes_count"],
        "captured_at": page["captured_at"],
        "updated_at": page["updated_at"],
        "has_ocr": bool(ocr.strip()),
        "ocr_preview": _preview(ocr),
        "notes_preview": _preview(notes),
        "png_path": page["png_path"],
        "md_path": page["md_path"],
    }


def _encode_png_base64(png_path: Path, max_image_px: int = 1400) -> str:
    cap = max(256, min(3200, int(max_image_px)))
    with Image.open(png_path) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        if max(w, h) > cap:
            ratio = cap / float(max(w, h))
            rgb = rgb.resize((max(1, int(round(w * ratio))), max(1, int(round(h * ratio)))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _format_page_text(page: dict) -> str:
    tags = ", ".join(page["tags"]) if page["tags"] else "(sin etiquetas)"
    book_label = f"{page['book_name']} (pos #{page['position']})" if page["book_name"] else "Bandeja de entrada"
    ocr = (page.get("ocr_text") or "").strip() or "_Sin transcripción OCR todavía._"
    notes = (page.get("notes") or "").strip() or "_Sin notas todavía._"
    return "\n".join(
        [
            f"# {page['title']} (ID #{page['id']})",
            "",
            f"- **Cuaderno:** {book_label}",
            f"- **Etiquetas:** {tags}",
            f"- **Trazos / Puntos:** {page['strokes_count']} / {page['points_count']}",
            f"- **Capturada:** {page['captured_at']}",
            f"- **Actualizada:** {page['updated_at']}",
            f"- **PNG:** `{page['png_path']}`",
            f"- **SVG:** `{page['svg_path']}`",
            f"- **Markdown Obsidian:** `{page['md_path'] or 'no archivada aún'}`",
            f"- **Proveedor OCR:** {page.get('ocr_provider') or 'ninguno'}",
            "",
            "## Transcripción OCR",
            ocr,
            "",
            "## Notas",
            notes,
        ]
    )


def create_mcp_server(settings_loader: Callable[[], Settings] = load_settings) -> MCPServer:
    """Build an MCPServer bound to `settings_loader` (injectable for tests)."""
    mcp = MCPServer(
        "huion-books",
        instructions=(
            "Acceso de lectura y anotación a los cuadernos manuscritos de HUION Note X10 "
            "gestionados por Huion Books (Obsidian local). Usa get_page(include_image=True) "
            "para inspeccionar directamente dibujos, esquemas y diagramas manuscritos."
        ),
    )

    def _ctx() -> tuple[Settings, BookStore]:
        settings = settings_loader()
        return settings, BookStore(settings)

    def _available_books_hint(store: BookStore) -> list[str]:
        return [b["name"] for b in store.list_books()]

    @mcp.tool()
    def list_books() -> dict:
        """Lista todos los cuadernos (books), el número de páginas y cuántas hay en Bandeja."""
        settings, store = _ctx()
        books = [
            {
                "id": b["id"],
                "name": b["name"],
                "slug": b["slug"],
                "description": b["description"],
                "page_count": b["page_count"],
                "obsidian_dir": b["obsidian_dir"],
            }
            for b in store.list_books()
        ]
        return {
            "books": books,
            "inbox_count": len(store.list_inbox()),
            "obsidian_root": str(settings.obsidian_path()),
        }

    @mcp.tool()
    def list_pages(book: str | None = None, inbox_only: bool = False, limit: int = 20) -> dict:
        """Lista páginas recientes, de la bandeja o de un cuaderno concreto (por ID, nombre o slug)."""
        _, store = _ctx()
        book_id: int | None = None
        resolved_book: str | None = None
        if book is not None and book.strip():
            found = store.resolve_book(book)
            if not found:
                return {
                    "ok": False,
                    "error": f"Cuaderno no encontrado: '{book}'",
                    "available_books": _available_books_hint(store),
                    "pages": [],
                }
            book_id = int(found["id"])
            resolved_book = found["name"]
        pages = store.list_recent_pages(book_id=book_id, inbox_only=inbox_only, limit=limit)
        return {
            "ok": True,
            "book": resolved_book,
            "inbox_only": inbox_only,
            "count": len(pages),
            "pages": [_page_summary(p) for p in pages],
        }

    @mcp.tool()
    def search_pages(query: str, book: str | None = None, limit: int = 10) -> dict:
        """Busca texto en título, transcripción OCR, notas, etiquetas y nombre de cuaderno."""
        _, store = _ctx()
        book_id: int | None = None
        resolved_book: str | None = None
        if book is not None and book.strip():
            found = store.resolve_book(book)
            if not found:
                return {
                    "ok": False,
                    "error": f"Cuaderno no encontrado: '{book}'",
                    "available_books": _available_books_hint(store),
                    "pages": [],
                }
            book_id = int(found["id"])
            resolved_book = found["name"]
        pages = store.search_pages(query, book_id=book_id, limit=limit)
        return {
            "ok": True,
            "query": query,
            "book": resolved_book,
            "count": len(pages),
            "pages": [_page_summary(p) for p in pages],
        }

    @mcp.tool()
    def get_page(
        page_id: int | None = None,
        latest: bool = False,
        book: str | None = None,
        include_image: bool = True,
        max_image_px: int = 1400,
    ) -> list[TextContent | ImageContent]:
        """Obtiene metadatos, OCR, notas y (por defecto) la imagen PNG manuscrita de una página."""
        _, store = _ctx()
        page: dict | None = None
        if page_id is not None:
            page = store.get_page(int(page_id))
            if not page:
                return [TextContent(type="text", text=f"No existe ninguna página con ID #{page_id}.")]
        else:
            _ = latest
            book_id: int | None = None
            if book is not None and book.strip():
                found = store.resolve_book(book)
                if not found:
                    avail = ", ".join(_available_books_hint(store)) or "(ninguno)"
                    return [TextContent(type="text", text=f"Cuaderno no encontrado: '{book}'. Disponibles: {avail}.")]
                book_id = int(found["id"])
            recent = store.list_recent_pages(book_id=book_id, newest_first=True, limit=1)
            if not recent:
                scope = f" en el cuaderno '{book}'" if book else ""
                return [TextContent(type="text", text=f"No hay páginas registradas{scope}.")]
            page = recent[0]

        content: list[TextContent | ImageContent] = [TextContent(type="text", text=_format_page_text(page))]
        if include_image:
            png_path = Path(page["png_path"])
            if png_path.is_file():
                b64 = _encode_png_base64(png_path, max_image_px=max_image_px)
                content.append(ImageContent(type="image", data=b64, mime_type="image/png"))
            else:
                content.append(TextContent(type="text", text=f"(Aviso: no se encontró el PNG en {png_path}.)"))
        return content

    @mcp.tool()
    async def transcribe_page(page_id: int, force: bool = False) -> dict:
        """Ejecuta el OCR configurado sobre el PNG de una página y guarda el texto en Obsidian."""
        settings, store = _ctx()
        page = store.get_page(int(page_id))
        if not page:
            return {"ok": False, "error": f"No existe ninguna página con ID #{page_id}."}
        existing_ocr = (page.get("ocr_text") or "").strip()
        if existing_ocr and not force:
            return {
                "ok": True,
                "cached": True,
                "page_id": page["id"],
                "title": page["title"],
                "ocr_provider": page.get("ocr_provider") or "",
                "ocr_text": existing_ocr,
            }
        try:
            text, provider_label = await transcribe_image(Path(page["png_path"]), settings)
        except OcrError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:
            return {"ok": False, "error": f"Error ejecutando OCR: {exc}"}

        updated = store.update_page(page["id"], ocr_text=text, ocr_provider=provider_label)
        drive_res = (
            sync_to_drive(settings)
            if settings.rclone_auto_sync and updated["book_id"] is not None
            else None
        )
        return {
            "ok": True,
            "cached": False,
            "page_id": updated["id"],
            "title": updated["title"],
            "ocr_provider": provider_label,
            "ocr_text": text,
            "md_path": updated["md_path"],
            "drive_synced": bool(drive_res and drive_res.get("ok")) if drive_res is not None else None,
        }

    @mcp.tool()
    def update_page_notes(
        page_id: int,
        notes: str | None = None,
        append_notes: str | None = None,
        title: str | None = None,
        tags: list[str] | None = None,
    ) -> dict:
        """Actualiza de forma no destructiva notas (reemplazar o añadir), título o etiquetas de una página."""
        settings, store = _ctx()
        page = store.get_page(int(page_id))
        if not page:
            return {"ok": False, "error": f"No existe ninguna página con ID #{page_id}."}

        if notes is None and append_notes is None and title is None and tags is None:
            return {"ok": False, "error": "Indica al menos uno de: notes, append_notes, title o tags."}

        final_notes: str | None = notes
        if append_notes is not None and append_notes.strip():
            base = (notes if notes is not None else (page.get("notes") or "")).strip()
            addition = append_notes.strip()
            final_notes = f"{base}\n\n{addition}" if base else addition

        updated = store.update_page(
            page["id"],
            title=title,
            tags=tags,
            notes=final_notes,
        )
        drive_res = (
            sync_to_drive(settings)
            if settings.rclone_auto_sync and updated["book_id"] is not None
            else None
        )
        return {
            "ok": True,
            "page": _page_summary(updated),
            "notes": updated["notes"],
            "drive_synced": bool(drive_res and drive_res.get("ok")) if drive_res is not None else None,
        }

    return mcp


def run_mcp(
    transport: Literal["stdio", "streamable-http"] = "stdio",
    host: str = DEFAULT_MCP_HOST,
    port: int = DEFAULT_MCP_PORT,
) -> int:
    mcp = create_mcp_server()
    if transport == "streamable-http":
        mcp.run(transport="streamable-http", host=host, port=port)
    else:
        mcp.run(transport="stdio")
    return 0
