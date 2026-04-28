from types import SimpleNamespace

import pytest

from bot.services import stt


class FakeModel:
    def __init__(self, texts):
        self.texts = texts

    def transcribe(self, _audio_path):
        segments = [SimpleNamespace(text=text) for text in self.texts]
        return segments, None


@pytest.mark.asyncio
async def test_transcribe_returns_string(monkeypatch):
    monkeypatch.setattr(stt, "model", FakeModel(["hello"]))

    result = await stt.transcribe("test.ogg")

    assert isinstance(result, str)


@pytest.mark.asyncio
async def test_transcribe_joins_segments(monkeypatch):
    monkeypatch.setattr(stt, "model", FakeModel(["hello", "world"]))

    result = await stt.transcribe("test.ogg")

    assert result == "hello world"


@pytest.mark.asyncio
async def test_transcribe_empty(monkeypatch):
    monkeypatch.setattr(stt, "model", FakeModel([]))

    result = await stt.transcribe("test.ogg")

    assert result == ""
