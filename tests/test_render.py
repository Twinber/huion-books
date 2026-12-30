from pathlib import Path

from PIL import Image

from huion_books.render import count_points, render_book_pdf, render_png, render_svg, stroke_bounds_summary


def _sample_page() -> dict:
    return {
        "page": 0,
        "max_x": 1000.0,
        "max_y": 1400.0,
        "max_press": 8191.0,
        "strokes": [
            [
                {"x": 100, "y": 100, "press": 1000, "pen_down": True},
                {"x": 300, "y": 250, "press": 4500, "pen_down": True},
                {"x": 600, "y": 300, "press": 7900, "pen_down": True},
            ],
            [
                {"x": 200, "y": 600, "press": 2500, "pen_down": True},
                {"x": 700, "y": 620, "press": 2600, "pen_down": True},
            ],
        ],
    }


def test_render_svg_varies_stroke_width_and_paper_template():
    svg = render_svg(_sample_page(), paper="dotted")
    assert svg.startswith("<svg ") and svg.endswith("</svg>")
    assert 'id="paper-template"' in svg
    assert "<circle " in svg
    assert "stroke-width=" in svg
    # Different pressure buckets should appear
    assert svg.count("<path ") >= 2


def test_render_svg_plain_omits_template():
    svg = render_svg(_sample_page(), paper="plain")
    assert 'id="paper-template"' not in svg


def test_render_png_and_multipage_pdf(tmp_path: Path):
    p1 = tmp_path / "p1.png"
    p2 = tmp_path / "p2.png"
    render_png(_sample_page(), p1, width=300, height=400, paper="ruled")
    render_png(_sample_page(), p2, width=300, height=400, paper="grid")
    assert p1.is_file() and p1.stat().st_size > 1000
    with Image.open(p1) as im:
        assert im.size == (300, 400)

    pdf = tmp_path / "book.pdf"
    out = render_book_pdf([p1, p2], pdf)
    assert out == pdf and pdf.is_file() and pdf.stat().st_size > 1000
    assert pdf.read_bytes().startswith(b"%PDF-")


def test_counts_and_summary():
    page = _sample_page()
    assert count_points(page) == 5
    summary = stroke_bounds_summary(page)
    assert summary["strokes"] == 2
    assert summary["points"] == 5
    assert summary["max_pressure"] == 7900.0
