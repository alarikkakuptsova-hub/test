import pytest

from bot.config import config


def _fake_fitz_renderer(width: int = 100, height: int = 100):
    class FakePixmap:
        def __init__(self):
            self.width = width
            self.height = height
            self.samples = b"\xff\xff\xff" * width * height

    class FakePage:
        def insert_text(self, *args, **kwargs):
            return None

        def get_pixmap(self, *args, **kwargs):
            return FakePixmap()

    class FakeDoc:
        page_count = 1

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def load_page(self, index):
            return FakePage()

        def new_page(self):
            return FakePage()

        def save(self, path):
            from pathlib import Path

            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(b"%PDF-1.4 fake-rendered")

        def close(self):
            return None

    class FakeFitz:
        class Matrix:
            def __init__(self, *_args):
                pass

        @staticmethod
        def open(_path=None):
            return FakeDoc()

    return FakeFitz


@pytest.fixture
def fake_fitz_renderer():
    return _fake_fitz_renderer


@pytest.fixture(autouse=True)
def patch_admin_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "ADMIN_TELEGRAM_ID", 123456789)
