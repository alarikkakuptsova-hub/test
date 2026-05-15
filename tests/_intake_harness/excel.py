from __future__ import annotations

from pathlib import Path
from typing import Any

from bot.services import excel as production_excel

from .pdf import write_offer_pdf


DEFAULT_DRAWING_PLACEMENT: dict[str, Any] = {
    "inserted": True,
    "anchor": {"left": 72.0, "top": 72.0, "width": 280.0, "height": 180.0},
    "placement": {"left": 92.0, "top": 84.0, "width": 240.0, "height": 135.0},
    "image_aspect_ratio": 16.0 / 9.0,
    "placement_aspect_ratio": 240.0 / 135.0,
    "forbidden_zones": [],
}


def write_excel_artifact_manifest(
    output_pdf: str | Path,
    drawing_path: str | Path | None = None,
    drawing_manifest: dict[str, Any] | None = None,
) -> Path | None:
    if drawing_path is None:
        return None
    manifest = drawing_manifest if drawing_manifest is not None else DEFAULT_DRAWING_PLACEMENT
    production_excel._write_artifact_manifest(output_pdf, dict(manifest))
    return production_excel._artifact_manifest_path(output_pdf)


def fake_excel_export(output_pdf: str | Path, drawing_path: str | Path | None = None) -> None:
    write_offer_pdf(output_pdf, drawing_path)
    write_excel_artifact_manifest(output_pdf, drawing_path)
