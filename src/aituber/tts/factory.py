from __future__ import annotations

from typing import Any

from aituber.core.config import AppConfig

from .aivis_cloud import AivisCloudClient
from .aivis_local import AivisLocalClient
from .base import TTSClient
from .coeiroink import CoeiroinkClient
from .dummy import DummyTTSClient
from .router import TTSRouter
from .voicevox import VoicevoxClient


def build_tts_client(provider: str, voice_config: dict[str, Any]) -> TTSClient:
    if provider == "aivis_cloud":
        return AivisCloudClient(
            model_uuid=voice_config.get("aivis_cloud_model_uuid"),
            base_url=voice_config.get("aivis_cloud_base_url", "https://api.aivis-project.com/v1"),
            output_format=voice_config.get("aivis_cloud_output_format", "mp3"),
            stream=bool(voice_config.get("aivis_cloud_stream", True)),
        )
    if provider == "aivis_local":
        return AivisLocalClient(
            base_url=voice_config.get("aivis_local_base_url", "http://127.0.0.1:10101"),
            speaker_id=int(voice_config.get("aivis_local_speaker_id", 888753760)),
        )
    if provider == "voicevox":
        return VoicevoxClient(
            base_url=voice_config.get("voicevox_base_url", "http://127.0.0.1:50021"),
            speaker_id=int(voice_config.get("voicevox_speaker_id", 3)),
        )
    if provider == "coeiroink":
        return CoeiroinkClient(
            base_url=voice_config.get("coeiroink_base_url", "http://127.0.0.1:50032"),
            speaker_uuid=voice_config.get("coeiroink_speaker_uuid", "3c37646f-3881-5374-2a83-149267990abc"),
            style_id=int(voice_config.get("coeiroink_style_id", 0)),
        )
    if provider == "dummy":
        return DummyTTSClient()
    raise ValueError(f"Unknown TTS provider: {provider}")


def build_tts_router(config: AppConfig) -> TTSRouter:
    primary_name = config.get("tts", "primary", default="aivis_local")
    fallback_names = config.get("tts", "fallback_order", default=["voicevox", "coeiroink", "dummy"])
    voice_config = config.get("tts", "voice", default={}) or {}
    primary = build_tts_client(primary_name, voice_config)
    fallbacks = [build_tts_client(name, voice_config) for name in fallback_names if name != primary_name]
    return TTSRouter(primary=primary, fallbacks=fallbacks)
