#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from aituber.tts import AivisCloudClient, AivisLocalClient, CoeiroinkClient, TTSRequest, VoicevoxClient


def build_client(args):
    if args.provider == "aivis_local":
        return AivisLocalClient(base_url=args.base_url or "http://127.0.0.1:10101", speaker_id=args.speaker_id)
    if args.provider == "voicevox":
        return VoicevoxClient(base_url=args.base_url or "http://127.0.0.1:50021", speaker_id=args.speaker_id)
    if args.provider == "coeiroink":
        return CoeiroinkClient(base_url=args.base_url or "http://127.0.0.1:50032", speaker_uuid=args.speaker_uuid, style_id=args.style_id)
    if args.provider == "aivis_cloud":
        return AivisCloudClient(model_uuid=args.model_uuid, output_format=args.output_format, stream=True)
    raise ValueError(args.provider)


async def main_async() -> None:
    parser = argparse.ArgumentParser(description="Probe official/local TTS APIs and save synthesized audio.")
    parser.add_argument("--provider", choices=["aivis_local", "voicevox", "coeiroink", "aivis_cloud"], required=True)
    parser.add_argument("--text", default="〇〇さん、こんばんは。来てくれてありがとうございます。")
    parser.add_argument("--out", default="tts_probe_output.wav")
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--speaker-id", type=int, default=3)
    parser.add_argument("--speaker-uuid", default="3c37646f-3881-5374-2a83-149267990abc")
    parser.add_argument("--style-id", type=int, default=0)
    parser.add_argument("--model-uuid", default=None)
    parser.add_argument("--output-format", default="mp3", choices=["mp3", "wav"])
    parser.add_argument("--pace", default="normal", choices=["fast", "normal", "slow"])
    args = parser.parse_args()

    client = build_client(args)
    chunks: list[bytes] = []
    async for chunk in client.synthesize_stream(TTSRequest(text=args.text, pace=args.pace)):
        chunks.append(chunk)
    out = Path(args.out)
    out.write_bytes(b"".join(chunks))
    print(f"saved {out} ({out.stat().st_size} bytes) using {args.provider}")


if __name__ == "__main__":
    asyncio.run(main_async())
