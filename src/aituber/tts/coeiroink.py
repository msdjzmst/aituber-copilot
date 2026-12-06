from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import aiohttp

from .base import TTSRequest


class CoeiroinkClient:
    """COEIROINK v2 local engine client.

    Official example endpoint:
    POST http://localhost:50032/v1/synthesis
    with speakerUuid, styleId, text and synthesis parameters, returning audio/wav.
    """

    name = "coeiroink"

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:50032",
        speaker_uuid: str = "3c37646f-3881-5374-2a83-149267990abc",
        style_id: int = 0,
        timeout_sec: float = 10,
        chunk_size: int = 4096,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.speaker_uuid = speaker_uuid
        self.style_id = style_id
        self.timeout = aiohttp.ClientTimeout(total=timeout_sec)
        self.chunk_size = chunk_size

    async def warmup(self) -> None:
        # /v1/speakers is available in COEIROINK v2, but some deployments only
        # expose docs and synthesis. Try the cheap endpoint and fail if the engine
        # is clearly down; tolerate 404 for older variants.
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.get(f"{self.base_url}/v1/speakers") as resp:
                if resp.status not in {200, 404}:
                    resp.raise_for_status()

    async def list_speakers(self) -> list[dict[str, Any]]:
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.get(f"{self.base_url}/v1/speakers") as resp:
                resp.raise_for_status()
                data = await resp.json()
        return data if isinstance(data, list) else []

    def build_payload(self, req: TTSRequest) -> dict[str, Any]:
        speed = 1.0
        if req.pace == "fast":
            speed = 1.08
        elif req.pace == "slow":
            speed = 0.92
        payload: dict[str, Any] = {
            "volumeScale": req.extra.get("volumeScale", 1),
            "pitchScale": req.extra.get("pitchScale", 0),
            "intonationScale": req.extra.get("intonationScale", 1),
            "prePhonemeLength": req.extra.get("prePhonemeLength", 0),
            "postPhonemeLength": req.extra.get("postPhonemeLength", 0),
            "outputSamplingRate": req.extra.get("outputSamplingRate", 44100),
            "sampledIntervalValue": req.extra.get("sampledIntervalValue", 0),
            "adjustedF0": req.extra.get("adjustedF0", []),
            "processingAlgorithm": req.extra.get("processingAlgorithm", "coeiroink"),
            "speakerUuid": req.extra.get("speakerUuid", self.speaker_uuid),
            "styleId": req.extra.get("styleId", self.style_id),
            "text": req.text,
            "prosodyDetail": req.extra.get("prosodyDetail", []),
            "speedScale": req.extra.get("speedScale", speed),
        }
        if "startTrimBuffer" in req.extra:
            payload["startTrimBuffer"] = req.extra["startTrimBuffer"]
        if "endTrimBuffer" in req.extra:
            payload["endTrimBuffer"] = req.extra["endTrimBuffer"]
        return payload

    async def synthesize_stream(self, req: TTSRequest) -> AsyncIterator[bytes]:
        payload = self.build_payload(req)
        headers = {"accept": "audio/wav", "Content-Type": "application/json"}
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.post(f"{self.base_url}/v1/synthesis", headers=headers, json=payload) as resp:
                resp.raise_for_status()
                async for chunk in resp.content.iter_chunked(self.chunk_size):
                    yield chunk
