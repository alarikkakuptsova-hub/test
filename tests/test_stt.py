from types import SimpleNamespace

import pytest

from bot.services import stt


class FakeModel:
    def __init__(self, texts):
        self.texts = texts
        self.calls = []

    def transcribe(self, audio_path, **kwargs):
        self.calls.append((audio_path, kwargs))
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


@pytest.mark.asyncio
async def test_transcribe_uses_russian_quality_hints(monkeypatch):
    fake_model = FakeModel(["балконные ограждения"])
    monkeypatch.setattr(stt, "model", fake_model)
    monkeypatch.setattr(stt.config, "WHISPER_LANGUAGE", "ru")
    monkeypatch.setattr(stt.config, "WHISPER_BEAM_SIZE", 5)
    monkeypatch.setattr(stt.config, "WHISPER_VAD_FILTER", True)

    await stt.transcribe("test.ogg")

    _, kwargs = fake_model.calls[-1]
    assert kwargs["language"] == "ru"
    assert kwargs["beam_size"] == 5
    assert kwargs["vad_filter"] is True
    assert "незадымляемых переходов" in kwargs["initial_prompt"]
