from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import Any

import aiohttp

from .base import TTSRequest


class AivisCloudClient:
    """Aivis Cloud API client.

    Official docs expose POST /v1/tts/synthesize and require Authorization:
    Bearer <API_KEY>. Minimal payload is model_uuid + text. The API can return
    audio progressively when streaming is enabled, so the adapter yields chunks
    directly from the HTTP response.
    """

    name = "aivis_cloud"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model_uuid: str | None = None,
        base_url: str = "https://api.aivis-project.com/v1",
        timeout_sec: float = 20,
        output_format: str = "wav",
        stream: bool = True,
        chunk_size: int = 4096,
    ) -> None:
        self.api_key = api_key or os.getenv("AIVIS_CLOUD_API_KEY") or os.getenv("AIVIS_API_KEY")
        self.model_uuid = model_uuid or os.getenv("AIVIS_MODEL_UUID") or os.getenv("AIVIS_DEFAULT_MODEL_UUID")
        self.base_url = base_url.rstrip("/")
        self.timeout = aiohttp.ClientTimeout(total=timeout_sec, sock_read=timeout_sec)
        self.output_format = output_format
        self.stream = stream
        self.chunk_size = chunk_size

    async def warmup(self) -> None:
        if not self.api_key:
            raise RuntimeError("AIVIS_CLOUD_API_KEY or AIVIS_API_KEY is not set")
        if not self.model_uuid:
            raise RuntimeError("AIVIS_MODEL_UUID or AIVIS_DEFAULT_MODEL_UUID is not set")

    def build_payload(self, req: TTSRequest) -> dict[str, Any]:
        if not self.model_uuid:
            raise RuntimeError("Aivis Cloud model_uuid is not configured")
        speaking_rate = 1.0
        if req.pace == "fast":
            speaking_rate = 1.08
        elif req.pace == "slow":
            speaking_rate = 0.92

        payload: dict[str, Any] = {
            "model_uuid": req.extra.get("model_uuid", self.model_uuid),
            "text": req.text,
            "stream": req.extra.get("stream", self.stream),
            "output_format": req.extra.get("output_format", self.output_format),
            "speaking_rate": req.extra.get("speaking_rate", speaking_rate),
        }
        # Optional fields used by Aivis Cloud demo/docs. Unknown fields should be
        # removed by config if an API version rejects them.
        optional_map = {
            "speaker_uuid": "speaker_uuid",
            "style_id": "style_id",
            "emotional_intensity": "emotional_intensity",
            "tempo_dynamics": "tempo_dynamics",
            "volume": "volume",
            "line_break_silence": "line_break_silence",
            "normalization": "normalization",
            "user_dictionary_uuid": "user_dictionary_uuid",
        }
        for src_key, dst_key in optional_map.items():
            if src_key in req.extra:
                payload[dst_key] = req.extra[src_key]
        return payload

    async def synthesize_stream(self, req: TTSRequest) -> AsyncIterator[bytes]:
        await self.warmup()
        payload = self.build_payload(req)
        accept = "audio/mpeg" if str(payload.get("output_format", "wav")).lower() == "mp3" else "audio/wav"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": accept,
        }
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.post(f"{self.base_url}/tts/synthesize", headers=headers, json=payload) as resp:
                resp.raise_for_status()
                async for chunk in resp.content.iter_chunked(self.chunk_size):
                    yield chunk
