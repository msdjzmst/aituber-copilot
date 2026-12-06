from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import aiohttp

from .base import TTSRequest


@dataclass(slots=True)
class VoicevoxStyle:
    id: int
    name: str


@dataclass(slots=True)
class VoicevoxSpeaker:
    name: str
    speaker_uuid: str | None
    styles: list[VoicevoxStyle]
    raw: dict[str, Any]


class AivisLocalClient:
    """AivisSpeech Engine / VOICEVOX-compatible local TTS client.

    Official engines expose at least:
    - GET /speakers
    - POST /audio_query?text=...&speaker=...
    - POST /synthesis?speaker=...

    AivisSpeech Engine is VOICEVOX-compatible, but Aivis style IDs can be large;
    always read /speakers instead of hard-coding a style ID for production use.
    """

    name = "aivis_local"

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:10101",
        speaker_id: int = 888753760,
        timeout_sec: float = 10,
        chunk_size: int = 4096,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.speaker_id = speaker_id
        self.timeout = aiohttp.ClientTimeout(total=timeout_sec)
        self.chunk_size = chunk_size

    async def warmup(self) -> None:
        await self.list_speakers()

    async def list_speakers(self) -> list[VoicevoxSpeaker]:
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.get(f"{self.base_url}/speakers") as resp:
                resp.raise_for_status()
                data = await resp.json()
        return self._parse_speakers(data)

    async def create_audio_query(self, text: str, *, speaker_id: int | None = None) -> dict[str, Any]:
        params = {"text": text, "speaker": str(speaker_id if speaker_id is not None else self.speaker_id)}
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.post(f"{self.base_url}/audio_query", params=params) as resp:
                resp.raise_for_status()
                return await resp.json()

    async def synthesize(self, query: dict[str, Any], *, speaker_id: int | None = None) -> bytes:
        params = {"speaker": str(speaker_id if speaker_id is not None else self.speaker_id)}
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.post(f"{self.base_url}/synthesis", params=params, json=query) as resp:
                resp.raise_for_status()
                return await resp.read()

    async def synthesize_stream(self, req: TTSRequest) -> AsyncIterator[bytes]:
        speaker_id = int(req.extra.get("speaker_id", self.speaker_id))
        query = await self.create_audio_query(req.text, speaker_id=speaker_id)
        self._apply_common_query_overrides(query, req)
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.post(f"{self.base_url}/synthesis", params={"speaker": str(speaker_id)}, json=query) as resp:
                resp.raise_for_status()
                async for chunk in resp.content.iter_chunked(self.chunk_size):
                    yield chunk

    def _apply_common_query_overrides(self, query: dict[str, Any], req: TTSRequest) -> None:
        if req.pace == "fast":
            query["speedScale"] = min(float(query.get("speedScale", 1.0)) * 1.08, 1.5)
        elif req.pace == "slow":
            query["speedScale"] = max(float(query.get("speedScale", 1.0)) * 0.92, 0.5)

        # Allow config-driven tuning without changing pipeline code.
        for key in ("speedScale", "pitchScale", "intonationScale", "volumeScale", "prePhonemeLength", "postPhonemeLength"):
            if key in req.extra:
                query[key] = req.extra[key]

    @staticmethod
    def _parse_speakers(data: Any) -> list[VoicevoxSpeaker]:
        speakers: list[VoicevoxSpeaker] = []
        if not isinstance(data, list):
            return speakers
        for item in data:
            if not isinstance(item, dict):
                continue
            styles: list[VoicevoxStyle] = []
            for style in item.get("styles", []) or []:
                try:
                    styles.append(VoicevoxStyle(id=int(style["id"]), name=str(style.get("name", style["id"]))))
                except Exception:
                    continue
            speakers.append(
                VoicevoxSpeaker(
                    name=str(item.get("name", "")),
                    speaker_uuid=item.get("speaker_uuid"),
                    styles=styles,
                    raw=item,
                )
            )
        return speakers
