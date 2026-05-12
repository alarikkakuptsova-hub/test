from pathlib import Path

import pytest

from bot.services import drawing_selector


class DummyPixmap:
    def save(self, target):
        Path(target).write_bytes(b"png")


class DummyPage:
    def get_pixmap(self, matrix=None, alpha=False):
        return DummyPixmap()


class DummyDoc:
    def __init__(self, page_count=1):
        self.page_count = page_count

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def load_page(self, index):
        return DummyPage()


def test_select_drawing_accepts_image():
    selection = drawing_selector.select_drawing("data/temp/drawing.jpg", "Короба кондиционеров")

    assert Path(selection.selected_image_path) == Path("data/temp/drawing.jpg")
    assert selection.confidence == "high"
    assert selection.fallback_needed is False


def test_select_single_page_pdf_renders_image(monkeypatch, tmp_path):
    monkeypatch.setattr(
        drawing_selector,
        "fitz",
        type("FakeFitz", (), {"open": lambda path: DummyDoc(1), "Matrix": lambda x, y: (x, y)}),
    )
    pdf_path = tmp_path / "drawing.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 test")

    selection = drawing_selector.select_drawing(str(pdf_path), "Короба кондиционеров")

    assert selection.selected_image_path and selection.selected_image_path.endswith(".png")
    assert selection.source_page == 1
    assert selection.temp_asset is True
    Path(selection.selected_image_path).unlink()


def test_select_multi_page_pdf_requires_manager_choice(monkeypatch, tmp_path):
    monkeypatch.setattr(
        drawing_selector,
        "fitz",
        type("FakeFitz", (), {"open": lambda path: DummyDoc(3), "Matrix": lambda x, y: (x, y)}),
    )
    pdf_path = tmp_path / "drawing.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 test")

    selection = drawing_selector.select_drawing(str(pdf_path), "Короба кондиционеров")

    assert selection.selected_image_path is None
    assert selection.page_count == 3
    assert selection.fallback_needed is True


def test_select_multi_page_pdf_uses_manager_page(monkeypatch, tmp_path):
    monkeypatch.setattr(
        drawing_selector,
        "fitz",
        type("FakeFitz", (), {"open": lambda path: DummyDoc(3), "Matrix": lambda x, y: (x, y)}),
    )
    pdf_path = tmp_path / "drawing.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 test")

    selection = drawing_selector.select_drawing(str(pdf_path), "Короба кондиционеров", page_number=2)

    assert selection.selected_image_path and selection.selected_image_path.endswith(".png")
    assert selection.source_page == 2
    assert selection.confidence == "high"
    Path(selection.selected_image_path).unlink()


def test_select_pdf_rejects_out_of_range_page(monkeypatch, tmp_path):
    monkeypatch.setattr(
        drawing_selector,
        "fitz",
        type("FakeFitz", (), {"open": lambda path: DummyDoc(3), "Matrix": lambda x, y: (x, y)}),
    )
    pdf_path = tmp_path / "drawing.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 test")

    with pytest.raises(ValueError, match="outside 1..3"):
        drawing_selector.select_drawing(str(pdf_path), "Короба кондиционеров", page_number=4)
