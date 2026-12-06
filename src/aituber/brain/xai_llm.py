from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator

import aiohttp

DEFAULT_XAI_BASE_URL = "https://api.x.ai/v1"
DEFAULT_XAI_MODEL = "grok-4.20-non-reasoning"


class XAIClient:
    """Grok adapter over xAI's OpenAI-compatible chat completions API.

    Same ``stream_response`` contract as ``OllamaClient`` so the demo loop can
    swap engines from settings. The default is a non-reasoning model: a live
    co-host needs the first token fast, and reasoning tokens delay it.
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str = DEFAULT_XAI_BASE_URL,
        model: str = DEFAULT_XAI_MODEL,
        timeout_sec: float = 30,
        temperature: float = 0.2,
    ) -> None:
        self.api_key = api_key or os.getenv("XAI_API_KEY")
        if not self.api_key:
            raise RuntimeError("XAI_API_KEY is not set")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = aiohttp.ClientTimeout(total=timeout_sec)
        self.temperature = temperature

    async def stream_response(
        self,
        prompt: str,
        *,
        system: str | None = None,
        images: list[str] | None = None,
    ) -> AsyncIterator[str]:
        sys_msg = system if system is not None else "日本語で短く答えてください。"
        # Callers pass screen captures as bare base64 JPEG (Ollama's format);
        # xAI wants them as data URLs inside a content list.
        content: str | list[dict[str, object]] = prompt
        if images:
            content = [{"type": "text", "text": prompt}] + [
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}
                for b64 in images
            ]
        payload: dict[str, object] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": content},
            ],
            "stream": True,
            "temperature": self.temperature,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.post(
                f"{self.base_url}/chat/completions", json=payload, headers=headers
            ) as resp:
                resp.raise_for_status()
                async for raw in resp.content:
                    line = raw.decode("utf-8").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:") :].strip()
                    if data == "[DONE]":
                        break
                    for choice in json.loads(data).get("choices", []):
                        text = (choice.get("delta") or {}).get("content")
                        if text:
                            yield text
