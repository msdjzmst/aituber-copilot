from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np


log = logging.getLogger(__name__)


@dataclass(slots=True)
class VADConfig:
    threshold: float = 0.018
    min_speech_ms: int = 120
    sample_rate: int = 16000


class EnergyVAD:
    """Lightweight VAD for MVP and tests.

    It detects speech-like input based on RMS energy. Production can swap this
    for SileroVADAdapter without changing the call site.
    """

    def __init__(self, config: VADConfig | None = None) -> None:
        self.config = config or VADConfig()
        self._speech_ms = 0

    def is_speech(self, pcm_float32: np.ndarray, *, chunk_ms: int) -> bool:
        if pcm_float32.size == 0:
            return False
        rms = float(np.sqrt(np.mean(np.square(pcm_float32))))
        if rms >= self.config.threshold:
            self._speech_ms += chunk_ms
        else:
            self._speech_ms = 0
        return self._speech_ms >= self.config.min_speech_ms

    def reset(self) -> None:
        self._speech_ms = 0


class SileroVADAdapter:
    """Silero v5 VAD wrapper.

    Eager-loads the model in ``__init__`` so callers can immediately catch
    ``ImportError`` / ``RuntimeError`` and fall back to ``EnergyVAD`` before
    the first frame arrives — lazy loading would let the demo run for minutes
    before silently exploding when the user starts speaking.
    """

    def __init__(
        self,
        *,
        threshold: float = 0.55,
        min_speech_ms: int = 180,
        sample_rate: int = 16000,
    ) -> None:
        try:
            from silero_vad import load_silero_vad  # type: ignore[import-not-found]
            import torch  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ImportError(
                f"silero-vad/torch not installed: {exc}. "
                "Install with `pip install -e '.[vad]'` or set audio.vad.provider=energy"
            ) from exc
        self.threshold = threshold
        self.min_speech_ms = min_speech_ms
        self.sample_rate = sample_rate
        self._model = load_silero_vad()
        self._torch = torch  # cache module ref to avoid re-import in hot path
        self._speech_ms = 0

    def is_speech(self, pcm_float32: np.ndarray, *, chunk_ms: int) -> bool:
        if pcm_float32.size == 0:
            return False
        tensor = self._torch.from_numpy(pcm_float32)
        prob = float(self._model(tensor, self.sample_rate).item())
        if prob >= self.threshold:
            self._speech_ms += chunk_ms
        else:
            self._speech_ms = 0
        return self._speech_ms >= self.min_speech_ms

    def reset(self) -> None:
        self._speech_ms = 0
        # Silero exposes a stateful internal LSTM via reset_states; flush it so
        # a previous host utterance can't leak into the next interrupt window.
        reset_states = getattr(self._model, "reset_states", None)
        if callable(reset_states):
            reset_states()


def build_vad(config) -> EnergyVAD | SileroVADAdapter:
    """Pick a VAD provider per config.

    - ``provider="silero"`` (default) tries SileroVADAdapter; on ImportError it
      logs a WARN and falls back to EnergyVAD so the demo can still run on
      machines without torch.
    - ``provider="energy"`` skips silero entirely.

    Threshold defaults differ per provider (silero is a probability 0–1, energy
    is RMS in float32 amplitude), so the caller-supplied ``audio.vad.threshold``
    is interpreted in whichever provider's coordinate system was selected.
    """
    provider = str(config.get("audio", "vad", "provider", default="silero"))
    min_speech_ms = int(config.get("audio", "vad", "interrupt_min_speech_ms", default=180))

    if provider == "silero":
        threshold = float(config.get("audio", "vad", "threshold", default=0.55))
        try:
            return SileroVADAdapter(
                threshold=threshold,
                min_speech_ms=min_speech_ms,
                sample_rate=16000,
            )
        except ImportError as exc:
            log.warning(
                "[WARN] silero-vad unavailable (%s), falling back to EnergyVAD",
                str(exc) or "(no message)",
            )

    threshold = float(config.get("audio", "vad", "threshold", default=0.018))
    return EnergyVAD(
        VADConfig(threshold=threshold, min_speech_ms=min_speech_ms, sample_rate=16000)
    )
