"""Unit tests for ``_parse_wav_header`` in :mod:`aituber.audio.player`.

The realtime player parses the WAV header from the first chunk of an
``AivisLocalClient.synthesize_stream()`` response. These tests pin the
parser's contract independent of the audio output stack so we don't
silently regress when the player file is touched.
"""
from __future__ import annotations

import struct

import pytest

from aituber.audio.player import _parse_wav_header


def _wav_header(
    *,
    audio_format: int = 1,
    channels: int = 1,
    sample_rate: int = 24000,
    bits_per_sample: int = 16,
) -> bytes:
    """Build a minimal RIFF/WAVE/fmt /data header (44 bytes)."""

    byte_rate = sample_rate * channels * bits_per_sample // 8
    block_align = channels * bits_per_sample // 8
    fmt_chunk = struct.pack(
        "<HHIIHH",
        audio_format,
        channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
    )
    return (
        b"RIFF"
        + struct.pack("<I", 36)
        + b"WAVE"
        + b"fmt "
        + struct.pack("<I", 16)
        + fmt_chunk
        + b"data"
        + struct.pack("<I", 0)
    )


def test_parse_pcm_returns_offset() -> None:
    buf = _wav_header() + b"\x00\x00" * 100
    sr, ch, bits, data_start = _parse_wav_header(buf)
    assert (sr, ch, bits, data_start) == (24000, 1, 16, 44)


def test_parse_truncated_returns_none() -> None:
    # Less than the 12-byte RIFF/WAVE preamble.
    assert _parse_wav_header(b"RIF") is None
    # Has RIFF/WAVE but not the fmt body yet — caller should wait for more bytes.
    assert _parse_wav_header(_wav_header()[:20]) is None


def test_parse_non_pcm_format_raises() -> None:
    # audio_format == 3 is IEEE float WAV. The realtime player can only push
    # 16-bit PCM through sounddevice safely, so we want a loud failure rather
    # than garbled audio when an unexpected encoding shows up.
    buf = _wav_header(audio_format=3) + b"\x00" * 8
    with pytest.raises(ValueError, match="Unsupported WAV audio format"):
        _parse_wav_header(buf)
