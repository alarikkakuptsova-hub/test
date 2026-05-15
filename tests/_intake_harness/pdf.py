from __future__ import annotations

from pathlib import Path


class PyMuPDFBlocker(RuntimeError):
    """Raised when the rehearsal cannot perform real PDF work."""


def require_fitz():
    try:
        import fitz  # type: ignore
    except Exception as exc:  # pragma: no cover - depends on local env
        raise PyMuPDFBlocker(
            "PyMuPDF (import name 'fitz') is required for intake rehearsal PDF "
            "fixtures. Install PyMuPDF; do not skip this QA gate."
        ) from exc
    return fitz


def write_minimal_pdf(path: str | Path, text: str = "intake rehearsal offer") -> Path:
    fitz = require_fitz()
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)

    doc = fitz.open()
    try:
        page = doc.new_page(width=420, height=300)
        page.insert_text((36, 56), text, fontsize=16)
        page.draw_rect(fitz.Rect(36, 86, 384, 244), color=(0.2, 0.2, 0.2), width=1)
        doc.save(output)
    finally:
        doc.close()
    return output


def write_offer_pdf(path: str | Path, drawing_path: str | Path | None = None) -> Path:
    if drawing_path is None:
        return write_minimal_pdf(path)
    return write_pdf_with_drawing(path, drawing_path)


def write_drawing_png(path: str | Path) -> Path:
    fitz = require_fitz()
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)

    doc = fitz.open()
    try:
        page = doc.new_page(width=180, height=100)
        page.draw_rect(fitz.Rect(8, 8, 172, 92), color=(0.0, 0.0, 0.0), width=2)
        page.draw_line((18, 80), (162, 20), color=(0.85, 0.05, 0.05), width=4)
        page.draw_line((18, 20), (162, 80), color=(0.05, 0.20, 0.75), width=4)
        page.insert_text((36, 54), "DRAWING", fontsize=14, color=(0.0, 0.0, 0.0))
        pix = page.get_pixmap(matrix=fitz.Matrix(1, 1), alpha=False)
        pix.save(output)
    finally:
        doc.close()
    return output


def write_pdf_with_drawing(
    path: str | Path,
    drawing_path: str | Path,
    text: str = "intake rehearsal offer with drawing",
) -> Path:
    fitz = require_fitz()
    output = Path(path)
    drawing = Path(drawing_path)
    if not drawing.exists():
        write_drawing_png(drawing)
    output.parent.mkdir(parents=True, exist_ok=True)

    doc = fitz.open()
    try:
        page = doc.new_page(width=420, height=300)
        page.insert_text((36, 42), text, fontsize=16)
        # Keep page size, drawing ratio, and embed rect aligned with the
        # runtime thumbnail search grid. For a 300px page: 300 * 0.42 = 126,
        # drawing ratio 180/100 => candidate width 226, grid stride 31.
        # Changing any of these values requires rechecking
        # intake._image_contains_thumbnail().
        page.insert_image(fitz.Rect(93, 93, 319, 219), filename=str(drawing))
        doc.save(output)
    finally:
        doc.close()
    return output


def assert_pdf_renderable(path: str | Path) -> None:
    fitz = require_fitz()
    pdf = Path(path)
    with fitz.open(pdf) as doc:
        if int(doc.page_count) <= 0:
            raise AssertionError(f"PDF has no pages: {pdf}")
        page = doc.load_page(0)
        pix = page.get_pixmap(matrix=fitz.Matrix(0.25, 0.25), alpha=False)
        if pix.width <= 0 or pix.height <= 0:
            raise AssertionError(f"PDF first page rendered blank: {pdf}")
