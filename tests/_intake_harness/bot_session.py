from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class TelegramCall:
    method: str
    payload: dict[str, Any]


@dataclass
class TelegramRecorder:
    calls: list[TelegramCall] = field(default_factory=list)

    def record(self, method: str, **payload: Any) -> None:
        self.calls.append(TelegramCall(method=method, payload=payload))


async def async_value(value: Any) -> Any:
    return value


class DummyBot:
    def __init__(self) -> None:
        self.sent_messages: list[tuple[int, str, dict[str, Any]]] = []

    async def send_message(self, chat_id: int, text: str, **kwargs: Any) -> None:
        self.sent_messages.append((chat_id, text, kwargs))


class FakeMessage:
    def __init__(self, user_id: int = 1, text: str | None = None) -> None:
        self.from_user = type("User", (), {"id": user_id})()
        self.text = text
        self.answers: list[tuple[str, dict[str, Any]]] = []
        self.documents: list[tuple[Any, str | None, dict[str, Any]]] = []
        self.photos: list[tuple[Any, str | None, dict[str, Any]]] = []
        self.bot = DummyBot()

    async def answer(self, text: str, **kwargs: Any) -> None:
        self.answers.append((text, kwargs))

    async def answer_document(self, document: Any, caption: str | None = None, **kwargs: Any) -> None:
        self.documents.append((document, caption, kwargs))

    async def answer_photo(self, photo: Any, caption: str | None = None, **kwargs: Any) -> None:
        self.photos.append((photo, caption, kwargs))


class FakeCallback:
    def __init__(self, data: str, message: FakeMessage | None = None, user_id: int = 1) -> None:
        self.data = data
        self.message = message
        self.from_user = type("User", (), {"id": user_id})()
        self.answers: list[tuple[str | None, dict[str, Any]]] = []

    async def answer(self, text: str | None = None, **kwargs: Any) -> None:
        self.answers.append((text, kwargs))


class DummyState:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}
        self.state: Any = None

    async def update_data(self, **kwargs: Any) -> None:
        self.data.update(kwargs)

    async def get_data(self) -> dict[str, Any]:
        return dict(self.data)

    async def get_state(self) -> Any:
        return self.state

    async def set_state(self, value: Any) -> None:
        self.state = value

    async def clear(self) -> None:
        self.data.clear()
        self.state = None
