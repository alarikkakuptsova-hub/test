from __future__ import annotations

import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

try:
    import fitz
except Exception:  # pragma: no cover - depends on local PyMuPDF installation
    fitz = None


IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}


@dataclass(frozen=True)
class DrawingSelection:
    selected_image_path: str | None
    source_path: str
    source_filename: str
    source_page: int | None
    page_count: int | None
    confidence: str
    reason: str
    fallback_needed: bool = False
    temp_asset: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def select_drawing(
    drawing_path: str,
    product_type: str,
    page_number: int | None = None,
) -> DrawingSelection:
    source = Path(drawing_path)
    suffix = source.suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        return DrawingSelection(
            selected_image_path=str(source),
            source_path=str(source),
            source_filename=source.name,
            source_page=None,
            page_count=None,
            confidence="high",
            reason=f"Image attachment accepted for {product_type}.",
        )
    if suffix != ".pdf":
        raise ValueError(f"Unsupported drawing file type: {source.suffix}")
    return _select_pdf_page(source, product_type, page_number)


def _select_pdf_page(pdf_path: Path, product_type: str, page_number: int | None) -> DrawingSelection:
    page_count = pdf_page_count(pdf_path)
    if page_count == 0:
        raise ValueError(f"PDF drawing has no pages: {pdf_path}")
    if page_count > 1 and page_number is None:
        return DrawingSelection(
            selected_image_path=None,
            source_path=str(pdf_path),
            source_filename=pdf_path.name,
            source_page=None,
            page_count=page_count,
            confidence="low",
            reason=(
                f"PDF has {page_count} pages. Vision model selection is not configured; "
                "manager page choice is required."
            ),
            fallback_needed=True,
        )
    selected_page = page_number or 1
    if selected_page < 1 or selected_page > page_count:
        raise ValueError(f"PDF page {selected_page} is outside 1..{page_count}: {pdf_path}")
    rendered = render_pdf_page(pdf_path, selected_page)
    return DrawingSelection(
        selected_image_path=str(rendered),
        source_path=str(pdf_path),
        source_filename=pdf_path.name,
        source_page=selected_page,
        page_count=page_count,
        confidence="medium" if page_number is None else "high",
        reason=f"Selected page {selected_page} for {product_type}.",
        temp_asset=True,
    )


def pdf_page_count(pdf_path: Path) -> int:
    if fitz is None:
        raise RuntimeError("PyMuPDF is unavailable. Install PyMuPDF to use PDF drawings.")
    with fitz.open(pdf_path) as doc:
        return int(doc.page_count)


def render_pdf_page(pdf_path: Path, page_number: int) -> Path:
    if fitz is None:
        raise RuntimeError("PyMuPDF is unavailable. Install PyMuPDF to use PDF drawings.")
    with fitz.open(pdf_path) as doc:
        if doc.page_count == 0:
            raise ValueError(f"PDF drawing has no pages: {pdf_path}")
        page = doc.load_page(page_number - 1)
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        temp_path = Path(tmp.name)
    pix.save(temp_path)
    return temp_path
