from __future__ import annotations

import asyncio
import logging

from faster_whisper import WhisperModel

from bot.config import config
from bot.locks import stt_llm_queue

logger = logging.getLogger(__name__)

try:
    model = WhisperModel(config.WHISPER_MODEL, device="cpu")
except Exception as exc:  # pragma: no cover - depends on local model availability
    logger.warning("Whisper model is unavailable during import: %s", exc)
    model = None


async def transcribe(audio_path: str) -> str:
    async with stt_llm_queue.job():
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, _transcribe_sync, audio_path)


def _transcribe_sync(audio_path: str) -> str:
    if model is None:
        raise RuntimeError("Whisper model is unavailable. Install or cache the model first.")

    segments, _info = model.transcribe(
        audio_path,
        language=config.WHISPER_LANGUAGE,
        beam_size=config.WHISPER_BEAM_SIZE,
        vad_filter=config.WHISPER_VAD_FILTER,
        initial_prompt=(
            "Заявка на расчет: балконные ограждения, ограждения для "
            "незадымляемых переходов, короба кондиционеров, длина, высота, "
            "цвет, город поставки, дата поставки, клиент, объект."
        ),
    )
    texts = [segment.text.strip() for segment in segments if segment.text.strip()]
    return " ".join(texts)
