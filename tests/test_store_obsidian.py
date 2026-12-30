from pathlib import Path

from huion_books.config import Settings
from huion_books.store import BookStore


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        obsidian_root=str(tmp_path / "obsidian" / "Cuadernos"),
        data_dir=str(tmp_path / "data"),
        default_paper="dotted",
        ocr_provider="none",
    )


def _sample_data(offset: int = 0) -> dict:
    return {
        "page": offset,
        "max_x": 1000.0,
        "max_y": 1400.0,
        "max_press": 8191.0,
        "strokes": [
            [
                {"x": 100 + offset, "y": 100, "press": 3000, "pen_down": True},
                {"x": 400 + offset, "y": 300, "press": 5000, "pen_down": True},
            ]
        ],
    }


def test_ingest_deduplicates_by_sha256(tmp_path: Path):
    store = BookStore(_make_settings(tmp_path))
    p1, created1 = store.ingest_page(_sample_data(0), source="ble", device_page_index=0)
    p2, created2 = store.ingest_page(_sample_data(0), source="ble", device_page_index=0)
    assert created1 is True
    assert created2 is False
    assert p1["id"] == p2["id"]
    assert len(store.list_inbox()) == 1


def test_file_page_writes_obsidian_assets_pdf_and_index(tmp_path: Path):
    settings = _make_settings(tmp_path)
    store = BookStore(settings)
    book = store.create_book("Notas diarias", description="Notas diarias", paper_style="ruled")
    page, _ = store.ingest_page(_sample_data(1), source="ble", device_page_index=2)

    filed = store.file_page_to_book(page["id"], book["id"], title="Daily 30 dic", tags=["daily", "trabajo"])
    assert filed["book_id"] == book["id"]
    md_path = Path(filed["md_path"])
    assert md_path.is_file()
    md_text = md_path.read_text(encoding="utf-8")
    assert "Daily 30 dic" in md_text
    assert "![[assets/" in md_text

    book_dir = settings.obsidian_path() / book["slug"]
    assert (book_dir / "_Book.md").is_file()
    assert (book_dir / f"{book['slug']}.pdf").is_file()
    assert (settings.obsidian_path() / "_Indice.md").is_file()

    clearable = store.pending_clearable_device_pages()
    assert [c["device_page_index"] for c in clearable] == [2]
    assert store.mark_device_pages_cleared([2]) == 1
    assert store.pending_clearable_device_pages() == []


def test_reorder_and_delete_book_returns_pages_to_inbox(tmp_path: Path):
    store = BookStore(_make_settings(tmp_path))
    book = store.create_book("Arquitectura")
    p1, _ = store.ingest_page(_sample_data(10), source="import", device_page_index=0)
    p2, _ = store.ingest_page(_sample_data(20), source="import", device_page_index=1)
    store.file_page_to_book(p1["id"], book["id"], title="Uno")
    store.file_page_to_book(p2["id"], book["id"], title="Dos")

    reordered = store.reorder_book_pages(book["id"], [p2["id"], p1["id"]])
    assert [p["id"] for p in reordered] == [p2["id"], p1["id"]]
    assert reordered[0]["position"] == 1

    store.delete_book(book["id"], delete_pages=False)
    assert len(store.list_inbox()) == 2


def test_delete_page_renumbers_and_removes_pdf_when_empty(tmp_path: Path):
    settings = _make_settings(tmp_path)
    store = BookStore(settings)
    book = store.create_book("Cuaderno")
    p1, _ = store.ingest_page(_sample_data(30), source="import", device_page_index=0)
    p2, _ = store.ingest_page(_sample_data(40), source="import", device_page_index=1)
    f1 = store.file_page_to_book(p1["id"], book["id"], title="Primera")
    f2 = store.file_page_to_book(p2["id"], book["id"], title="Segunda")

    old_md_1 = Path(f1["md_path"])
    old_md_2 = Path(f2["md_path"])
    assert old_md_1.is_file() and old_md_2.is_file()

    store.delete_page(p1["id"])
    assert not old_md_1.exists()
    remaining = store.list_book_pages(book["id"])
    assert len(remaining) == 1
    assert remaining[0]["id"] == p2["id"]
    assert remaining[0]["position"] == 1
    assert Path(remaining[0]["md_path"]).is_file()
    assert not old_md_2.exists()  # renamed cleanly from 002-... to 001-...

    book_dir = settings.obsidian_path() / book["slug"]
    assert (book_dir / f"{book['slug']}.pdf").is_file()
    assert "Segunda" in (book_dir / "_Book.md").read_text(encoding="utf-8")

    # Deleting the last page removes the PDF cleanly
    store.delete_page(p2["id"])
    assert store.list_book_pages(book["id"]) == []
    assert not (book_dir / f"{book['slug']}.pdf").exists()
    assert "Todavía no hay páginas" in (book_dir / "_Book.md").read_text(encoding="utf-8")


def test_unfile_page_returns_to_inbox_and_renumbers(tmp_path: Path):
    settings = _make_settings(tmp_path)
    store = BookStore(settings)
    book = store.create_book("Mix")
    p1, _ = store.ingest_page(_sample_data(50), source="import", device_page_index=0)
    p2, _ = store.ingest_page(_sample_data(60), source="import", device_page_index=1)
    f1 = store.file_page_to_book(p1["id"], book["id"], title="A")
    store.file_page_to_book(p2["id"], book["id"], title="B")

    old_md_1 = Path(f1["md_path"])
    unfiled = store.unfile_page(p1["id"])
    assert unfiled["book_id"] is None
    assert unfiled["md_path"] is None
    assert not old_md_1.exists()
    assert len(store.list_inbox()) == 1
    remaining = store.list_book_pages(book["id"])
    assert [r["id"] for r in remaining] == [p2["id"]]
    assert remaining[0]["position"] == 1
