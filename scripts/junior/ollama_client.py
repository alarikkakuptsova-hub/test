from __future__ import annotations

from dataclasses import dataclass

import httpx

from scripts.junior.response import JuniorClientError, JuniorResponse, parse_junior_response


@dataclass(frozen=True)
class OllamaSettings:
    base_url: str = "http://localhost:11434"
    model: str = "qwen2.5:7b"
    timeout_seconds: int = 300


class OllamaClient:
    def __init__(self, settings: OllamaSettings) -> None:
        if not settings.model.strip():
            raise JuniorClientError("OLLAMA_JUNIOR_MODEL is empty")
        self.settings = settings

    def request_patch(self, prompt: str) -> JuniorResponse:
        response = self._request(prompt, use_json_format=True)
        try:
            return parse_junior_response(response)
        except JuniorClientError:
            # Some local models perform worse with Ollama's JSON grammar. Retry
            # once with a plain response and let the parser extract the object.
            response = self._request(prompt, use_json_format=False)
            return parse_junior_response(response)

    def _request(self, prompt: str, *, use_json_format: bool) -> str:
        payload = {
            "model": self.settings.model,
            "prompt": (
                "You are a junior coding agent. Return only valid JSON with "
                "summary, changed_files, patch, tests, and risks.\n\n"
                f"{prompt}"
            ),
            "stream": False,
            "keep_alive": "30s",
            "options": {
                "temperature": 0,
                "num_predict": 700,
            },
        }
        if use_json_format:
            payload["format"] = "json"

        try:
            response = httpx.post(
                f"{self.settings.base_url.rstrip('/')}/api/generate",
                json=payload,
                timeout=float(self.settings.timeout_seconds),
            )
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPError as exc:
            raise JuniorClientError(f"Ollama request failed: {exc}") from exc

        content = data.get("response")
        if not isinstance(content, str):
            raise JuniorClientError("Ollama response does not contain text")
        return content
