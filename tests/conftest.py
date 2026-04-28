import pytest

from bot.config import config


@pytest.fixture(autouse=True)
def patch_admin_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "ADMIN_TELEGRAM_ID", 123456789)
