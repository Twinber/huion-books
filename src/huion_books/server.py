"""FastAPI backend for Huion Books local web studio."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from huion_books import __version__
from huion_books.ble.sync_service import clear_pages_on_device, pull_pages_from_device
from huion_books.ble.transport import get_tablet_status
from huion_books.config import (
    PaperStyle,
    Settings,
    SettingsUpdate,
    apply_settings_update,
    load_settings,
    save_settings,
)
from huion_books.doctor import run_doctor
from huion_books.drive_sync import rclone_status, sync_to_drive
from huion_books.ocr import OcrError, list_gemini_models, list_ollama_models, transcribe_image
from huion_books.store import BookStore

log = logging.getLogger("huion_books.server")
STATIC_DIR = Path(__file__).parent / "static"


class BookCreate(BaseModel):
    name: str
    description: str = ""
    paper_style: PaperStyle | None = None
    color: str = "#3f51b5"


class BookUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    paper_style: PaperStyle | None = None
    color: str | None = None


class ReorderRequest(BaseModel):
    page_ids: list[int] = Field(default_factory=list)


class FilePageRequest(BaseModel):
    book_id: int
    title: str | None = None
    tags: list[str] | None = None


class PageUpdate(BaseModel):
    title: str | None = None
    tags: list[str] | None = None
    ocr_text: str | None = None
    notes: str | None = None
    book_id: int | None = None
    unfile: bool = False


class ImportDirRequest(BaseModel):
    path: str


class ClearDeviceRequest(BaseModel):
    page_indices: list[int] | None = None
    confirm: bool = False


class GeminiModelsRequest(BaseModel):
    api_key: str | None = None


def create_app(initial_settings: Settings | None = None, config_path: Path | None = None) -> FastAPI:
    app = FastAPI(title="Huion Books", version=__version__)
    state: dict[str, Any] = {
        "settings": initial_settings or load_settings(config_path),
        "config_path": config_path,
    }

    def get_settings() -> Settings:
        return state["settings"]

    def get_store() -> BookStore:
        return BookStore(get_settings())

    def _maybe_auto_sync_drive() -> dict | None:
        s = get_settings()
        if s.rclone_auto_sync:
            return sync_to_drive(s)
        return None

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "version": __version__}

    @app.get("/api/doctor")
    def doctor() -> dict:
        return run_doctor(get_settings())

    @app.get("/api/tablet/status")
    async def tablet_status() -> dict:
        return await get_tablet_status(get_settings().tablet_mac)

    @app.get("/api/ocr/ollama-models")
    async def ollama_models(url: str | None = None) -> dict:
        target_url = (url or "").strip() or get_settings().ollama_url
        return await list_ollama_models(target_url)

    @app.post("/api/ocr/gemini-models")
    async def gemini_models(payload: GeminiModelsRequest | None = None) -> dict:
        provided = (payload.api_key or "").strip() if payload else ""
        key = provided or get_settings().effective_gemini_key()
        return await list_gemini_models(key)

    @app.get("/api/settings")
    def read_settings() -> dict:
        return get_settings().public_dict()

    @app.put("/api/settings")
    def update_settings(payload: SettingsUpdate) -> dict:
        prev = get_settings()
        updated = apply_settings_update(prev, payload)
        save_settings(updated, state["config_path"])
        state["settings"] = updated
        if prev.ink_thickness != updated.ink_thickness:
            get_store().rerender_all_pages()
            _maybe_auto_sync_drive()
        return updated.public_dict()

    # ─── Sync & Import ───────────────────────────────────────────────────────

    @app.post("/api/sync/ble")
    async def sync_ble() -> dict:
        s = get_settings()
        store = get_store()
        try:
            result = await pull_pages_from_device(mac=s.tablet_mac, pin=s.tablet_pin)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        imported: list[dict] = []
        updated: list[dict] = []
        skipped = 0
        for page in result.pages:
            rec, status = store.ingest_page_with_status(
                page.to_dict(),
                source="ble",
                device_page_index=page.index,
            )
            if status == "created":
                imported.append(rec)
            elif status == "updated":
                updated.append(rec)
            else:
                skipped += 1
        drive = _maybe_auto_sync_drive() if any(p["book_id"] is not None for p in updated) else None
        return {
            "ok": True,
            "mac": result.mac,
            "found_on_device": len(result.pages),
            "imported_count": len(imported),
            "updated_count": len(updated),
            "skipped_duplicates": skipped,
            "incomplete_indices": result.incomplete_indices,
            "pages": imported + updated,
            "pending_clear": store.pending_clearable_device_pages(),
            "drive_sync": drive,
        }

    @app.post("/api/sync/import")
    async def import_json_files(files: list[UploadFile] = File(...)) -> dict:
        store = get_store()
        imported: list[dict] = []
        updated: list[dict] = []
        skipped = 0
        for up in files:
            raw_bytes = await up.read()
            try:
                data = json.loads(raw_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise HTTPException(status_code=400, detail=f"JSON inválido en {up.filename}: {exc}") from exc
            if not isinstance(data, dict) or "strokes" not in data:
                raise HTTPException(status_code=400, detail=f"Formato de trazos inválido en {up.filename}")
            idx = data.get("page") if isinstance(data.get("page"), int) else None
            rec, status = store.ingest_page_with_status(data, source="import", device_page_index=idx)
            if status == "created":
                imported.append(rec)
            elif status == "updated":
                updated.append(rec)
            else:
                skipped += 1
        drive = _maybe_auto_sync_drive() if any(p["book_id"] is not None for p in updated) else None
        return {
            "ok": True,
            "imported_count": len(imported),
            "updated_count": len(updated),
            "skipped_duplicates": skipped,
            "pages": imported + updated,
            "drive_sync": drive,
        }

    @app.post("/api/sync/import-dir")
    def import_from_dir(payload: ImportDirRequest) -> dict:
        target = Path(payload.path).expanduser()
        if not target.is_dir():
            raise HTTPException(status_code=404, detail=f"Carpeta no encontrada: {target}")
        store = get_store()
        imported: list[dict] = []
        updated: list[dict] = []
        skipped = 0
        for jp in sorted(target.glob("*.json")):
            data = json.loads(jp.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or "strokes" not in data:
                continue
            idx = data.get("page") if isinstance(data.get("page"), int) else None
            rec, status = store.ingest_page_with_status(data, source="import", device_page_index=idx)
            if status == "created":
                imported.append(rec)
            elif status == "updated":
                updated.append(rec)
            else:
                skipped += 1
        drive = _maybe_auto_sync_drive() if any(p["book_id"] is not None for p in updated) else None
        return {
            "ok": True,
            "imported_count": len(imported),
            "updated_count": len(updated),
            "skipped_duplicates": skipped,
            "pages": imported + updated,
            "drive_sync": drive,
        }

    @app.get("/api/sync/pending-clear")
    def pending_clear() -> dict:
        pages = get_store().pending_clearable_device_pages()
        indices = sorted({int(p["device_page_index"]) for p in pages})
        return {"count": len(indices), "page_indices": indices, "pages": pages}

    @app.post("/api/sync/clear-device")
    async def clear_device(payload: ClearDeviceRequest) -> dict:
        if not payload.confirm:
            raise HTTPException(status_code=400, detail="Debes confirmar explícitamente la limpieza de la X10.")
        store = get_store()
        clearable = store.pending_clearable_device_pages()
        allowed_indices = {int(p["device_page_index"]) for p in clearable}
        if not allowed_indices:
            return {"ok": True, "deleted": [], "cache_cleared": False, "message": "No hay páginas archivadas pendientes."}
        requested = sorted(allowed_indices if payload.page_indices is None else allowed_indices.intersection(payload.page_indices))
        if not requested:
            raise HTTPException(
                status_code=400,
                detail="Solo se pueden borrar páginas ya archivadas y verificadas en un Book de Obsidian.",
            )
        s = get_settings()
        try:
            res = await clear_pages_on_device(
                requested,
                mac=s.tablet_mac,
                pin=s.tablet_pin,
                clear_cache_after=(set(requested) == allowed_indices),
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        store.mark_device_pages_cleared(res.deleted)
        return {
            "ok": True,
            "requested": res.requested,
            "deleted": res.deleted,
            "cache_cleared": res.cache_cleared,
        }

    # ─── Inbox & Books ───────────────────────────────────────────────────────

    @app.get("/api/inbox")
    def get_inbox() -> dict:
        store = get_store()
        pages = store.list_inbox()
        clearable = store.pending_clearable_device_pages()
        return {
            "pages": pages,
            "count": len(pages),
            "pending_clear_indices": sorted({int(p["device_page_index"]) for p in clearable}),
        }

    @app.get("/api/books")
    def list_books() -> dict:
        return {"books": get_store().list_books()}

    @app.post("/api/books", status_code=201)
    def create_book(payload: BookCreate) -> dict:
        try:
            book = get_store().create_book(
                name=payload.name,
                description=payload.description,
                paper_style=payload.paper_style,
                color=payload.color,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return book

    @app.get("/api/books/{book_id}")
    def get_book(book_id: int) -> dict:
        store = get_store()
        book = store.get_book(book_id)
        if not book:
            raise HTTPException(status_code=404, detail="Book no encontrado")
        return {"book": book, "pages": store.list_book_pages(book_id)}

    @app.patch("/api/books/{book_id}")
    def update_book(book_id: int, payload: BookUpdate) -> dict:
        try:
            return get_store().update_book(
                book_id,
                name=payload.name,
                description=payload.description,
                paper_style=payload.paper_style,
                color=payload.color,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Book no encontrado") from exc

    @app.delete("/api/books/{book_id}")
    def delete_book(book_id: int, delete_pages: bool = False) -> dict:
        try:
            get_store().delete_book(book_id, delete_pages=delete_pages)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Book no encontrado") from exc
        return {"ok": True}

    @app.post("/api/books/{book_id}/reorder")
    def reorder_book(book_id: int, payload: ReorderRequest) -> dict:
        store = get_store()
        if not store.get_book(book_id):
            raise HTTPException(status_code=404, detail="Book no encontrado")
        pages = store.reorder_book_pages(book_id, payload.page_ids)
        drive = _maybe_auto_sync_drive()
        return {"pages": pages, "drive_sync": drive}

    @app.get("/api/books/{book_id}/pdf")
    def get_book_pdf(book_id: int):
        book = get_store().get_book(book_id)
        if not book:
            raise HTTPException(status_code=404, detail="Book no encontrado")
        pdf = book.get("pdf_path")
        if not pdf or not Path(pdf).is_file():
            raise HTTPException(status_code=404, detail="Este book aún no tiene PDF generado.")
        return FileResponse(pdf, media_type="application/pdf", filename=f"{book['slug']}.pdf")

    # ─── Pages ───────────────────────────────────────────────────────────────

    @app.get("/api/pages/{page_id}")
    def get_page(page_id: int) -> dict:
        page = get_store().get_page(page_id)
        if not page:
            raise HTTPException(status_code=404, detail="Página no encontrada")
        return page

    @app.patch("/api/pages/{page_id}")
    def update_page(page_id: int, payload: PageUpdate) -> dict:
        store = get_store()
        try:
            if payload.unfile:
                store.unfile_page(page_id)
            page = store.update_page(
                page_id,
                title=payload.title,
                tags=payload.tags,
                ocr_text=payload.ocr_text,
                notes=payload.notes,
                book_id=None if payload.unfile else payload.book_id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        drive = _maybe_auto_sync_drive() if page["book_id"] is not None else None
        return {"page": page, "drive_sync": drive}

    @app.post("/api/pages/{page_id}/unfile")
    def unfile_page(page_id: int) -> dict:
        try:
            page = get_store().unfile_page(page_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        drive = _maybe_auto_sync_drive()
        return {"page": page, "drive_sync": drive}

    @app.post("/api/pages/{page_id}/file")
    def file_page(page_id: int, payload: FilePageRequest) -> dict:
        try:
            page = get_store().file_page_to_book(
                page_id,
                book_id=payload.book_id,
                title=payload.title,
                tags=payload.tags,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        drive = _maybe_auto_sync_drive()
        return {"page": page, "drive_sync": drive}

    @app.post("/api/pages/{page_id}/ocr")
    async def run_page_ocr(page_id: int) -> dict:
        store = get_store()
        page = store.get_page(page_id)
        if not page:
            raise HTTPException(status_code=404, detail="Página no encontrada")
        try:
            text, provider_label = await transcribe_image(Path(page["png_path"]), get_settings())
        except OcrError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        updated = store.update_page(page_id, ocr_text=text, ocr_provider=provider_label)
        drive = _maybe_auto_sync_drive() if updated["book_id"] is not None else None
        return {"page": updated, "ocr_text": text, "ocr_provider": provider_label, "drive_sync": drive}

    @app.delete("/api/pages/{page_id}")
    def delete_page(page_id: int) -> dict:
        try:
            get_store().delete_page(page_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Página no encontrada") from exc
        return {"ok": True}

    @app.get("/api/pages/{page_id}/svg")
    def page_svg(page_id: int):
        page = get_store().get_page(page_id)
        if not page or not Path(page["svg_path"]).is_file():
            raise HTTPException(status_code=404, detail="SVG no encontrado")
        return FileResponse(page["svg_path"], media_type="image/svg+xml")

    @app.get("/api/pages/{page_id}/png")
    def page_png(page_id: int):
        page = get_store().get_page(page_id)
        if not page or not Path(page["png_path"]).is_file():
            raise HTTPException(status_code=404, detail="PNG no encontrado")
        return FileResponse(page["png_path"], media_type="image/png")

    # ─── Drive (rclone) ──────────────────────────────────────────────────────

    @app.get("/api/drive/status")
    def drive_status() -> dict:
        return rclone_status(get_settings())

    @app.post("/api/drive/sync")
    def drive_sync() -> dict:
        res = sync_to_drive(get_settings())
        if not res["ok"]:
            return JSONResponse(status_code=400, content=res)
        return res

    # ─── Static Web UI ───────────────────────────────────────────────────────

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    @app.get("/huion-books")
    @app.get("/huion-books/")
    def index():
        index_file = STATIC_DIR / "index.html"
        if not index_file.is_file():
            return JSONResponse({"ok": True, "message": "Huion Books API"})
        return FileResponse(index_file, media_type="text/html; charset=utf-8")

    return app


app = create_app()
