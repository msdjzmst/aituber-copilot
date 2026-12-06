from __future__ import annotations

from pathlib import Path

from aituber.core.config import AppConfig
from aituber.tts.aivis_cloud import AivisCloudClient
from aituber.tts.aivis_local import AivisLocalClient
from aituber.tts.coeiroink import CoeiroinkClient
from aituber.tts.factory import build_tts_client, build_tts_router
from aituber.tts.voicevox import VoicevoxClient


def test_shipped_example_cloud_tts_is_pcm_wav() -> None:
    """The example config is the live default. It must not force MP3."""
    config = AppConfig.load(Path("config/settings.example.yaml"))
    voice = config.get("tts", "voice", default={}) or {}
    client = build_tts_client("aivis_cloud", voice)
    assert isinstance(client, AivisCloudClient)
    assert client.output_format == "wav"


def test_tts_factory_builds_router_from_config() -> None:
    config = AppConfig(raw={
        "tts": {
            "primary": "aivis_local",
            "fallback_order": ["voicevox", "coeiroink", "dummy"],
            "voice": {
                "aivis_local_base_url": "http://127.0.0.1:10101",
                "aivis_local_speaker_id": 123,
                "voicevox_speaker_id": 3,
                "coeiroink_style_id": 0,
            },
        }
    })
    router = build_tts_router(config)
    assert isinstance(router.primary, AivisLocalClient)
    assert router.primary.speaker_id == 123
    assert any(isinstance(x, VoicevoxClient) for x in router.fallbacks)
    assert any(isinstance(x, CoeiroinkClient) for x in router.fallbacks)
