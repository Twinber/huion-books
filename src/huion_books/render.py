"""Pressure-sensitive vector/raster rendering (SVG, PNG via Pillow, PDF).

Zero dependency on ImageMagick.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw

from huion_books.config import InkThickness, PaperStyle

PAGE_W = 900
PAGE_H = 1190
PAD = 28
PAPER_BG = "#fcfaf4"
INK_COLOR = "#1a1d24"
PAPER_LINE = "#ddd6c8"
PAPER_DOT = "#c7bfb0"
# (min_width_px, max_width_px, gamma) on a 900px-wide canvas
INK_PROFILES: dict[str, tuple[float, float, float]] = {
    "fine": (0.65, 2.0, 1.15),
    "medium": (0.8, 2.9, 0.95),
    "thick": (0.9, 4.2, 0.72),
}


def _pressure_width(
    press: float,
    max_press: float,
    scale: float = 1.0,
    ink: InkThickness = "fine",
) -> float:
    min_w, max_w, gamma = INK_PROFILES.get(ink, INK_PROFILES["fine"])
    norm = 0.0 if max_press <= 0 else max(0.0, min(1.0, press / max_press))
    w = min_w + (norm ** gamma) * (max_w - min_w)
    return w * scale


def _paper_svg_layer(paper: PaperStyle, width: int, height: int, pad: int) -> str:
    if paper == "plain":
        return ""
    step = 32
    lines: list[str] = []
    if paper in ("ruled", "grid"):
        y = pad + step
        while y < height - pad:
            lines.append(
                f'<line x1="{pad}" y1="{y}" x2="{width - pad}" y2="{y}" '
                f'stroke="{PAPER_LINE}" stroke-width="1"/>'
            )
            y += step
    if paper == "grid":
        x = pad + step
        while x < width - pad:
            lines.append(
                f'<line x1="{x}" y1="{pad}" x2="{x}" y2="{height - pad}" '
                f'stroke="{PAPER_LINE}" stroke-width="1"/>'
            )
            x += step
    if paper == "dotted":
        y = pad + step
        while y < height - pad:
            x = pad + step
            while x < width - pad:
                lines.append(f'<circle cx="{x}" cy="{y}" r="1.15" fill="{PAPER_DOT}"/>')
                x += step
            y += step
    return '<g id="paper-template">' + "".join(lines) + "</g>"


def render_svg(
    page_data: dict,
    width: int = PAGE_W,
    height: int = PAGE_H,
    pad: int = PAD,
    paper: PaperStyle = "dotted",
    ink: InkThickness = "fine",
) -> str:
    """Render raw JSON stroke dict into a crisp pressure-sensitive SVG."""
    max_x = float(page_data.get("max_x") or 28200.0)
    max_y = float(page_data.get("max_y") or 37400.0)
    max_press = float(page_data.get("max_press") or 8191.0)
    strokes = page_data.get("strokes") or []

    inner_w = max(1.0, width - 2 * pad)
    inner_h = max(1.0, height - 2 * pad)

    def map_pt(pt: dict) -> tuple[float, float, float]:
        x = pad + (float(pt["x"]) / max_x) * inner_w
        y = pad + (float(pt["y"]) / max_y) * inner_h
        p = float(pt.get("press", max_press * 0.4))
        return x, y, p

    # Quantize width to 0.15px buckets and merge consecutive segments sharing the
    # same width for compact, fast-rendering SVG while keeping pressure expression.
    paths: list[str] = []
    for stroke in strokes:
        if len(stroke) < 2:
            continue
        pts = [map_pt(pt) for pt in stroke]
        cur_w = round(_pressure_width((pts[0][2] + pts[1][2]) * 0.5, max_press, ink=ink) / 0.15) * 0.15
        cur_d = [f"M{pts[0][0]:.1f},{pts[0][1]:.1f}", f"L{pts[1][0]:.1f},{pts[1][1]:.1f}"]
        for i in range(1, len(pts) - 1):
            w = round(_pressure_width((pts[i][2] + pts[i + 1][2]) * 0.5, max_press, ink=ink) / 0.15) * 0.15
            nx, ny = pts[i + 1][0], pts[i + 1][1]
            if abs(w - cur_w) < 0.01:
                cur_d.append(f"L{nx:.1f},{ny:.1f}")
            else:
                paths.append(f'<path d="{" ".join(cur_d)}" stroke-width="{cur_w:.2f}"/>')
                cur_w = w
                cur_d = [f"M{pts[i][0]:.1f},{pts[i][1]:.1f}", f"L{nx:.1f},{ny:.1f}"]
        paths.append(f'<path d="{" ".join(cur_d)}" stroke-width="{cur_w:.2f}"/>')

    paper_layer = _paper_svg_layer(paper, width, height, pad)
    ink_layer = (
        f'<g id="ink" fill="none" stroke="{INK_COLOR}" '
        'stroke-linecap="round" stroke-linejoin="round">'
        + "".join(paths)
        + "</g>"
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}">'
        f'<rect width="{width}" height="{height}" fill="{PAPER_BG}"/>'
        f"{paper_layer}{ink_layer}</svg>"
    )


def _draw_paper_pil(draw: ImageDraw.ImageDraw, paper: PaperStyle, w: int, h: int, pad: int, scale: int) -> None:
    if paper == "plain":
        return
    step = 32 * scale
    if paper in ("ruled", "grid"):
        y = pad + step
        while y < h - pad:
            draw.line((pad, y, w - pad, y), fill=PAPER_LINE, width=max(1, scale // 2))
            y += step
    if paper == "grid":
        x = pad + step
        while x < w - pad:
            draw.line((x, pad, x, h - pad), fill=PAPER_LINE, width=max(1, scale // 2))
            x += step
    if paper == "dotted":
        r = max(1, int(round(1.15 * scale)))
        y = pad + step
        while y < h - pad:
            x = pad + step
            while x < w - pad:
                draw.ellipse((x - r, y - r, x + r, y + r), fill=PAPER_DOT)
                x += step
            y += step


def render_png_image(
    page_data: dict,
    width: int = PAGE_W,
    height: int = PAGE_H,
    pad: int = PAD,
    paper: PaperStyle = "dotted",
    supersample: int = 2,
    ink: InkThickness = "fine",
) -> Image.Image:
    """Render raw JSON stroke dict into an anti-aliased Pillow Image."""
    sw, sh = width * supersample, height * supersample
    spad = pad * supersample
    img = Image.new("RGB", (sw, sh), PAPER_BG)
    draw = ImageDraw.Draw(img)
    _draw_paper_pil(draw, paper, sw, sh, spad, supersample)

    max_x = float(page_data.get("max_x") or 28200.0)
    max_y = float(page_data.get("max_y") or 37400.0)
    max_press = float(page_data.get("max_press") or 8191.0)
    strokes = page_data.get("strokes") or []
    inner_w = max(1.0, sw - 2 * spad)
    inner_h = max(1.0, sh - 2 * spad)

    for stroke in strokes:
        if len(stroke) < 2:
            continue
        for i in range(len(stroke) - 1):
            p1, p2 = stroke[i], stroke[i + 1]
            x1 = spad + (float(p1["x"]) / max_x) * inner_w
            y1 = spad + (float(p1["y"]) / max_y) * inner_h
            x2 = spad + (float(p2["x"]) / max_x) * inner_w
            y2 = spad + (float(p2["y"]) / max_y) * inner_h
            avg_p = (float(p1.get("press", 0)) + float(p2.get("press", 0))) * 0.5
            lw = max(1, int(round(_pressure_width(avg_p, max_press, scale=float(supersample), ink=ink))))
            draw.line((x1, y1, x2, y2), fill=INK_COLOR, width=lw)
            r = lw * 0.5
            if r >= 1.0:
                draw.ellipse((x1 - r, y1 - r, x1 + r, y1 + r), fill=INK_COLOR)
        last = stroke[-1]
        lx = spad + (float(last["x"]) / max_x) * inner_w
        ly = spad + (float(last["y"]) / max_y) * inner_h
        lr = _pressure_width(float(last.get("press", 0)), max_press, scale=float(supersample), ink=ink) * 0.5
        if lr >= 1.0:
            draw.ellipse((lx - lr, ly - lr, lx + lr, ly + lr), fill=INK_COLOR)

    if supersample > 1:
        img = img.resize((width, height), Image.Resampling.LANCZOS)
    return img


def render_png(
    page_data: dict,
    out_path: Path,
    width: int = PAGE_W,
    height: int = PAGE_H,
    paper: PaperStyle = "dotted",
    ink: InkThickness = "fine",
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img = render_png_image(page_data, width=width, height=height, paper=paper, ink=ink)
    img.save(out_path, format="PNG", optimize=True)
    return out_path


def render_book_pdf(png_paths: Iterable[Path], out_path: Path, resolution: float = 150.0) -> Path | None:
    """Combine ordered PNG pages into a single multipage PDF via Pillow."""
    images: list[Image.Image] = []
    for p in png_paths:
        if p.is_file():
            with Image.open(p) as im:
                images.append(im.convert("RGB").copy())
    if not images:
        return None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    first, rest = images[0], images[1:]
    first.save(out_path, format="PDF", resolution=resolution, save_all=True, append_images=rest)
    for im in images:
        im.close()
    return out_path


def count_points(page_data: dict) -> int:
    return sum(len(s) for s in (page_data.get("strokes") or []))


def stroke_bounds_summary(page_data: dict) -> dict:
    strokes = page_data.get("strokes") or []
    pts = count_points(page_data)
    presses = [float(p.get("press", 0)) for s in strokes for p in s]
    avg_press = round(sum(presses) / len(presses), 1) if presses else 0.0
    max_p = max(presses) if presses else 0.0
    return {
        "strokes": len(strokes),
        "points": pts,
        "avg_pressure": avg_press,
        "max_pressure": max_p,
        "aspect": round(float(page_data.get("max_y") or 37400) / max(1.0, float(page_data.get("max_x") or 28200)), 3),
    }
