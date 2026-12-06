from __future__ import annotations

from aituber.tts.aivis_cloud import AivisCloudClient
from aituber.tts.coeiroink import CoeiroinkClient
from aituber.tts.base import TTSRequest


def test_aivis_cloud_default_format_is_pcm_wav() -> None:
    """Live playback only consumes PCM WAV. The cloud client default must match."""
    client = AivisCloudClient(api_key="k", model_uuid="model-uuid")
    payload = client.build_payload(TTSRequest(text="こんにちは"))
    assert client.output_format == "wav"
    assert payload["output_format"] == "wav"


def test_aivis_cloud_payload_minimal_and_pace() -> None:
    client = AivisCloudClient(api_key="k", model_uuid="model-uuid", stream=True, output_format="mp3")
    payload = client.build_payload(TTSRequest(text="こんにちは", pace="fast"))
    assert payload["model_uuid"] == "model-uuid"
    assert payload["text"] == "こんにちは"
    assert payload["stream"] is True
    assert payload["output_format"] == "mp3"
    assert payload["speaking_rate"] > 1.0


def test_aivis_cloud_payload_extra_overrides() -> None:
    client = AivisCloudClient(api_key="k", model_uuid="default")
    payload = client.build_payload(
        TTSRequest(
            text="テスト",
            extra={
                "model_uuid": "override",
                "speaker_uuid": "spk",
                "style_id": 2,
                "user_dictionary_uuid": "dict",
                "output_format": "wav",
            },
        )
    )
    assert payload["model_uuid"] == "override"
    assert payload["speaker_uuid"] == "spk"
    assert payload["style_id"] == 2
    assert payload["user_dictionary_uuid"] == "dict"
    assert payload["output_format"] == "wav"


def test_coeiroink_payload_matches_official_shape() -> None:
    client = CoeiroinkClient(speaker_uuid="3c37646f-3881-5374-2a83-149267990abc", style_id=0)
    payload = client.build_payload(TTSRequest(text="今日はいい天気ですね", pace="slow"))
    assert payload["speakerUuid"] == "3c37646f-3881-5374-2a83-149267990abc"
    assert payload["styleId"] == 0
    assert payload["text"] == "今日はいい天気ですね"
    assert payload["processingAlgorithm"] == "coeiroink"
    assert payload["outputSamplingRate"] == 44100
    assert payload["speedScale"] < 1.0
