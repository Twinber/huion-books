import json
import secrets
from pathlib import Path

from fastapi.testclient import TestClient

from huion_books.config import Settings
from huion_books.server import create_app


def _make_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        obsidian_root=str(tmp_path / "obsidian" / "Cuadernos"),
        data_dir=str(tmp_path / "data"),
        ocr_provider="none",
    )
    app = create_app(initial_settings=settings, config_path=tmp_path / "config.json")
    return TestClient(app)


def test_health_ui_and_settings_mask_secrets(tmp_path: Path):
    client = _make_client(tmp_path)
    assert client.get("/api/health").json()["ok"] is True
    assert client.get("/").status_code == 200

    secret = secrets.token_urlsafe(16)
    res = client.put("/api/settings", json={"gemini_api_key": secret, "ocr_provider": "gemini"})
    assert res.status_code == 200
    body = res.json()
    assert "gemini_api_key" not in body
    assert body["has_gemini_key"] is True
    assert secret not in json.dumps(body)


def test_import_book_file_pdf_and_clear_requires_confirm(tmp_path: Path):
    client = _make_client(tmp_path)
    sample = {
        "page": 0,
        "max_x": 1000.0,
        "max_y": 1400.0,
        "max_press": 8191.0,
        "strokes": [[{"x": 10, "y": 20, "press": 4000, "pen_down": True}, {"x": 200, "y": 220, "press": 6000, "pen_down": True}]],
    }
    imp = client.post(
        "/api/sync/import",
        files=[("files", ("p0.json", json.dumps(sample).encode("utf-8"), "application/json"))],
    )
    assert imp.status_code == 200
    assert imp.json()["imported_count"] == 1
    page_id = imp.json()["pages"][0]["id"]

    # SVG and PNG endpoints serve valid media
    assert client.get(f"/api/pages/{page_id}/svg").headers["content-type"].startswith("image/svg+xml")
    assert client.get(f"/api/pages/{page_id}/png").headers["content-type"].startswith("image/png")

    book = client.post("/api/books", json={"name": "Ideas"}).json()
    filed = client.post(f"/api/pages/{page_id}/file", json={"book_id": book["id"], "title": "Primera idea"})
    assert filed.status_code == 200

    pdf = client.get(f"/api/books/{book['id']}/pdf")
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF-")

    # Clear without confirm is refused
    denied = client.post("/api/sync/clear-device", json={"confirm": False})
    assert denied.status_code == 400


def test_unfile_and_delete_page_endpoints(tmp_path: Path):
    client = _make_client(tmp_path)
    def make_sample(x):
        return {
            "page": x,
            "max_x": 1000.0,
            "max_y": 1400.0,
            "max_press": 8191.0,
            "strokes": [[{"x": x, "y": 20, "press": 4000, "pen_down": True}, {"x": x + 100, "y": 220, "press": 6000, "pen_down": True}]],
        }

    imp = client.post(
        "/api/sync/import",
        files=[
            ("files", ("a.json", json.dumps(make_sample(10)).encode("utf-8"), "application/json")),
            ("files", ("b.json", json.dumps(make_sample(50)).encode("utf-8"), "application/json")),
        ],
    )
    p1_id, p2_id = [p["id"] for p in imp.json()["pages"]]
    book_id = client.post("/api/books", json={"name": "Pruebas"}).json()["id"]
    client.post(f"/api/pages/{p1_id}/file", json={"book_id": book_id, "title": "Uno"})
    client.post(f"/api/pages/{p2_id}/file", json={"book_id": book_id, "title": "Dos"})

    # Unfile p1 via endpoint
    uf = client.post(f"/api/pages/{p1_id}/unfile")
    assert uf.status_code == 200
    assert uf.json()["page"]["book_id"] is None
    assert client.get("/api/inbox").json()["count"] == 1
    assert client.get(f"/api/books/{book_id}").json()["pages"][0]["position"] == 1

    # Delete p2 from book via endpoint
    dl = client.delete(f"/api/pages/{p2_id}")
    assert dl.status_code == 200
    assert client.get(f"/api/books/{book_id}").json()["pages"] == []
    assert client.get(f"/api/books/{book_id}/pdf").status_code == 404


def test_tablet_status_endpoint_and_pill_in_ui(tmp_path: Path, monkeypatch):
    import huion_books.server as server_mod

    client = _make_client(tmp_path)
    assert "tablet-status-pill" in client.get("/").text

    async def fake_connected(_mac: str = ""):
        return {
            "connected": True,
            "mac": "AA:BB:CC:DD:EE:FF",
            "name": "Huion Note-X10",
            "battery": 99,
            "services_resolved": True,
        }

    monkeypatch.setattr(server_mod, "get_tablet_status", fake_connected)
    res = client.get("/api/tablet/status")
    assert res.status_code == 200
    assert res.json()["connected"] is True
    assert res.json()["battery"] == 99

    async def fake_disconnected(_mac: str = ""):
        return {
            "connected": False,
            "mac": "AA:BB:CC:DD:EE:FF",
            "name": "Huion Note-X10",
            "battery": None,
            "services_resolved": False,
        }

    monkeypatch.setattr(server_mod, "get_tablet_status", fake_disconnected)
    res2 = client.get("/api/tablet/status")
    assert res2.status_code == 200
    assert res2.json()["connected"] is False


