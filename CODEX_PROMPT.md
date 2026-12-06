# Codex 実装プロンプト

このリポジトリは、配信者操作型AItuber副操縦士のMVPです。
Python 3.11+、asyncio、SQLite、Aivis/VOICEVOX系TTS、Gemini Live、YouTube Live Chat、VTube Studio連携を前提にしています。

## 次に実装する場合の最初のPR

Phase 2: Gemini Live adapter を実装してください。

対象:

- `src/aituber/brain/gemini_live.py`
- `src/aituber/brain/gemini_response_parser.py`
- `tests/unit/test_gemini_response_parser.py`
- `tests/integration/test_gemini_live_fake_session.py`

要件:

1. `google-genai` を使う。ただしテストではFakeSessionを使い、外部APIに接続しない。
2. モデル名は `gemini-3.1-flash-live-preview`。
3. `thinkingLevel` は `minimal`。
4. 受信イベントでは `model_turn.parts` をすべて走査する。最初のpartだけ読まない。
5. text part が取れる場合は `direct_text` としてstreamする。
6. `output_transcription` がある場合はそれもstream候補にする。
7. Gemini音声そのものは配信に出さない。
8. `interrupted` を検出したら、外部callbackで `SpeechScheduler.interrupt()` を呼べるようにする。
9. `turn_complete` でchunkerの残りをflushできるようにする。
10. `send_realtime_input` でテキスト・音声・画像を送るメソッドを用意する。

重要:

- 発話本文にはFunction callingを使わない。
- フィラーは `filler/` 以下のSchedulerが扱う。
- 本応答は `JapaneseResponseChunker` に流して、句読点単位でTTSへ投入する。

---

# Additional PR: Official TTS + VTube Studio API integration

The repository now includes provider clients for these APIs:

- AivisSpeech Local Engine: `src/aituber/tts/aivis_local.py`
- VOICEVOX Engine: `src/aituber/tts/voicevox.py`
- COEIROINK v2 Engine: `src/aituber/tts/coeiroink.py`
- Aivis Cloud API: `src/aituber/tts/aivis_cloud.py`
- VTube Studio Public API: `src/aituber/vtube/vts_client.py`

Next implementation tasks:

1. Add a `TTSFactory` that builds the correct TTSRouter from `config/settings.example.yaml`.
2. Add real audio playback for WAV and MP3 streams.
   - WAV can be decoded with stdlib `wave` for first pass.
   - MP3 from Aivis Cloud requires a decoder or output via an external player/OBS route.
3. Add a real end-to-end local demo:
   - Chunk text
   - Synthesize with AivisSpeech local or VOICEVOX
   - Play through an interruptible player
   - Trigger VTube Studio happy/thinking hotkeys on playback_start
4. Keep all TTS API clients cancelable.
5. Do not route AItuber TTS audio into Gemini input.

Tests added:

- `tests/unit/test_tts_provider_payloads.py`
- `tests/unit/test_vts_client_payloads.py`

Run:

```bash
PYTHONPATH=src pytest -q tests/unit/test_tts_provider_payloads.py tests/unit/test_vts_client_payloads.py
```
