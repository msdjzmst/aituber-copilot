from __future__ import annotations

from aituber.core.config import AppConfig
from aituber.tts.aivis_local import AivisLocalClient
from aituber.tts.coeiroink import CoeiroinkClient
from aituber.tts.factory import build_tts_router
from aituber.tts.voicevox import VoicevoxClient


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