def test_ollama_models_endpoint(tmp_path: Path, monkeypatch):
    import huion_books.server as server_mod

    client = _make_client(tmp_path)

    async def fake_list(url: str):
        return {
            "ok": True,
            "url": url,
            "models": [{"name": "glm-ocr:latest", "size_bytes": 1000, "size_gb": 1.0, "family": "glm", "parameter_size": "1B"}],
            "error": None,
        }

    monkeypatch.setattr(server_mod, "list_ollama_models", fake_list)
    res = client.get("/api/ocr/ollama-models?url=http://localhost:11434")
    assert res.status_code == 200
    assert res.json()["ok"] is True
    assert res.json()["models"][0]["name"] == "glm-ocr:latest"


def test_gemini_models_endpoint(tmp_path: Path, monkeypatch):
    import huion_books.server as server_mod

    client = _make_client(tmp_path)
    dummy_key = secrets.token_urlsafe(12)

    async def fake_list(api_key: str):
        assert api_key == dummy_key
        return {
            "ok": True,
            "models": [{"name": "gemini-3.8-flash", "display_name": "Gemini 3.8 Flash", "description": ""}],
            "error": None,
        }

    monkeypatch.setattr(server_mod, "list_gemini_models", fake_list)
    res = client.post("/api/ocr/gemini-models", json={"api_key": dummy_key})
    assert res.status_code == 200
    assert res.json()["ok"] is True
    assert res.json()["models"][0]["name"] == "gemini-3.8-flash"


def test_huion_books_spa_route(tmp_path: Path):
    client = _make_client(tmp_path)
    for path in ("/", "/huion-books", "/huion-books/"):
        res = client.get(path)
        assert res.status_code == 200
        assert "Huion Books" in res.text


def test_update_ink_thickness_rerenders_pages(tmp_path: Path):
    client = _make_client(tmp_path)
    sample = {
        "page": 0,
        "max_x": 1000.0,
        "max_y": 1400.0,
        "max_press": 8191.0,
        "strokes": [
            [
                {"x": 10, "y": 20, "press": 4500, "pen_down": True},
                {"x": 200, "y": 220, "press": 6500, "pen_down": True},
            ]
        ],
    }
    up = client.post(
        "/api/sync/import",
        files=[("files", ("p.json", json.dumps(sample), "application/json"))],
    )
    assert up.status_code == 200
    page = up.json()["pages"][0]
    svg_before = client.get(f"/api/pages/{page['id']}/svg").text
    updated_before = page["updated_at"]

    res = client.put("/api/settings", json={"ink_thickness": "thick"})
    assert res.status_code == 200
    assert res.json()["ink_thickness"] == "thick"

    after = client.get(f"/api/pages/{page['id']}").json()
    svg_after = client.get(f"/api/pages/{page['id']}/svg").text
    assert svg_after != svg_before
    assert after["updated_at"] >= updated_before


def test_import_continuation_reports_updated_count(tmp_path: Path):
    client = _make_client(tmp_path)
    st1 = [{"x": 10, "y": 20, "press": 4500, "pen_down": True}, {"x": 100, "y": 120, "press": 5000, "pen_down": True}]
    st2 = [{"x": 10, "y": 200, "press": 4600, "pen_down": True}, {"x": 150, "y": 240, "press": 5200, "pen_down": True}]
    doc1 = {"page": 0, "max_x": 1000.0, "max_y": 1400.0, "max_press": 8191.0, "strokes": [st1]}
    doc2 = {"page": 0, "max_x": 1000.0, "max_y": 1400.0, "max_press": 8191.0, "strokes": [st1, st2]}

    r1 = client.post("/api/sync/import", files=[("files", ("p.json", json.dumps(doc1), "application/json"))])
    assert r1.status_code == 200
    assert r1.json()["imported_count"] == 1
    assert r1.json()["updated_count"] == 0

    r2 = client.post("/api/sync/import", files=[("files", ("p.json", json.dumps(doc2), "application/json"))])
    assert r2.status_code == 200
    assert r2.json()["imported_count"] == 0
    assert r2.json()["updated_count"] == 1
    assert r2.json()["pages"][0]["strokes_count"] == 2
    assert len(client.get("/api/inbox").json()["pages"]) == 1
