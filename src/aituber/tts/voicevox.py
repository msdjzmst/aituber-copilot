from __future__ import annotations

from .aivis_local import AivisLocalClient


class VoicevoxClient(AivisLocalClient):
    """VOICEVOX Engine client.

    VOICEVOX Engine uses the same /audio_query -> /synthesis flow as
    AivisSpeech-compatible engines. Credit requirements and per-character terms
    are not enforced in code; README explains the operational requirement.
    """

    name = "voicevox"

    def __init__(self, *, base_url: str = "http://127.0.0.1:50021", speaker_id: int = 3, timeout_sec: float = 10) -> None:
        super().__init__(base_url=base_url, speaker_id=speaker_id, timeout_sec=timeout_sec)
