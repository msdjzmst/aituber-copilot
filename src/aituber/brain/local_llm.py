from __future__ import annotations

import json
from collections.abc import AsyncIterator

import aiohttp


class OllamaClient:
    """Local LLM adapter.

    Default model in settings is gemma4:e4b, chosen for Apple Silicon local use.
    """

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "gemma4:e4b",
        timeout_sec: float = 8,
        temperature: float = 0.2,
        think: bool | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = aiohttp.ClientTimeout(total=timeout_sec)
        self.temperature = temperature
        # ``think`` is forwarded to Ollama's chat payload for thinking-capable
        # models (gemma4, qwen3, etc). ``False`` skips the internal reasoning
        # tokens — critical for low-latency conversational use, where the
        # ~4s thinking phase blocks the first audible token. ``None`` leaves
        # the field absent so the engine's default kicks in.
        self.think = think

    async def stream_response(
        self,
        prompt: str,
        *,
        system: str | None = None,
        images: list[str] | None = None,
    ) -> AsyncIterator[str]:
        sys_msg = system if system is not None else "日本語で短く答えてください。"
        user_msg: dict[str, object] = {"role": "user", "content": prompt}
        # Ollama vision payload: base64 ASCII strings (no `data:image/...;base64,`
        # prefix). Caller is responsible for the JPEG → base64 conversion so the
        # encode work can be moved to a thread when capturing 4K screens.
        if images:
            user_msg["images"] = images
        payload: dict[str, object] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": sys_msg},
                user_msg,
            ],
            "stream": True,
            "options": {"temperature": self.temperature},
        }
        if self.think is not None:
            payload["think"] = self.think
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.post(f"{self.base_url}/api/chat", json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.content:
                    if not line.strip():
                        continue
                    data = json.loads(line.decode("utf-8"))
                    msg = data.get("message", {}).get("content", "")
                    if msg:
                        yield msg
                    if data.get("done"):
                        break
