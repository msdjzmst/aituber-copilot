from __future__ import annotations


def list_audio_devices() -> list[dict]:
    """Return audio devices if sounddevice is installed, otherwise empty list."""
    try:
        import sounddevice as sd  # type: ignore
    except Exception:
        return []
    devices = sd.query_devices()
    return [dict(d) for d in devices]
