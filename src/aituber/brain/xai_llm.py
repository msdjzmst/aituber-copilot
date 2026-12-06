from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator

import aiohttp

DEFAULT_XAI_BASE_URL = "https://api.x.ai/v1"
DEFAULT_XAI_MODEL = "grok-4.20-non-reasoning"


class XAIClient:
    """Grok adapter over xAI's Responses API (`POST /v1/responses`).

    Chat Completions (`/v1/chat/completions`) is legacy. This client keeps the
    same ``stream_response`` contract as ``OllamaClient`` so the demo can swap
    engines from settings. Default model stays non-reasoning for first-token
    latency on a live co-host. ``store`` defaults to False so stream turns are
    not retained server-side.
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str = DEFAULT_XAI_BASE_URL,
        model: str = DEFAULT_XAI_MODEL,
        timeout_sec: float = 30,
        temperature: float = 0.2,
        store: bool = False,
    ) -> None:
        self.api_key = api_key or os.getenv("XAI_API_KEY")
        if not self.api_key:
            raise RuntimeError("XAI_API_KEY is not set")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = aiohttp.ClientTimeout(total=timeout_sec)
        self.temperature = temperature
        self.store = store

    async def stream_response(
        self,
        prompt: str,
        *,
        system: str | None = None,
        images: list[str] | None = None,
    ) -> AsyncIterator[str]:
        sys_msg = system if system is not None else "日本語で短く答えてください。"
        if images:
            user_content: str | list[dict[str, object]] = [
                {"type": "input_text", "text": prompt},
                *[
                    {
                        "type": "input_image",
                        "image_url": f"data:image/jpeg;base64,{b64}",
                    }
                    for b64 in images
                ],
            ]
        else:
            user_content = prompt
        payload: dict[str, object] = {
            "model": self.model,
            "input": [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": user_content},
            ],
            "stream": True,
            "temperature": self.temperature,
            "store": self.store,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.post(
                f"{self.base_url}/responses", json=payload, headers=headers
            ) as resp:
                resp.raise_for_status()
                async for event in _iter_sse_json(resp.content):
                    etype = event.get("type")
                    if etype == "response.output_text.delta":
                        delta = event.get("delta")
                        if isinstance(delta, str) and delta:
                            yield delta
                    elif etype == "response.completed":
                        break


async def _iter_sse_json(content: aiohttp.StreamReader) -> AsyncIterator[dict[str, object]]:
    """Yield JSON objects from SSE ``data:`` lines until the stream ends."""
    buffer = ""
    async for raw in content:
        buffer += raw.decode("utf-8")
        while "\n" in buffer:
            line, buffer = buffer.split("\n", 1)
            line = line.strip()
            if not line.startswith("data:"):
                continue
            data = line[len("data:") :].strip()
            if not data or data == "[DONE]":
                continue
            try:
                parsed = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                yield parsed
