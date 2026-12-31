"""SQLite WAL store and Obsidian Markdown/assets writer for Huion Books."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Literal

from huion_books.config import PaperStyle, Settings
from huion_books.render import count_points, render_book_pdf, render_png, render_svg

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(text: str, fallback: str = "nota") -> str:
    norm = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    slug = _SLUG_RE.sub("-", norm).strip("-")
    return slug[:64] or fallback


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def compute_content_sha256(page_data: dict) -> str:
    canonical = json.dumps(
        {
            "max_x": page_data.get("max_x"),
            "max_y": page_data.get("max_y"),
            "max_press": page_data.get("max_press"),
            "strokes": page_data.get("strokes") or [],
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class BookStore:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.db_path = settings.db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        settings.inbox_dir().mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS books (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    slug TEXT NOT NULL UNIQUE,
                    description TEXT NOT NULL DEFAULT '',
                    paper_style TEXT NOT NULL DEFAULT 'dotted',
                    color TEXT NOT NULL DEFAULT '#3f51b5',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS pages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content_sha256 TEXT NOT NULL UNIQUE,
                    source TEXT NOT NULL DEFAULT 'ble',
                    device_page_index INTEGER,
                    book_id INTEGER REFERENCES books(id) ON DELETE SET NULL,
                    position INTEGER,
                    title TEXT NOT NULL DEFAULT '',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    ocr_text TEXT NOT NULL DEFAULT '',
                    ocr_provider TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    strokes_count INTEGER NOT NULL DEFAULT 0,
                    points_count INTEGER NOT NULL DEFAULT 0,
                    json_path TEXT NOT NULL,
                    svg_path TEXT NOT NULL,
                    png_path TEXT NOT NULL,
                    md_path TEXT,
                    cleared_from_device INTEGER NOT NULL DEFAULT 0,
                    captured_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def _row_to_book(self, row: sqlite3.Row, page_count: int = 0) -> dict:
        obsidian_dir = self.settings.obsidian_path() / row["slug"]
        pdf_path = obsidian_dir / f"{row['slug']}.pdf"
        return {
            "id": row["id"],
            "name": row["name"],
            "slug": row["slug"],
            "description": row["description"],
            "paper_style": row["paper_style"],
            "color": row["color"],
            "page_count": page_count,
            "obsidian_dir": str(obsidian_dir),
            "has_pdf": pdf_path.is_file(),
            "pdf_path": str(pdf_path) if pdf_path.is_file() else None,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _row_to_page(self, row: sqlite3.Row, book_name: str | None = None, book_slug: str | None = None) -> dict:
        return {
            "id": row["id"],
            "content_sha256": row["content_sha256"],
            "source": row["source"],
            "device_page_index": row["device_page_index"],
            "book_id": row["book_id"],
            "book_name": book_name,
            "book_slug": book_slug,
            "position": row["position"],
            "title": row["title"],
            "tags": json.loads(row["tags_json"] or "[]"),
            "ocr_text": row["ocr_text"],
            "ocr_provider": row["ocr_provider"],
            "notes": row["notes"],
            "strokes_count": row["strokes_count"],
            "points_count": row["points_count"],
            "json_path": row["json_path"],
            "svg_path": row["svg_path"],
            "png_path": row["png_path"],
            "md_path": row["md_path"],
            "cleared_from_device": bool(row["cleared_from_device"]),
            "captured_at": row["captured_at"],
            "updated_at": row["updated_at"],
            "svg_url": f"/api/pages/{row['id']}/svg",
            "png_url": f"/api/pages/{row['id']}/png",
        }

    # ─── Books ───────────────────────────────────────────────────────────────

    def list_books(self) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT b.*, COUNT(p.id) AS page_count
                FROM books b
                LEFT JOIN pages p ON p.book_id = b.id
                GROUP BY b.id
                ORDER BY b.updated_at DESC, b.id DESC
                """
            ).fetchall()
        return [self._row_to_book(r, page_count=r["page_count"]) for r in rows]

    def get_book(self, book_id: int) -> dict | None:
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT b.*, COUNT(p.id) AS page_count
                FROM books b
                LEFT JOIN pages p ON p.book_id = b.id
                WHERE b.id = ?
                GROUP BY b.id
                """,
                (book_id,),
            ).fetchone()
        return self._row_to_book(row, page_count=row["page_count"]) if row else None

    def resolve_book(self, book_ref: int | str) -> dict | None:
        """Look up a book by numeric ID, slug, or name (case-insensitive)."""
        if isinstance(book_ref, int):
            return self.get_book(book_ref)
        ref = book_ref.strip()
        if not ref:
            return None
        if ref.isdigit():
            by_id = self.get_book(int(ref))
            if by_id:
                return by_id
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT b.*, COUNT(p.id) AS page_count
                FROM books b
                LEFT JOIN pages p ON p.book_id = b.id
                WHERE LOWER(b.slug) = LOWER(?) OR LOWER(b.name) = LOWER(?)
                GROUP BY b.id
                ORDER BY b.id DESC
                LIMIT 1
                """,
                (ref, ref),
            ).fetchone()
        return self._row_to_book(row, page_count=row["page_count"]) if row else None

    def create_book(
        self,
        name: str,
        description: str = "",
        paper_style: PaperStyle | None = None,
        color: str = "#3f51b5",
    ) -> dict:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("El nombre del book no puede estar vacío.")
        base_slug = slugify(clean_name, fallback="book")
        paper = paper_style or self.settings.default_paper
        now = utc_now_iso()
        with self._conn() as conn:
            slug = base_slug
            suffix = 2
            while conn.execute("SELECT 1 FROM books WHERE slug = ?", (slug,)).fetchone():
                slug = f"{base_slug}-{suffix}"
                suffix += 1
            cur = conn.execute(
                """
                INSERT INTO books (name, slug, description, paper_style, color, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (clean_name, slug, description.strip(), paper, color.strip() or "#3f51b5", now, now),
            )
            book_id = cur.lastrowid
        self._rebuild_book_artifacts(int(book_id))
        self._rebuild_obsidian_index()
        return self.get_book(int(book_id))  # type: ignore[return-value]

    def update_book(
        self,
        book_id: int,
        name: str | None = None,
        description: str | None = None,
        paper_style: PaperStyle | None = None,
        color: str | None = None,
    ) -> dict:
        current = self.get_book(book_id)
        if not current:
            raise KeyError(f"Book {book_id} not found")
        new_name = name.strip() if name is not None and name.strip() else current["name"]
        new_desc = description.strip() if description is not None else current["description"]
        new_paper = paper_style or current["paper_style"]
        new_color = color.strip() if color is not None and color.strip() else current["color"]
        paper_changed = new_paper != current["paper_style"]
        now = utc_now_iso()
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE books SET name = ?, description = ?, paper_style = ?, color = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_name, new_desc, new_paper, new_color, now, book_id),
            )
        if paper_changed:
            for p in self.list_book_pages(book_id):
                self._rerender_page_assets(p["id"], new_paper)
        self._rebuild_book_artifacts(book_id)
        self._rebuild_obsidian_index()
        return self.get_book(book_id)  # type: ignore[return-value]

    def delete_book(self, book_id: int, delete_pages: bool = False) -> None:
        book = self.get_book(book_id)
        if not book:
            raise KeyError(f"Book {book_id} not found")
        pages = self.list_book_pages(book_id)
        if delete_pages:
            for p in pages:
                self.delete_page(p["id"])
        else:
            for p in pages:
                self._move_page_to_inbox(p["id"])
        with self._conn() as conn:
            conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
        self._rebuild_obsidian_index()

    # ─── Pages ───────────────────────────────────────────────────────────────

    def ingest_page_with_status(
        self,
        page_data: dict,
        source: str = "ble",
        device_page_index: int | None = None,
        captured_at: str | None = None,
    ) -> tuple[dict, Literal["created", "updated", "duplicate"]]:
        """Store or incrementally update a raw JSON stroke page.

        Returns `(page_dict, status)` where `status` is:
        - `"duplicate"`: exact SHA-256 match, or older strict stroke-prefix snapshot.
        - `"updated"`: existing active page for the same `device_page_index` whose
          strokes are an exact prefix of `page_data["strokes"]` (user kept writing).
        - `"created"`: new page inserted into Inbox.
        """
        sha = compute_content_sha256(page_data)
        with self._conn() as conn:
            existing = conn.execute(
                """
                SELECT p.*, b.name AS book_name, b.slug AS book_slug
                FROM pages p
                LEFT JOIN books b ON b.id = p.book_id
                WHERE p.content_sha256 = ?
                """,
                (sha,),
            ).fetchone()
            if existing:
                if device_page_index is not None and existing["device_page_index"] is None:
                    conn.execute(
                        "UPDATE pages SET device_page_index = ?, cleared_from_device = 0 WHERE id = ?",
                        (device_page_index, existing["id"]),
                    )
                    existing = conn.execute(
                        """
                        SELECT p.*, b.name AS book_name, b.slug AS book_slug
                        FROM pages p
                        LEFT JOIN books b ON b.id = p.book_id
                        WHERE p.id = ?
                        """,
                        (existing["id"],),
                    ).fetchone()
                return self._row_to_page(existing, existing["book_name"], existing["book_slug"]), "duplicate"

        new_strokes = page_data.get("strokes") or []
        if new_strokes and device_page_index is not None:
            with self._conn() as conn:
                candidates = conn.execute(
                    """
                    SELECT id, book_id, json_path
                    FROM pages
                    WHERE device_page_index = ? AND cleared_from_device = 0
                    ORDER BY updated_at DESC, id DESC
                    """,
                    (device_page_index,),
                ).fetchall()
            for cand in candidates:
                jp = Path(cand["json_path"])
                if not jp.is_file():
                    continue
                try:
                    old_data = json.loads(jp.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                old_strokes = old_data.get("strokes") or []
                if not old_strokes:
                    continue
                if len(new_strokes) > len(old_strokes) and new_strokes[: len(old_strokes)] == old_strokes:
                    page_id = int(cand["id"])
                    book_id = cand["book_id"]
                    now = utc_now_iso()
                    jp.write_text(json.dumps(page_data, ensure_ascii=False), encoding="utf-8")
                    with self._conn() as conn:
                        conn.execute(
                            """
                            UPDATE pages
                            SET content_sha256 = ?, strokes_count = ?, points_count = ?, updated_at = ?
                            WHERE id = ?
                            """,
                            (sha, len(new_strokes), count_points(page_data), now, page_id),
                        )
                    if book_id is None:
                        self._rerender_page_assets(page_id, self.settings.default_paper)
                    else:
                        self._sync_page_to_obsidian(page_id)
                        self._rebuild_book_artifacts(int(book_id))
                        self._rebuild_obsidian_index()
                    return self.get_page(page_id), "updated"  # type: ignore[return-value]
                if len(old_strokes) > len(new_strokes) and old_strokes[: len(new_strokes)] == new_strokes:
                    return self.get_page(int(cand["id"])), "duplicate"  # type: ignore[return-value]

        now = captured_at or utc_now_iso()
        day = now[:10]
        stem = f"{day}-p{(device_page_index + 1) if device_page_index is not None else 0:02d}-{sha[:8]}"
        inbox = self.settings.inbox_dir()
        inbox.mkdir(parents=True, exist_ok=True)
        json_path = inbox / f"{stem}.json"
        svg_path = inbox / f"{stem}.svg"
        png_path = inbox / f"{stem}.png"

        json_path.write_text(json.dumps(page_data, ensure_ascii=False), encoding="utf-8")
        svg_path.write_text(
            render_svg(page_data, paper=self.settings.default_paper, ink=self.settings.ink_thickness),
            encoding="utf-8",
        )
        render_png(page_data, png_path, paper=self.settings.default_paper, ink=self.settings.ink_thickness)

        strokes_count = len(new_strokes)
        points_count = count_points(page_data)
        default_title = f"Página {(device_page_index + 1)}" if device_page_index is not None else f"Página {sha[:6]}"

        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO pages (
                    content_sha256, source, device_page_index, title,
                    strokes_count, points_count, json_path, svg_path, png_path,
                    captured_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sha,
                    source,
                    device_page_index,
                    default_title,
                    strokes_count,
                    points_count,
                    str(json_path),
                    str(svg_path),
                    str(png_path),
                    now,
                    now,
                ),
            )
            page_id = int(cur.lastrowid)
        return self.get_page(page_id), "created"  # type: ignore[return-value]

    def ingest_page(
        self,
        page_data: dict,
        source: str = "ble",
        device_page_index: int | None = None,
        captured_at: str | None = None,
    ) -> tuple[dict, bool]:
        """Store a raw JSON stroke page into Inbox (or update an exact-prefix continuation)."""
        rec, status = self.ingest_page_with_status(
            page_data,
            source=source,
            device_page_index=device_page_index,
            captured_at=captured_at,
        )
        return rec, status == "created"

    def list_inbox(self) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT * FROM pages
                WHERE book_id IS NULL
                ORDER BY captured_at DESC, COALESCE(device_page_index, 0) ASC, id DESC
                """
            ).fetchall()
        return [self._row_to_page(r) for r in rows]

    def list_book_pages(self, book_id: int) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT p.*, b.name AS book_name, b.slug AS book_slug
                FROM pages p
                JOIN books b ON b.id = p.book_id
                WHERE p.book_id = ?
                ORDER BY COALESCE(p.position, 999999) ASC, p.captured_at ASC, p.id ASC
                """,
                (book_id,),
            ).fetchall()
        return [self._row_to_page(r, r["book_name"], r["book_slug"]) for r in rows]

    def list_recent_pages(
        self,
        *,
        book_id: int | None = None,
        inbox_only: bool = False,
        newest_first: bool = False,
        limit: int = 20,
    ) -> list[dict]:
        safe_limit = max(1, min(100, int(limit)))
        with self._conn() as conn:
            if inbox_only:
                rows = conn.execute(
                    """
                    SELECT p.*, b.name AS book_name, b.slug AS book_slug
                    FROM pages p
                    LEFT JOIN books b ON b.id = p.book_id
                    WHERE p.book_id IS NULL
                    ORDER BY p.updated_at DESC, p.id DESC
                    LIMIT ?
                    """,
                    (safe_limit,),
                ).fetchall()
            elif book_id is not None:
                order = (
                    "p.updated_at DESC, p.id DESC"
                    if newest_first
                    else "COALESCE(p.position, 999999) ASC, p.captured_at ASC, p.id ASC"
                )
                rows = conn.execute(
                    f"""
                    SELECT p.*, b.name AS book_name, b.slug AS book_slug
                    FROM pages p
                    JOIN books b ON b.id = p.book_id
                    WHERE p.book_id = ?
                    ORDER BY {order}
                    LIMIT ?
                    """,
                    (book_id, safe_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT p.*, b.name AS book_name, b.slug AS book_slug
                    FROM pages p
                    LEFT JOIN books b ON b.id = p.book_id
                    ORDER BY p.updated_at DESC, p.id DESC
                    LIMIT ?
                    """,
                    (safe_limit,),
                ).fetchall()
        return [self._row_to_page(r, r["book_name"], r["book_slug"]) for r in rows]

    def search_pages(
        self,
        query: str,
        *,
        book_id: int | None = None,
        limit: int = 10,
    ) -> list[dict]:
        q = query.strip()
        if not q:
            return []
        safe_limit = max(1, min(100, int(limit)))
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        params: list[object] = [pattern, pattern, pattern, pattern, pattern]
        book_filter = ""
        if book_id is not None:
            book_filter = "AND p.book_id = ?"
            params.append(book_id)
        params.append(safe_limit)
        with self._conn() as conn:
            rows = conn.execute(
                f"""
                SELECT p.*, b.name AS book_name, b.slug AS book_slug
                FROM pages p
                LEFT JOIN books b ON b.id = p.book_id
                WHERE (
                    LOWER(p.title) LIKE LOWER(?) ESCAPE '\\'
                    OR LOWER(p.ocr_text) LIKE LOWER(?) ESCAPE '\\'
                    OR LOWER(p.notes) LIKE LOWER(?) ESCAPE '\\'
                    OR LOWER(p.tags_json) LIKE LOWER(?) ESCAPE '\\'
                    OR LOWER(COALESCE(b.name, '')) LIKE LOWER(?) ESCAPE '\\'
                )
                {book_filter}
                ORDER BY p.updated_at DESC, p.id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [self._row_to_page(r, r["book_name"], r["book_slug"]) for r in rows]

    def get_page(self, page_id: int) -> dict | None:
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT p.*, b.name AS book_name, b.slug AS book_slug
                FROM pages p
                LEFT JOIN books b ON b.id = p.book_id
                WHERE p.id = ?
                """,
                (page_id,),
            ).fetchone()
        return self._row_to_page(row, row["book_name"], row["book_slug"]) if row else None

    def file_page_to_book(
        self,
        page_id: int,
        book_id: int,
        title: str | None = None,
        tags: list[str] | None = None,
    ) -> dict:
        page = self.get_page(page_id)
        if not page:
            raise KeyError(f"Page {page_id} not found")
        book = self.get_book(book_id)
        if not book:
            raise KeyError(f"Book {book_id} not found")

        old_book_id = page["book_id"]
        with self._conn() as conn:
            if old_book_id == book_id and page["position"] is not None:
                pos = int(page["position"])
            else:
                row = conn.execute(
                    "SELECT COALESCE(MAX(position), 0) + 1 AS next_pos FROM pages WHERE book_id = ?",
                    (book_id,),
                ).fetchone()
                pos = int(row["next_pos"])
            new_title = title.strip() if title is not None and title.strip() else page["title"]
            new_tags = [t.strip() for t in tags if t.strip()] if tags is not None else page["tags"]
            now = utc_now_iso()
            conn.execute(
                """
                UPDATE pages
                SET book_id = ?, position = ?, title = ?, tags_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (book_id, pos, new_title, json.dumps(new_tags, ensure_ascii=False), now, page_id),
            )
            conn.execute("UPDATE books SET updated_at = ? WHERE id = ?", (now, book_id))

        self._sync_page_to_obsidian(page_id)
        if old_book_id is not None and old_book_id != book_id:
            self._rebuild_book_artifacts(int(old_book_id))
        self._rebuild_book_artifacts(book_id)
        self._rebuild_obsidian_index()
        return self.get_page(page_id)  # type: ignore[return-value]

    def update_page(
        self,
        page_id: int,
        title: str | None = None,
        tags: list[str] | None = None,
        ocr_text: str | None = None,
        ocr_provider: str | None = None,
        notes: str | None = None,
        book_id: int | None = None,
    ) -> dict:
        page = self.get_page(page_id)
        if not page:
            raise KeyError(f"Page {page_id} not found")

        if book_id is not None and book_id != page["book_id"]:
            self.file_page_to_book(page_id, book_id, title=title, tags=tags)
            page = self.get_page(page_id)  # type: ignore[assignment]

        new_title = title.strip() if title is not None and title.strip() else page["title"]
        new_tags = [t.strip() for t in tags if t.strip()] if tags is not None else page["tags"]
        new_ocr = ocr_text if ocr_text is not None else page["ocr_text"]
        new_ocr_prov = ocr_provider if ocr_provider is not None else page["ocr_provider"]
        new_notes = notes if notes is not None else page["notes"]
        now = utc_now_iso()

        with self._conn() as conn:
            conn.execute(
                """
                UPDATE pages
                SET title = ?, tags_json = ?, ocr_text = ?, ocr_provider = ?, notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_title, json.dumps(new_tags, ensure_ascii=False), new_ocr, new_ocr_prov, new_notes, now, page_id),
            )
            if page["book_id"] is not None:
                conn.execute("UPDATE books SET updated_at = ? WHERE id = ?", (now, page["book_id"]))

        if page["book_id"] is not None:
            self._sync_page_to_obsidian(page_id)
            self._rebuild_book_artifacts(int(page["book_id"]))
            self._rebuild_obsidian_index()
        return self.get_page(page_id)  # type: ignore[return-value]

    def reorder_book_pages(self, book_id: int, ordered_page_ids: list[int]) -> list[dict]:
        pages = self.list_book_pages(book_id)
        valid_ids = {p["id"] for p in pages}
        filtered = [pid for pid in ordered_page_ids if pid in valid_ids]
        for p in pages:
            if p["id"] not in filtered:
                filtered.append(p["id"])
        now = utc_now_iso()
        with self._conn() as conn:
            for pos, pid in enumerate(filtered, start=1):
                conn.execute("UPDATE pages SET position = ?, updated_at = ? WHERE id = ?", (pos, now, pid))
            conn.execute("UPDATE books SET updated_at = ? WHERE id = ?", (now, book_id))
        for pid in filtered:
            self._sync_page_to_obsidian(pid)
        self._rebuild_book_artifacts(book_id)
        self._rebuild_obsidian_index()
        return self.list_book_pages(book_id)

    def unfile_page(self, page_id: int) -> dict:
        """Move a filed page back to Inbox and renumber/rebuild its former book."""
        page = self.get_page(page_id)
        if not page:
            raise KeyError(f"Page {page_id} not found")
        old_book_id = page["book_id"]
        if old_book_id is None:
            return page
        self._move_page_to_inbox(page_id)
        self._refresh_book_after_removal(int(old_book_id))
        return self.get_page(page_id)  # type: ignore[return-value]

    def _refresh_book_after_removal(self, book_id: int) -> None:
        remaining = self.list_book_pages(book_id)
        if remaining:
            self.reorder_book_pages(book_id, [p["id"] for p in remaining])
        else:
            self._rebuild_book_artifacts(book_id)
            self._rebuild_obsidian_index()

    def delete_page(self, page_id: int) -> None:
        page = self.get_page(page_id)
        if not page:
            raise KeyError(f"Page {page_id} not found")
        for key in ("json_path", "svg_path", "png_path", "md_path"):
            p = page.get(key)
            if p:
                Path(p).unlink(missing_ok=True)
        with self._conn() as conn:
            conn.execute("DELETE FROM pages WHERE id = ?", (page_id,))
        if page["book_id"] is not None:
            self._refresh_book_after_removal(int(page["book_id"]))

    def pending_clearable_device_pages(self) -> list[dict]:
        """Pages filed in a Book, verified on disk in Obsidian, not yet cleared on X10."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT p.*, b.name AS book_name, b.slug AS book_slug
                FROM pages p
                JOIN books b ON b.id = p.book_id
                WHERE p.device_page_index IS NOT NULL
                  AND p.cleared_from_device = 0
                  AND p.md_path IS NOT NULL
                ORDER BY p.device_page_index ASC
                """
            ).fetchall()
        verified: list[dict] = []
        for r in rows:
            if Path(r["md_path"]).is_file() and Path(r["svg_path"]).is_file() and Path(r["json_path"]).is_file():
                verified.append(self._row_to_page(r, r["book_name"], r["book_slug"]))
        return verified

    def mark_device_pages_cleared(self, device_indices: list[int]) -> int:
        if not device_indices:
            return 0
        placeholders = ",".join("?" for _ in device_indices)
        with self._conn() as conn:
            cur = conn.execute(
                f"UPDATE pages SET cleared_from_device = 1 WHERE device_page_index IN ({placeholders})",
                device_indices,
            )
            return cur.rowcount

    # ─── Internal Obsidian filesystem sync ───────────────────────────────────

    def _rerender_page_assets(self, page_id: int, paper: PaperStyle) -> None:
        page = self.get_page(page_id)
        if not page:
            return
        jp = Path(page["json_path"])
        if not jp.is_file():
            return
        raw = json.loads(jp.read_text(encoding="utf-8"))
        Path(page["svg_path"]).write_text(
            render_svg(raw, paper=paper, ink=self.settings.ink_thickness),
            encoding="utf-8",
        )
        render_png(raw, Path(page["png_path"]), paper=paper, ink=self.settings.ink_thickness)

    def rerender_all_pages(self) -> int:
        """Re-render SVG/PNG for all inbox and book pages and rebuild affected book PDFs."""
        with self._conn() as conn:
            rows = conn.execute("SELECT id, book_id FROM pages").fetchall()
        book_cache: dict[int, PaperStyle] = {}
        affected_books: set[int] = set()
        now = utc_now_iso()
        count = 0
        for row in rows:
            page_id = int(row["id"])
            book_id = row["book_id"]
            if book_id is not None:
                bid = int(book_id)
                if bid not in book_cache:
                    book = self.get_book(bid)
                    book_cache[bid] = book["paper_style"] if book else self.settings.default_paper
                paper = book_cache[bid]
                affected_books.add(bid)
            else:
                paper = self.settings.default_paper
            page = self.get_page(page_id)
            if not page or not Path(page["json_path"]).is_file():
                continue
            self._rerender_page_assets(page_id, paper)
            with self._conn() as conn:
                conn.execute("UPDATE pages SET updated_at = ? WHERE id = ?", (now, page_id))
            count += 1
        for bid in affected_books:
            self._rebuild_book_artifacts(bid)
        return count

    def _move_page_to_inbox(self, page_id: int) -> None:
        page = self.get_page(page_id)
        if not page:
            return
        inbox = self.settings.inbox_dir()
        inbox.mkdir(parents=True, exist_ok=True)
        day = page["captured_at"][:10]
        stem = f"{day}-p{(page['device_page_index'] + 1) if page['device_page_index'] is not None else 0:02d}-{page['content_sha256'][:8]}"
        new_json = inbox / f"{stem}.json"
        new_svg = inbox / f"{stem}.svg"
        new_png = inbox / f"{stem}.png"

        raw = json.loads(Path(page["json_path"]).read_text(encoding="utf-8"))
        new_json.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        new_svg.write_text(
            render_svg(raw, paper=self.settings.default_paper, ink=self.settings.ink_thickness),
            encoding="utf-8",
        )
        render_png(raw, new_png, paper=self.settings.default_paper, ink=self.settings.ink_thickness)

        for old_key in ("json_path", "svg_path", "png_path", "md_path"):
            old_p = page.get(old_key)
            if old_p and Path(old_p) not in (new_json, new_svg, new_png):
                Path(old_p).unlink(missing_ok=True)

        with self._conn() as conn:
            conn.execute(
                """
                UPDATE pages
                SET book_id = NULL, position = NULL, json_path = ?, svg_path = ?, png_path = ?, md_path = NULL, updated_at = ?
                WHERE id = ?
                """,
                (str(new_json), str(new_svg), str(new_png), utc_now_iso(), page_id),
            )

    def _sync_page_to_obsidian(self, page_id: int) -> None:
        page = self.get_page(page_id)
        if not page or page["book_id"] is None:
            return
        book = self.get_book(int(page["book_id"]))
        if not book:
            return

        book_dir = self.settings.obsidian_path() / book["slug"]
        assets_dir = book_dir / "assets"
        assets_dir.mkdir(parents=True, exist_ok=True)

        pos = int(page["position"] or 1)
        day = page["captured_at"][:10]
        title_slug = slugify(page["title"], fallback="pagina")
        stem = f"{pos:03d}-{day}-{title_slug}-{page['content_sha256'][:6]}"

        new_json = assets_dir / f"{stem}.json"
        new_svg = assets_dir / f"{stem}.svg"
        new_png = assets_dir / f"{stem}.png"
        new_md = book_dir / f"{stem}.md"

        raw = json.loads(Path(page["json_path"]).read_text(encoding="utf-8"))
        new_json.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        new_svg.write_text(
            render_svg(raw, paper=book["paper_style"], ink=self.settings.ink_thickness),
            encoding="utf-8",
        )
        render_png(raw, new_png, paper=book["paper_style"], ink=self.settings.ink_thickness)

        tags_yaml = "[" + ", ".join(json.dumps(t, ensure_ascii=False) for t in page["tags"]) + "]"
        frontmatter = "\n".join(
            [
                "---",
                f"title: {json.dumps(page['title'], ensure_ascii=False)}",
                f"book: {json.dumps(book['name'], ensure_ascii=False)}",
                f"page: {pos}",
                f"date: {day}",
                f"tags: {tags_yaml}",
                f"strokes: {page['strokes_count']}",
                f"points: {page['points_count']}",
                f"device_page_index: {page['device_page_index'] if page['device_page_index'] is not None else 'null'}",
                f"sha256: {page['content_sha256']}",
                f"ocr_provider: {json.dumps(page['ocr_provider'], ensure_ascii=False)}",
                "---",
            ]
        )
        ocr_block = page["ocr_text"].strip() or "_Sin transcripción todavía._"
        notes_block = page["notes"].strip() or ""
        md_content = (
            f"{frontmatter}\n\n"
            f"# {page['title']}\n\n"
            f"![[assets/{stem}.svg]]\n\n"
            f"<sub>[PNG](assets/{stem}.png) · [Trazos JSON](assets/{stem}.json)</sub>\n\n"
            f"## Transcripción\n\n{ocr_block}\n"
        )
        if notes_block:
            md_content += f"\n## Notas\n\n{notes_block}\n"
        tmp_md = new_md.with_suffix(".md.tmp")
        tmp_md.write_text(md_content, encoding="utf-8")
        tmp_md.replace(new_md)

        for old_key, new_path in (
            ("json_path", new_json),
            ("svg_path", new_svg),
            ("png_path", new_png),
            ("md_path", new_md),
        ):
            old_p = page.get(old_key)
            if old_p and Path(old_p) != new_path:
                Path(old_p).unlink(missing_ok=True)

        with self._conn() as conn:
            conn.execute(
                "UPDATE pages SET json_path = ?, svg_path = ?, png_path = ?, md_path = ? WHERE id = ?",
                (str(new_json), str(new_svg), str(new_png), str(new_md), page_id),
            )

    def _rebuild_book_artifacts(self, book_id: int) -> None:
        book = self.get_book(book_id)
        if not book:
            return
        book_dir = self.settings.obsidian_path() / book["slug"]
        book_dir.mkdir(parents=True, exist_ok=True)
        pages = self.list_book_pages(book_id)

        pdf_path = book_dir / f"{book['slug']}.pdf"
        if pages:
            render_book_pdf([Path(p["png_path"]) for p in pages], pdf_path)
        else:
            pdf_path.unlink(missing_ok=True)

        lines = [
            "---",
            f"book: {json.dumps(book['name'], ensure_ascii=False)}",
            f"slug: {book['slug']}",
            f"paper: {book['paper_style']}",
            f"pages: {len(pages)}",
            f"updated_at: {book['updated_at']}",
            "---",
            "",
            f"# {book['name']}",
            "",
        ]
        if book["description"]:
            lines.extend([book["description"], ""])
        if pdf_path.is_file():
            lines.extend([f"PDF completo: [[{book['slug']}.pdf]]", ""])
        lines.append("## Páginas")
        lines.append("")
        if not pages:
            lines.append("_Todavía no hay páginas archivadas en este cuaderno._")
        else:
            for p in pages:
                md_name = Path(p["md_path"]).stem if p.get("md_path") else p["title"]
                day = p["captured_at"][:10]
                ocr_tag = " · OCR" if p["ocr_text"].strip() else ""
                lines.append(f"{p['position']}. [[{md_name}|{p['title']}]] ({day}, {p['strokes_count']} trazos{ocr_tag})")
        (book_dir / "_Book.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _rebuild_obsidian_index(self) -> None:
        root = self.settings.obsidian_path()
        root.mkdir(parents=True, exist_ok=True)
        books = self.list_books()
        lines = [
            "# Cuadernos HUION Note X10",
            "",
            f"_Actualizado: {utc_now_iso()}_",
            "",
        ]
        if not books:
            lines.append("_Aún no hay cuadernos creados._")
        else:
            for b in books:
                lines.append(f"- [[{b['slug']}/_Book|{b['name']}]] — {b['page_count']} página(s)")
        (root / "_Indice.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
