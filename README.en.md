**Language / 言語:** [日本語](README.md) | [English](README.en.md)

# AItuber Copilot MVP

This repository is an MVP skeleton for an **AItuber co-host** that the streamer operates.

The demo can poll YouTube Live comments, talk through Ollama or xAI, speak with Aivis and VOICEVOX TTS, play audio with sounddevice, drive VTube Studio, run Silero VAD, and play fillers. The Gemini Live production connection is a stub. Memory DB and running-gag (天丼) code exist, and the demo main path does not write them.

External API connections are split into adapters. You can swap the conversation engine, TTS, and avatar in config.

---

## 1. Current status

**Available in the demo (implemented)**

- Async `EventBus`
- State machine `StateMachine`
- Interruptible player `InterruptibleMemoryAudioPlayer`. Demo playback uses `RealtimeSoundDevicePlayer` (sounddevice)
- `JapaneseResponseChunker` for streaming Japanese TTS
- TTS abstraction, router, local Aivis and VOICEVOX clients, Dummy TTS, and the Aivis Cloud client `aivis_cloud.py`
- Filler engine
  - Filler choice `FillerPolicy` (what the demo calls)
  - Filler library
  - Non-overlapping filler and answer playback `SpeechScheduler`
- SQLite memory DB
  - Event log
  - Viewer profiles
  - Stream attendance
  - Memory cards
  - Running-gag candidates `running_gags`
  - comedy opportunity
- Comment selection `CommentSelector`
- Screenshot `ScreenRingBuffer` (the class exists. Demo screen comments are a single capture. See §6.11)
- Minimal Comedy Engine
- Ollama local LLM adapter
- xAI (Grok) adapter `xai_llm.py` (`local_llm.provider: xai`. See §6.4)
- Production YouTube Live Chat polling `youtube_stream.py` (`liveChatMessages.list`, `--youtube`)
- VTube Studio auth plus hotkey and parameter control `vts_client.py` (`--vtube`)
- Silero VAD `SileroVADAdapter`. If the import fails, `build_vad` falls back to Energy VAD
- Unit and integration tests

`StateMachine`, `InterruptibleMemoryAudioPlayer`, `SpeechScheduler`, `CommentSelector`, `ComedyEngine`, and the SQLite repos have code and tests. `python -m aituber.demo` uses `RealtimeSoundDevicePlayer`, `FillerPolicy`, and in-session comment tracking. It does not write the memory DB (§6.5).

**Stub or not implemented (production path is unfinished)**

- Gemini Live production connect and stream. `connect` in `gemini_live.py` only sets a connected flag. `stream_text_response` raises `NotImplementedError`.
- OS-level macOS hotkey capture. `HotkeyController` in `hotkeys.py` is a command-dispatch placeholder.

**Known gaps (in progress or product holes)**

- Super Chat, stickers, and memberships get no special handling. The code reads `message_type`, and the filter does not reject by type.
- YouTube OAuth and private chat are not supported. The demo reads public live chat with an API key.
- The comment blocklist `NG_WORDS` is empty. There is no config path for it.
- Memory counters across streams are unfinished. `viewer_profiles.total_streams_seen` stays at the insert value `1`. `running_gags.use_count_stream` does not reset when the stream changes.
- xAI still uses legacy Chat Completions (`/v1/chat/completions`).

---

## 2. Technical direction

### 2.1 Role split

```text
Gemini 3.1 Flash Live Preview
  → 会話脳。音声・画像・文脈理解。

AivisSpeech / VOICEVOX / Aivis Cloud API
  → 声帯。アニメ声・キャラ声で配信に出す。

VTube Studio
  → 身体。Live2D表示、表情、口パク。

SQLite
  → 記憶。配信内メモリ、視聴者記憶、天丼、前回配信の持ち越し。

Ollama + Gemma 4 E4B
  → ローカル補助脳。メモリ抽出、フィラー選択、fallback会話など。
```

The split above is the target. The Japanese labels mean conversation brain, voice, body, memory, and local helper brain. The demo conversation engine today is Ollama or xAI (§6.4, §6.5). The Gemini Live production connection is a stub (§1).

### 2.2 First-choice local LLM

The example config sets `local_llm.model` to `qwen3.5:4b` (§6.5). `gemma4:e4b` is the light candidate.

Reasons.

- Google released official Gemma 4 on 31 March 2026 in E2B, E4B, 26B A4B, and 31B sizes.
- Gemma 4 is an open model that advertises text and image input, a long context, and support for more than 140 languages.
- Ollama `gemma4:e4b` is light. A Mac Studio M4 Max with 128 GB has room for it.
- Prefer low latency, a small model, and stability over peak quality for the local LLM. Making Gemini Live the conversation brain is the target, and that connection is not wired yet (§1).

Setup example.

```bash
brew install ollama
ollama serve
ollama pull gemma4:e4b
```

For higher quality, try `gemma4:26b`. For a still smaller model, try `gemma4:e2b`.

---

## 3. Architecture

### 3.1 Real-time conversation pipeline

```text
Host Mic / Hotkey
  ↓
Gemini Live or Local LLM
  ↓ text stream / output transcription
JapaneseResponseChunker
  ↓ 句読点単位でflush
TTSRouter
  ↓ Aivis Cloud / AivisSpeech / VOICEVOX
SpeechScheduler
  ↓ fillerとanswerの非重複制御
AudioPlayer
  ↓
OBS + VTube Studio
```

The chunker flushes on punctuation. `SpeechScheduler` keeps filler and answer from playing at the same time. The demo path today uses the local LLM, not Gemini Live (§1).

### 3.2 Hiding latency with fillers

```text
配信者発話終了
  ↓
Geminiへ本応答リクエスト
  ↓
本応答がまだ来ていない & 予測遅延が長い
  ↓
事前生成フィラー再生
  ↓
フィラー中に本応答TTSを裏で準備
  ↓
フィラー終了後、80〜150ms空けて本応答再生
```

The stages are: streamer stops talking, request the real answer, the answer is still missing and the predicted delay is long, play a pre-rendered filler, prepare answer TTS during the filler, then start the answer 80 to 150 ms after the filler ends.

Example.

```text
AItuber: 画面見ますね。
AItuber: 右前方から来たように見えます。
```

With this shape, a Gemini plus external TTS setup can still sound like the AI answered at once. The lines above are sample Japanese speech ("I'll look at the screen." then "It looks like it came from the front right.").

### 3.3 Memory pipeline

```text
YouTube Comment / Host Transcript / AI Utterance / Game State
  ↓
Event Log
  ↓
Memory Extractor
  ↓
Memory Cards / Viewer Profiles / Running Gags
  ↓
Memory Retriever
  ↓
Active Context Top 3〜5
  ↓
Geminiへ必要分だけ注入
```

The design does not send the full log to Gemini every turn. An external DB compresses memory and passes only the context the turn needs, at low latency. The last line means "inject only what Gemini needs." The demo does not write this DB (§6.5). Counters across streams are unfinished (§1).

### 3.4 YouTube comment read-aloud

```text
YouTube Live Chat
  ↓
LiveComment normalize
  ↓
Safety filter
  ↓
Viewer memory update
  ↓
CommentSelector
  ↓
TTS
  ↓
active_comment更新
```

The last line updates `active_comment`. The demo poll path is §6.12. `CommentSelector` is not what the demo calls (§1).

Initial priority.

1. Someone commenting for the first time on this stream
2. A return visitor, a regular, or someone who has been away
3. A question to the streamer
4. A comment about the current game
5. Several people on the same topic
6. A funny retort
7. A normal greeting

---

## 4. Directory layout

```text
src/aituber/
  core/       EventBus, StateMachine, metrics, config
  audio/      player, VAD, input placeholder
  tts/        chunker, router, Aivis/VOICEVOX clients, queue
  filler/     filler library, policy, scheduler
  brain/      Gemini Live stub, Ollama local LLM, xAI, prompts, context builder
  comments/   YouTube comment model, safety, selector, formatter
  screen/     screenshot capture, ring buffer, JPEG encoder
  memory/     SQLite schema, repos, retriever, extractor
  comedy/     comedy mode, running gag suggestion, save/block bit
  vtube/      VTube Studio WebSocket client
  control/    hotkey command abstraction
```

---

## 5. Setup

```bash
cd aituber_copilot
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
```

On macOS, start the AivisSpeech or VOICEVOX engine before you use it.

AivisSpeech Local Engine example.

```bash
# AivisSpeechアプリまたはEngineを起動して 127.0.0.1:10101 を待機させる
curl http://127.0.0.1:10101/speakers
```

The comment says to start the AivisSpeech app or engine and wait on `127.0.0.1:10101`.

VOICEVOX example.

```bash
# VOICEVOX Engineを起動して 127.0.0.1:50021 を待機させる
curl http://127.0.0.1:50021/speakers
```

The comment says to start VOICEVOX Engine and wait on `127.0.0.1:50021`.

Initialize the DB.

```bash
aituber-copilot --config config/settings.example.yaml --init-db
```

Tests.

```bash
pytest -q
```

Pytest plugin autoload was slow in the environment used to build the ZIP, so that build was checked with the command below.

```bash
PYTHONPATH=src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
python -S -c "import sys; sys.path.append('/opt/pyvenv/lib/python3.13/site-packages'); import pytest; raise SystemExit(pytest.main(['-q','-p','pytest_asyncio.plugin','tests']))"
```

Result.

```text
16 passed
```

---

## 6. Configuration

Copy `config/settings.example.yaml` and use the copy.

```bash
cp config/settings.example.yaml config/settings.yaml
```

Important settings.

```yaml
local_llm:
  provider: "ollama"
  base_url: "http://127.0.0.1:11434"
  model: "qwen3.5:4b"

tts:
  primary: "aivis_local"
  voice:
    aivis_local_base_url: "http://127.0.0.1:10101"
    aivis_local_speaker_id: 888753760

filler:
  enabled: true
  min_expected_latency_ms: 700
  global_cooldown_sec: 20
```

---

## 6.4 Using Grok as the conversation engine (xAI API)

You can move conversation and screen comments from local Ollama to Grok.

```bash
export XAI_API_KEY=...   # https://console.x.ai で発行
```

The comment says to create the key at that console.

```yaml
local_llm:
  provider: "xai"          # 会話を Grok に
vision:
  provider: "xai"          # 画面コメントも Grok に (省略時は local_llm.provider と同じ)
xai:
  model: "grok-4.20-non-reasoning"
```

The comments set conversation to Grok, and screen comments to Grok. If you omit `vision.provider`, it follows `local_llm.provider`.

- Live banter depends on the speed of the first word, so the default model does not reason. The same model accepts images, so screen comments use it too.
- The client calls xAI's OpenAI-compatible chat completions (`/v1/chat/completions`, SSE) as they are, so there is no extra dependency. The implementation is `src/aituber/brain/xai_llm.py`. This is still the legacy Chat Completions API (§1).
- With `provider: "xai"`, startup skips the Ollama health check. If the key is missing, startup stops.

## 6.5 Running the demo (Phase 1 check)

`python -m aituber.demo` starts the vertical slice **stdin, then Ollama, then Chunker, then AivisSpeech, then sounddevice**. Phase 1 reaches real audio output.

### Prerequisites

1. Start **AivisSpeech Local Engine** and leave it listening at `http://127.0.0.1:10101`.
2. Pull an LLM into **Ollama** so it matches `local_llm.model`:
   ```bash
   ollama pull qwen3.5:4b   # 既定。低レイテンシ + 指示追従が強い
   # 代替: ollama pull gemma4:e2b   (vision 対応・自己同定は安定)
   ```
   The comments say `qwen3.5:4b` is the default (low latency, follows instructions), and `gemma4:e2b` is the alternative (vision, more stable self-identification).
3. Install dependencies. The `audio` extra installs sounddevice:
   ```bash
   pip install -e '.[dev,audio]'
   ```

### Start

```bash
python -m aituber.demo
```

Expected startup log:

```
[INFO] Ollama OK (model=qwen3.5:4b)
[INFO] AivisSpeech OK (speakers=N)
[INFO] sounddevice OK (output device=...)
[INFO] Ollama warmup done (...ms, ... tokens discarded)
[INFO] TTS warmup done (...ms, ... chunks discarded)
[INFO] Ready. Type a message and press Enter. Ctrl+C to interrupt, Ctrl+D to quit.
>
```

### Controls

- Type one line and press Enter to run one turn.
- During playback, **Ctrl+C** stops the audio within 200 ms and returns to the prompt.
- **Ctrl+D** quits.

### Pipeline

Three stages (LLM, TTS, Player) run in parallel on `asyncio.Queue`, so TTS for sentence 2 starts while sentence 1 is still playing.

```
stdin → OllamaClient.stream_response (think=false で即時)
       → JapaneseResponseChunker  (句読点単位)
       → asyncio.Queue [text]
       → AivisLocalClient.synthesize_stream  (WAV stream)
       → asyncio.Queue [bytes[]]
       → RealtimeSoundDevicePlayer  (持続 OutputStream で seamless)
       → 物理スピーカー
```

`think=false` returns tokens immediately. The chunker splits on punctuation. The player keeps one `OutputStream` open so playback has no gap. The last line is the physical speaker.

### Design choices

| Item | Value or effect |
|---|---|
| `local_llm.think: false` | Turns off thinking mode on gemma4 and qwen3, which shortens time to first token by about 4 seconds |
| Ollama and TTS warmup at startup | Absorbs cold start (GPU model load) outside a live turn |
| Persistent `OutputStream` on `RealtimeSoundDevicePlayer` | Removes the 50 to 200 ms open and close gap between chunks |
| `tts.voice.speed_scale: 1.3` | Faster than default AivisSpeech. 1.0 sounds long |
| `tts.voice.pre_phoneme_length / post_phoneme_length: 0.0` | Removes silence before and after each chunk |

### Ctrl+C behavior

`asyncio.add_signal_handler` catches SIGINT and calls `interrupt_event.set()`.

- **During a turn:** `player.stop_now("user_interrupt")` aborts the `OutputStream`, the turn task is cancelled, and the prompt returns.
- **At the input prompt** (waiting on stdin at `> `): only `interrupt_event.set()` runs. `asyncio.to_thread(input, ...)` is not interrupted, so the prompt keeps waiting. To quit while typing, press **Ctrl+D**. Phase 1 only requires Ctrl+C during a turn. Phase 2 can improve the prompt case.

### Known limits

These items were out of scope for Phase 1. For items that are wired now, follow the section named in the bullet.

- **Vision:** `qwen3.5:4b` vision is wired in Phase 2.5 (screen capture, then a vision LLM, then a spoken comment). See §6.11.
- **Mic input, VAD, and interrupting on host speech:** wired in Phase 2.4 (silero-vad, barge-in, idle filler). See §6.10.
- **VTube Studio:** lip sync through BlackHole plus the plugin API is Phase 1.5.
- **Memory DB:** the schema exists. The demo flow does not write it (Phase 3).
- **Fillers:** the demo does not call `SpeechScheduler`. Playback uses `FillerPolicy` and pre-rendered bytes (§6.9).
- **Qwen3.5:4b self-identification:** it hallucinates. Asked to introduce itself, it may claim to be Gemma. On stream, a character system prompt is expected to override that.
- **First Ollama warmup:** a cold model load takes 3 to 15 seconds. Later loads are under 1 second. Do this before the stream starts.

---

## 6.6 VTube Studio integration (Phase 1.5)

`--vtube` connects to the VTube Studio Plugin API, authenticates as a plugin, and lists hotkeys. Lip sync is **handled by VTS through BlackHole 2ch**, so this code does not drive the mouth. The policy is to not call `set_mouth_open()` or `inject_parameters()`.

### Prerequisites

- Install BlackHole 2ch and set up a Multi-Output Device. Steps are in `docs/vtube-studio-setup.md`.
- In VTS, turn **Allow Plugin API access** on. The default listen port is 8001.
- On the model you use (for example 桃瀬ひより), run AUTO SETUP, and set the **`Mouth Open` Input to `VoiceVolumePlusMouthOpen`**. This is the step people miss most often.

### Start

```bash
~/.venv/bin/python3 -m aituber.demo --vtube
```

Without `--vtube`, behavior matches Phase 1 and the VTS connection is skipped. `vtube.enabled: true` in config enables it without the flag. The CLI flag is OR-ed with the config value.

### First launch

```
[INFO] VTube Studio connecting to ws://127.0.0.1:8001 ...
[INFO] VTube Studio: requesting authentication token (approve in VTS UI within 30s)
```

VTS shows an **Allow Plugin** dialog. Approve it within 30 seconds.

```
[INFO] VTube Studio: token saved to ./data/vtube_studio_token.txt
[INFO] VTube Studio: authenticated as plugin "AItuber Controller"
[INFO] VTube Studio: 4 hotkeys available
        - hk_smile (ToggleExpression: smile.exp3.json)
        - ...
```

### Later launches

The saved token in `data/vtube_studio_token.txt` authenticates immediately. The `requesting authentication token` log does not appear.

### Reset the token

```bash
rm data/vtube_studio_token.txt
```

Also revoke that plugin in VTS under `Settings → API Settings → Plugins`.

### Graceful degradation

If VTS is not running, the Plugin API is off, or approval times out, the demo **keeps going**:

```
[WARN] VTube Studio connection failed: ... (continuing without VTS)
```

A failed `--vtube` connection does not stop the main path. stdin, Ollama, AivisSpeech, and audio output keep running, and audio still plays through BlackHole.

### Known limits

- **Lip sync is BlackHole only.** If the Live2D `Mouth Open` input is not `VoiceVolumePlusMouthOpen`, the mouth does not move. See the "biggest pitfall" section in `docs/vtube-studio-setup.md`.
- **The token request times out at 30 seconds.** Raise `vtube.auth_timeout_sec` to extend it.

---

## 6.7 Expression switching (Phase 2.1)

While `--vtube` is connected, an LLM tag such as `<emotion>happy</emotion>` is mapped to a hotkey ID and triggers that VTS hotkey. The tag is stripped before TTS, so it is not spoken.

### How it works

1. At startup the demo embeds the keys of `vtube.emotion_hotkeys` (default `happy`, `surprised`, `thinking`, `apology`) in the system prompt and tells the LLM how to use the tags.
2. `EmotionTagExtractor` watches the LLM stream delta by delta and pulls out `<emotion>label</emotion>`. A tag split across tokens is buffered.
3. If the label is in `emotion_hotkeys`, the demo calls `vts.set_expression_by_emotion(label, mapping=emotion_hotkeys)`.
4. Only the text with the tag removed goes to `JapaneseResponseChunker`, then TTS, then audio output.

### Configuration

```yaml
vtube:
  emotion_hotkeys:        # キーは LLM が出すラベル、値は VTS の hotkey ID
    happy: "happy"
    surprised: "surprised"
    thinking: "thinking"
    apology: "apology"
  emotion_cooldown_sec: 3 # 同じ emotion を連発した時のクールダウン (秒)
```

The comment says keys are labels the LLM emits, and values are VTS hotkey IDs. `emotion_cooldown_sec` is the cooldown, in seconds, when the same emotion repeats.

**How to set `emotion_hotkeys` values:** start `python -m aituber.demo --vtube`. The log prints `4 hotkeys available` and the list. Paste each `hotkeyID` into the config value. If the ID does not match, you only get `[WARN] emotion trigger failed: APIError ...` and the expression does not change. The turn continues.

### Log example

```
[INFO] system prompt: 152 chars (emotions=['happy', 'surprised', 'thinking', 'apology'])
...
[EMOTION] triggered happy -> hotkey hk_smile
[EMOTION] happy skipped (cooldown)        # 連発を 3 秒以内に出した時
[EMOTION] angry ignored (not in emotion_hotkeys)  # config に無いラベルを LLM が出した時
```

The comments mean the same emotion fired again within 3 seconds, or the LLM emitted a label that is not in config.

### Graceful degradation

- Without `--vtube`, or if VTS is not connected, `<emotion>` tags in the LLM output are ignored. They are not sent to TTS.
- If the hotkey ID does not exist in VTS, the turn continues after a WARN log.
- If the LLM emits no tag in a turn, only the normal speech pipeline runs. `qwen3.5:4b` tends to emit tags. That is not guaranteed.

### Known limits

- If the **same label repeats in one turn**, only the first one triggers. `emotion_cooldown_sec` sets the gap.
- Other tags such as `<pace>` are not supported. That is a separate task inside Phase 2.
- Behavior depends on the model. If tags are unstable, switch `local_llm.model` to a model that follows instructions more closely.

---

## 6.8 TTS fallback (Phase 2.2)

If the engine named by `tts.primary` (default `aivis_local`) is down or raises, the router tries the next engine in `tts.fallback_order`. A sudden AivisSpeech stop during a stream does not kill the speech process.

### Behavior

1. Call `synthesize_stream` on the primary.
2. An exception or a 0-byte response counts as failure.
3. Try the next fallback, in `tts.fallback_order` order.
4. If every engine fails, raise `RuntimeError`.
5. If `dummy` is last in `fallback_order`, the speech process does not stop. The bytes are silence, and the turn still finishes.

### Configuration

```yaml
tts:
  primary: "aivis_local"
  fallback_order:
    - "voicevox"
    - "coeiroink"
    - "dummy"
```

### Log example

```
[INFO] TTS router: primary=aivis_local, fallbacks=[voicevox, coeiroink, dummy]
[INFO] TTS router warmup OK: clients=['aivis_local', 'dummy']
[INFO] TTS warmup done (180ms, 12 chunks discarded, used=aivis_local)
...
[WARN] TTS aivis_local failed: Cannot connect to host 127.0.0.1:10101, falling back to voicevox
[TTS] voicevox synth 320ms, 48KB
```

### Design tradeoffs

- The router uses atomic synth. It **collects every chunk of one sentence, then yields**. That removes the case where the primary dies mid-sentence, fallback starts, and the same sentence plays twice.
- This gives up Aivis Cloud HTTP byte streaming, which can emit the first audio in the first few tens of milliseconds. The demo already collects one sentence of bytes in `tts_worker` before it hands them to the player, so **time to playback start does not change**.
- One sentence uses about 50 to 200 KB. That is fine in practice.
- `CancelledError` (user Ctrl+C and similar) is not a fallback. It propagates at once. An interrupt stays an interrupt.

### Health check at startup

`router.warmup()` **tries every client in order**. Startup continues if one client is alive. Only when every client fails does it log `[ERROR] TTS router health check failed` and exit with code 2. If `dummy` is in `fallback_order`, this exit does not happen in practice.

---

## 6.9 Fillers (Phase 2.3)

If the LLM first token does not arrive within `filler.min_expected_latency_ms` (default 700 ms), the demo plays a filler clip pre-rendered at startup (for example 「えーっと…」 or 「画面見ますね」) so the dead gap is gone.

### How it works

1. At startup, load `FillerClip` entries from `assets/fillers/fillers.example.json`.
2. Synthesize each clip `text` through the TTS router and keep the bytes in memory (about 200 KB).
3. At turn start, call the LLM stream and wait 700 ms for the first delta. `drain_task` keeps receiving in the background.
4. If 700 ms pass with no token, `FillerPolicy.decide()` checks cooldown and state.
5. If playback is allowed, send the pre-rendered bytes to the player. `drain_task` keeps queuing the rest of the LLM stream.
6. `play_worker` waits once for the filler to finish, then plays answer chunks. Filler and answer stay in series.

### Configuration

```yaml
filler:
  enabled: true                       # false で完全 OFF (Phase 2.2 互換)
  library_path: "assets/fillers/fillers.example.json"
  min_expected_latency_ms: 700        # この時間 first token が来なければ filler 発火
  global_cooldown_sec: 20             # 全フィラー共通のクールダウン
```

Comments: `false` turns the feature fully off (Phase 2.2 compatible). Fire a filler if the first token misses that wait. `global_cooldown_sec` is the cooldown shared by every filler.

### Log example

```
[INFO] Filler: pre-rendered 5/5 clips (243KB total, used=aivis_local, 1820ms)
...
> ゲームの感想と今日の天気を教えて
[LLM] streaming...
[FILLER] decision=selected
[FILLER] playing normal_thinking_001 (620ms)
[LLM] first token in 920ms
[CHUNK] "そうですね、楽しかったです。"
[TTS] aivis_local synth 410ms, 162KB
[AUDIO] playback_start chunk_id=1
[AUDIO] playback_end chunk_id=1
```

### Design tradeoffs

- Filler audio is **synthesized with TTS at startup**, not played from wav files as in the original design. There is no wav library to maintain, and filler latency during the stream is zero.
- Pre-render at startup takes N seconds (clip count times TTS time. Five clips are about 1 to 2 seconds).
- If every TTS engine is dead, a WARN log disables fillers quietly and the demo still starts.
- **The LLM stream keeps arriving in the background** (`drain_task`) during filler playback, so the first answer chunk can start as soon as the filler ends.
- Filler audio uses the same TTS and voice as the answer. A separate voice path is a Phase 4 or later change.
- Idle filler when the streamer goes quiet is implemented in Phase 2.4 with the same `FillerPolicy` (§6.10).

### Graceful degradation

- `filler.enabled: false` turns the mechanism off. Behavior matches Phase 2.2.
- If pre-render fails for every clip, a WARN log disables fillers and the demo still starts.
- Ctrl+C during pre-render propagates `CancelledError` at once and aborts startup.
- If filler playback fails during a stream, a WARN log is written and the answer still plays.

---

## 6.10 Microphone input and VAD (Phase 2.4)

The demo reads the host microphone. Silero VAD interrupts the AI as soon as the host starts talking. If silence continues, the AI plays a filler on its own. Control this with `audio.vad.*` and `filler.idle_silence_sec`.

### How it works

1. At startup, open `sounddevice.InputStream` (16 kHz, mono, float32, 512-sample block size). The PortAudio realtime callback uses `loop.call_soon_threadsafe` to push float32 frames onto an `asyncio.Queue`.
2. Every 32 ms (one frame), `vad.is_speech(frame, chunk_ms=32)` decides speech. Silero uses probability threshold 0.55. Energy uses RMS threshold 0.018.
3. `vad_worker` subscribes to EventBus `PLAYBACK_START`, `END`, and `STOP` and tracks **whether the AI is speaking**. That flag exists only so **`silence_ms` does not accumulate** during AI speech. Otherwise an idle filler would fire right after a long AI line. For 200 ms after `PLAYBACK_END` (`interrupt_hangover_ms`), the worker still treats the audio as AI speech.
4. **180 ms of continuous speech** calls `interrupt_event.set()` even while the AI is talking, then `player.stop_now` and `turn_task.cancel` within 200 ms (barge-in). `policy.note_interrupt()` also suppresses idle filler for `global_cooldown_sec` (20 seconds).
5. **8 seconds of silence** (`filler.idle_silence_sec`) while the turn is idle plays the Phase 2.3 pre-rendered bytes as-is, labeled `idle_filler:<clip_id>`.

### Configuration

```yaml
audio:
  host_mic_device: null              # null で sounddevice の default 入力
  vad:
    enabled: true                    # false で Phase 2.3 動作 (キーボード REPL のみ)
    provider: "silero"               # silero | energy. silero は vad extras 必須
    threshold: 0.55                  # silero=確率, energy=RMS
    interrupt_min_speech_ms: 180     # 確認窓: 180 ms 連続発話で中断確定
    interrupt_hangover_ms: 200       # AI 発話直後の self-feedback ガード延長
filler:
  idle_silence_sec: 8                # 沈黙時 idle filler の発火閾値 (turn idle 時のみ)
```

Comments, in order. `null` uses the sounddevice default input. `enabled: false` is Phase 2.3 behavior (keyboard REPL only). `silero` needs the vad extras. `energy` is the other provider. Threshold is a probability for silero and RMS for energy. The confirm window treats 180 ms of continuous speech as an interrupt. The hangover extends the self-feedback guard just after AI speech. Idle filler fires only when the turn is idle and silence reaches this many seconds.

### Self-feedback guard

Barge-in (the host says stop and the AI stops) requires VAD interrupt to stay active during AI speech. Phase 2.4 keeps **VAD always active** and **blocks self-feedback in the physical setup**:

- **Use a physical mic that is not BlackHole.** This is required. A Multi-Output Device is output only. Mic input comes from the built-in mic or an external mic. Read the device index from the startup log and set `audio.host_mic_device`.
- **Do not put the mic next to a loudspeaker.** Headphones or earphones are the safe setup.
- VAD during AI speech **does not accumulate `silence_ms`**, so a long AI line does not trigger an idle filler immediately after. Interrupt itself stays active.

If self-interrupts keep firing:

- Raise `audio.vad.threshold` (silero 0.55 to about 0.7 or 0.85).
- Lengthen `audio.vad.interrupt_min_speech_ms` (180 to 240).
- Real echo cancellation is a possible later commit in Phase 2.4.1.

### Log example

```
[INFO] mic: MacBook Pro Microphone (16000Hz, mono)
[INFO] Filler: pre-rendered 5/5 clips (...)
> ゲーム実況開始
... (ホストが「ストップ!」 と発話)
[VAD] host speaking, interrupting
[INTERRUPT] stopping within 200ms
[INTERRUPT] stopped in 187ms
... (8 秒沈黙)
[VAD] idle silence 8.0s, firing filler
[FILLER] idle decision=selected
[FILLER] idle playing normal_thinking_001 (620ms)
```

The Japanese notes in the log mean the host said "stop", then 8 seconds of silence.

### Graceful degradation

- `audio.vad.enabled: false` turns the mechanism off. Behavior matches Phase 2.3.
- If silero-vad or torch is not installed, a WARN log falls back to Energy VAD.
- If the mic fails to open (device missing or no permission), a WARN log continues with the keyboard REPL only.
- An exception inside `vad_worker` is a WARN log. The demo keeps running.

### Known limits

- silero-vad pulls in torch (about 500 MB), so installing the vad extras takes a while.
- The rate is fixed at 16 kHz and sounddevice or PortAudio does the sample-rate conversion. If a USB interface cannot do 16 kHz, Phase 2.4.1 can consider 48 kHz native capture plus decimation.
- Mic audio is **used only for VAD**. It is not sent to the LLM, Gemini, or TTS. A separate path is planned for Phase 4 or later with Gemini Live.
- After an interrupt, AI speech **stops completely**. It does not resume mid-line. Resume belongs in Phase 4 or later if it is needed.

---

## 6.11 Screen capture and vision LLM (Phase 2.5)

The demo captures the host screen with mss and Pillow, sends it to an Ollama vision LLM, and speaks a comment about what is on screen. After a long silence the AI can bring up the screen on its own. During development, the `:vision` REPL command fires the same path immediately.

### How it works

1. At startup, import `mss` and Pillow. On failure, disable vision and log a WARN. Build `vision_llm = OllamaClient(model=qwen3.5:4b, think=False, timeout=30)` as a separate instance from the text client.
2. **Manual command:** type `:vision` or `/vision` in the REPL. If a normal turn is live, cancel it, call `player.stop_now` and `player.reset`, then start `_fire_vision_comment` with `asyncio.create_task`.
3. **Idle silence trigger:** `vad_worker` accumulates `vision_silence_ms`. That counter is independent of `silence_ms` and resets only on host or AI speech. After 16 seconds, a passed 60 second cooldown, and an idle turn, it starts `_fire_vision_comment`.
4. `_fire_vision_comment` calls `screen.capture_jpeg_async()` (mss and Pillow JPEG encode offloaded with `asyncio.to_thread`), then `jpeg_to_base64`, then `run_turn(prompt=vision_prompt, images=[b64], filler_policy=None, vts=None, ...)` on the existing pipe (chunker, TTS, player).
5. **Exclusion:** if a normal turn starts during vision, cancel vision, call `player.stop_now("user_turn_starts")` and `player.reset` (symmetric with the Phase 2.4 turn holder). Repeat `:vision` while one is in flight is skipped, with log `[VISION] already in flight`.

### Prerequisites

- **A model with vision.** `ollama show <model>` must list `vision` under Capabilities. `qwen3.5:4b` already does (checked 2026-04-29).
- **mss and Pillow** are already core dependencies. No vision extra is required.
- **macOS Screen Recording permission.** The first grab shows an OS permission popup. If you reject it, the JPEG is a black frame. Allow it.

### Start

```bash
# CLI フラグで起動時 ON (config の vision.enabled: false を上書き)
~/.venv/bin/python3 -m aituber.demo --vision

# または config を vision.enabled: true にして起動
~/.venv/bin/python3 -m aituber.demo
```

The first comment turns vision on at startup and overrides `vision.enabled: false`. The second says to set `vision.enabled: true` and start without the flag.

### Configuration

```yaml
screen:
  enabled: true
  monitor_index: 1                 # 0=全モニタ仮想合成, 1=primary, 2=secondary...
  jpeg_quality: 70                 # 50-85 推奨。 70 で 4K → ~300KB

vision:
  enabled: false                   # default OFF。 --vision CLI で起動時 ON
  model: "qwen3.5:4b"              # vision capability 必須
  base_url: "http://127.0.0.1:11434"
  timeout_sec: 30                  # vision 推論は text 8s より長い
  silence_sec: 16                  # ホスト沈黙が この秒数 で vision 発火 (idle filler 8s より長い)
  cooldown_sec: 60                 # vision 発火後 この秒数 は再発火しない
  prompt: |
    あなたは VTuber の AI 配信パートナーです。 視聴者向けにカジュアルな日本語で、
    画面に映っているものについて 1〜2 文 (合計 30〜60 文字) で観察コメントしてください。
```

Comment meanings. Monitor `0` is the virtual union of all displays, `1` is primary, `2` and up are secondary. JPEG quality 50 to 85 is the suggested range. 70 is about 300 KB at 4K. Vision is off by default and `--vision` turns it on at startup. The model must have vision. Vision inference is longer than the 8 second text timeout. Host silence of this many seconds fires vision, and that wait is longer than the 8 second idle filler. After a vision comment, this many seconds must pass before another one. The prompt asks for one or two casual Japanese sentences, 30 to 60 characters total, about what is on screen.

### Two triggers

| Trigger | Condition | Use |
|---|---|---|
| `:vision` REPL command | Type `:vision` or `/vision` on one line | Dev, smoke, or a manual fire during a stream |
| Host silence | `vision.silence_sec` (16 s) of continuous silence, and `vision.cooldown_sec` (60 s) has elapsed | Unprompted speech during a stream |

Idle filler (「えーっと…」 at 8 s of silence) and vision (a screen comment at 16 s) use **separate counters**. A filler at 8 s does not reset `vision_silence_ms`. Vision still fires at 16 s. Only host or AI speech resets both counters.

### Check the monitor index

Startup prints `[INFO] mss monitors: ...`. Read the real index there:

```
[INFO] mss monitors: [
  {'left': 0, 'top': 0, 'width': 5760, 'height': 1800},  # [0] 全合成
  {'left': 0, 'top': 0, 'width': 2880, 'height': 1800},  # [1] primary (Retina 論理解像度)
  {'left': 2880, 'top': 0, 'width': 2880, 'height': 1800}  # [2] secondary
]
```

The comments mark `[0]` as the full composite, `[1]` as primary at Retina logical resolution, and `[2]` as secondary.

If OBS, VTS, or the game is on the secondary display, set `monitor_index: 2`. Unplugging USB or HDMI can move the index, so check the startup log every time.

### Log example

```
[INFO] mss monitors: [{'left': 0, 'top': 0, 'width': 2880, 'height': 1800}, ...]
[INFO] Ollama OK (model=qwen3.5:4b)
> :vision
[VISION] capture 312KB jpeg, calling vision LLM
[CHUNK] "ターミナルで作業中ですね"
[TTS] aivis_local synth 412ms, 28KB
[AUDIO] playback_start chunk_id=1
[AUDIO] playback_end chunk_id=1
[VISION] comment done
... (16 秒沈黙)
[VAD] idle silence 16.0s, firing vision comment
[VISION] capture 298KB jpeg, calling vision LLM
... (vision 中にホスト発話「ストップ」)
[VAD] host speaking, interrupting
[INTERRUPT] stopped in 187ms
... (vision 連打)
> :vision
> :vision
[VISION] already in flight, ignoring command
```

The Japanese notes mean 16 seconds of silence, the host said "stop" during vision, and then repeated `:vision`.

### Graceful degradation

- `vision.enabled: false` (the default) turns the mechanism off. Behavior matches Phase 2.4.
- If mss or Pillow is not installed, a WARN log disables vision and the keyboard REPL continues.
- If the Ollama vision health check fails, a WARN log disables vision.
- If `:vision` is typed while the vision path is not wired, a WARN log drops that input. The next normal input still works.
- An exception inside `_fire_vision_comment` is swallowed with a WARN log. The demo keeps running. That turn is skipped, and the next trigger retries.

### Known limits

- Vision inference takes about 4 to 5 times as long as text (`qwen3.5:4b` is 3 to 5 seconds, and the first token is 1 to 2 seconds versus 174 ms for text). A vision line has 3 to 5 seconds of silence while it runs.
- Capture is one shot. Frame-diff and scene detection are Phase 2.5.1 or later.
- Emotion tags are not processed during a vision comment. `run_turn` is called with `filler_policy=None` and `vts=None`. Handling tags there is a Phase 2.5.1 candidate.
- Japanese observation quality from the local LLM depends on the machine. If the wording or tone is wrong, tune `vision.prompt`.
- If you reject macOS Screen Recording permission once, you have to grant it again by hand in System Settings.

---

## 6.12 YouTube Live Chat integration (Phase 3.1)

During a stream, this path reads YouTube live chat and answers viewers in a casual voice. It runs beside host speech, normal turns, vision comments, and idle filler. Priority among the three paths is "pop a comment after the current turn finishes" and "host voice interrupts a comment reply."

### Prerequisites

1. Get a **YouTube Data API v3 key** (https://console.cloud.google.com/apis/library/youtube.googleapis.com). Public live chat is read-only, so OAuth is not required. An API key is enough.
2. **video_id** is the `XXXXX` in `https://www.youtube.com/watch?v=XXXXX`. At startup, `videos.list` resolves `liveStreamingDetails.activeLiveChatId`. That is 10 retries at 30 seconds each, so you can start up to 5 minutes before the stream goes live.
3. `activeLiveChatId` is missing until the stream is on. If you start early, the retry log `live_chat_id not yet active` continues until you press go live. Then the id resolves and `comment_worker` starts.

### Start

```bash
~/.venv/bin/python3 -m aituber.demo --youtube
# config.youtube.enabled: true でも同じ
```

The comment says `config.youtube.enabled: true` does the same thing.

### Quota table

YouTube Data API v3 daily quota defaults to 10,000 units. `liveChatMessages.list` costs 5 units per request. An 8 hour stream does not fit the default quota, so lengthen the poll interval or request a quota increase.

| Stream length | Suggested `poll_interval_min_sec` | Quota used per day |
|---|---|---|
| Up to 1h | 3.0 | 6,000 / 10,000 |
| Up to 2h | 5.0 | 7,200 / 10,000 |
| Up to 4h | 10.0 | 7,200 / 10,000 |
| 8h or more | Request a quota increase | 10,000+ |

The design **always honors** `pollingIntervalMillis` from the API response (usually 5,000 to 7,000 ms, longer when the API is busy). The actual poll interval is `max(api_pollingIntervalMillis / 1000, config_min)`.

### Triggers (three paths)

- **Automatic:** `comment_dispatcher` ticks every 100 ms and checks turn idle, silence (`comment_silence_sec`, default 0.5 s), and cooldown (`comment_cooldown_sec`, default 5 s). When all three pass, it pops the head of the queue and fires a reply.
- **`:reply` manual command:** type `:reply` in the REPL to fire the queue head at once (for smoke tests). If the queue is empty, the log is WARN.
- **`:queue` debug command:** print the current queue. It does not change state.

### First comment names the viewer, later comments do not

A session-local `seen_users: set[str]` decides the first comment. The first comment uses the `comment_prompt_first_seen` template and says the name. Later comments from the same channel use `comment_prompt_returning` and answer the text only. Persistence through `viewer_profiles` is Phase 3.2.

### Filter (Phase 3.1 minimum)

`CommentFilter` in `comments/filter.py` does the following.

- Match in `excluded_channel_ids` means reject. Put your channel id and the host channel id here.
- Empty text, or ideographic space only, means reject.
- Longer than `max_chars` means reject (default 200 characters).
- `is_safe_display_name` means at most 40 characters and no URL.
- `is_safe_comment_text` means at most 500 characters and the NG-word check. `NG_WORDS` is empty and has no config path (§1).

Priority logic and running-gag cooldown are a Phase 3.3 extension.

### Configuration (`youtube.*` in `config/settings.example.yaml`)

```yaml
youtube:
  enabled: false
  api_key: ""
  video_id: ""                     # URL の ?v=XXX 部分
  live_chat_id: ""                 # 通常空 (video_id から自動 resolve)
  max_results: 200
  poll_interval_min_sec: 5.0
  max_queue_size: 5
  max_chars: 200
  excluded_channel_ids: []         # 自分とホスト の channel ID をここに
  comment_silence_sec: 0.5
  comment_cooldown_sec: 5.0
  comment_filler_enabled: false
  comment_prompt_first_seen: |
    視聴者の {viewer_name} さんから初コメントです:
    「{comment_text}」
    名前を呼んで親しみやすく 1〜2 文で返答してください。
  comment_prompt_returning: |
    視聴者からのコメント:
    「{comment_text}」
    自然に応答してください。 名前は呼ばなくて OK。
```

Comment meanings. `video_id` is the `?v=` value. `live_chat_id` is usually empty because it is resolved from `video_id`. `excluded_channel_ids` should hold your channel id and the host channel id. The first prompt says this is the viewer's first comment and asks for one or two friendly sentences that use the name. The returning prompt asks for a natural reply and says not to use the name.

### Log example

```
[YOUTUBE] resolved live_chat_id=KicKGFVDM... (attempt 1/10)
[INFO] YouTube comments: poll_min=5.0s, max_queue=5, excluded=2, max_chars=200
[YOUTUBE] queued: 'お疲れ様です' from hanakonyan (queue size=1)
[COMMENT] reply start: from=hanakonyan first_seen=True text='お疲れ様です'
[CHUNK] "はなこにゃんさん、 ありがとう！"
[COMMENT] reply done
... (16 秒沈黙、 vision との競合)
[VAD] idle silence 16.0s, firing vision comment        ← この時 queue が空なら vision
[YOUTUBE] queued: 'なるほどね' from kuroneko (queue size=1)
[COMMENT] reply start: from=kuroneko first_seen=True text='なるほどね'
... (comment reply 中にホスト発話)
[VAD] host speaking, interrupting
[COMMENT] cancelling for vad interrupt    ← barge_in_dispatcher が反応
```

The arrow notes mean vision fires here only if the queue is empty, and `barge_in_dispatcher` reacts when the host talks during a comment reply.

### Graceful degradation (four stages)

- `--youtube` on and `api_key` unset: ERROR, disable the YouTube path, demo still starts.
- Bad `video_id`, or the stream is not live yet: retry 10 times at 30 seconds (5 minutes). If all fail, WARN and disable the YouTube path.
- Stream ended (410 Gone or `offlineAt`): INFO, `comment_worker` exits, demo continues.
- API quota exhausted (403 reason `quotaExceeded`): ERROR, `comment_worker` exits and does not retry.

### Known limits

- Polling is incremental, and it is about 5 seconds behind realtime. The delay comes from the polling interval. This is not a streaming API.
- Super Chat, stickers, and memberships are not rejected by type. The code reads `message_type`. The filter only looks at the text and the name.
- Scenarios that need OAuth (private chat, moderate permission) are not supported (Phase 3.4 or later).
- `pageToken` resets on every launch. A restart does not fetch old comments. That is fine for normal use.
- If you forget `excluded_channel_ids`, the AI answers your own test comments. Set the list before you go live.

---

## 7. Next tasks by phase

### Phase 0 treated as done

- EventBus
- StateMachine
- Interruptible player
- Chunker
- TTS queue cancel
- DB schema

### Phase 0.5 treated as done

- viewer_profiles
- viewer_stream_attendance
- memory_cards
- running_gags
- retriever

### Phase 1 treated as done

The demo reaches local AivisSpeech TTS and `RealtimeSoundDevicePlayer` with `python -m aituber.demo` (§6.5). Audio to OBS and VTube Studio goes through BlackHole (§6.6).

### Phase 2 not done

1. Implement the production `google-genai` adapter for Gemini Live.
2. Probe `direct_text` and `output_audio_transcription`.
3. Pass the received text to `JapaneseResponseChunker`.
4. On a Gemini interrupt event, call `SpeechScheduler.interrupt()`.

### Phase 3

Polling is treated as done. `python -m aituber.demo --youtube` runs `liveChatMessages.list` (§6.12). There is no `streamList` streaming connection.

Not wired.

1. Save `authorDetails.channelId` as viewer_id. `ViewersRepo` exists. The demo only keeps session-local `seen_users`.
2. Connect first-time, return, regular, and long-time-no-see detection to the demo.
3. Connect `active_comment` to the key B conversation.

### Phase 4

Single-shot capture and vision comments run with `python -m aituber.demo --vision` (§6.11). The items below are not wired.

1. Run `ScreenCapturer` on a timer.
2. Store 5 frames in `ScreenRingBuffer`, one every 3 seconds.
3. Send 1 frame to Gemini on a short press of key A, and 5 frames on a long press.

### Phase 5

Auth and the emotion-to-hotkey path are treated as done. Use `python -m aituber.demo --vtube` (§6.6, §6.7).

Not wired.

1. Change expression on `playback_start`.
2. Return to neutral on `playback_stop`.

---

## 8. Example next prompt for Codex

The prompt below is Japanese, as in the source README.

```text
このリポジトリのPhase 2を実装してください。
対象は src/aituber/brain/gemini_live.py です。

要件:
- google-genaiを使う。
- modelはgemini-3.1-flash-live-preview。
- thinkingLevelはminimal。
- Live APIの受信イベントで、model_turn.partsをすべて走査する。
- text partがあれば direct_text として yield する。
- output_transcription があれば output_transcription として yield する。
- interrupted を受けたら callback を呼ぶ。
- turn_complete で chunker.finish() が呼べるようにする。
- send_realtime_inputでテキスト、音声、画像を送るメソッドを用意する。
- Gemini音声そのものは配信に出さない。
- テストではFakeSessionを使う。
```

It asks to implement Phase 2 in `src/aituber/brain/gemini_live.py` with `google-genai`, model `gemini-3.1-flash-live-preview`, and `thinkingLevel` minimal. Scan every `model_turn.parts` on Live API receive events. Yield text parts as `direct_text` and `output_transcription` as `output_transcription`. Call a callback on `interrupted`. Allow `chunker.finish()` on `turn_complete`. Provide `send_realtime_input` for text, audio, and images. Do not put Gemini's own audio on the stream. Tests should use `FakeSession`.

---

## 9. Operational rules

### Do not feed AItuber audio back into Gemini

```text
Host Mic
  → Gemini Input
  → OBS Mic Track
  → Local VAD

AItuber TTS
  → OBS AItuber Track
  → VTube Studio Lipsync
  → Headphone Monitor
```

If you send the OBS mix into Gemini, the AItuber reacts to its own voice and loops.

### Keep running gags short, rare, and host-led

Running gag here is 天丼.

```text
- 配信者が拾ったネタだけ保存
- 10分以内に同じネタを再利用しない
- 1配信最大3回
- 視聴者をいじらない
- 荒らし由来の言葉は保存しない
```

The lines mean: save only bits the streamer picked up, do not reuse the same bit within 10 minutes, at most 3 times per stream, do not tease viewers, and do not save words that came from harassment.

### Do not play a filler on every turn

```text
- 予測レイテンシ700ms以上のみ
- 本応答が先に来たら出さない
- 同じフィラーは60秒以上空ける
- フィラー全体も20秒以上空ける
```

The lines mean: only when predicted latency is 700 ms or more, skip the filler if the real answer arrives first, leave at least 60 seconds between the same filler, and leave at least 20 seconds between any fillers.

---

## 10. Reference links

- Gemini 3.1 Flash Live Preview model page: https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-live-preview
- Gemini Live API: https://ai.google.dev/gemini-api/docs/live-api
- Gemma 4 releases: https://ai.google.dev/gemma/docs/releases
- Gemma 4 model card: https://ai.google.dev/gemma/docs/core/model_card_4
- Ollama Gemma 4 E4B: https://ollama.com/library/gemma4:e4b
- AivisSpeech Engine API: https://aivis-project.github.io/AivisSpeech-Engine/api/
- YouTube Live Chat streamList: https://developers.google.com/youtube/v3/live/docs/liveChatMessages/streamList
- VTube Studio API: https://github.com/DenchiSoft/VTubeStudio

The `streamList` link is the API reference. This repo polls `liveChatMessages.list` and does not open `streamList` (§7).

---

## 11. License

MIT License ([LICENSE](LICENSE)). The Live2D sample model (`hiyori_free_jp/`) is not included. Get it from Live2D's distribution site after you accept their terms.

TTS voice models, Live2D models, the YouTube API, the Gemini API, the Aivis Cloud API, and VOICEVOX or AivisSpeech each have their own terms. Follow the terms of the service, the voice model, and the asset you use.

---

## 16. Recommended free and low-cost stack

### 16.1 Conclusion

Start with the stack below.

```text
AItuber表示:
  VTube Studio 無料版 + VTS対応Live2Dモデル

音声TTS 第一候補:
  AivisSpeech Local Engine

音声TTS 予備:
  VOICEVOX Engine
  COEIROINK v2 Engine

低遅延TTS 有料/準有料候補:
  Aivis Cloud API

配信合成:
  OBS Studio

macOS音声ルーティング:
  BlackHole または Loopback

ローカル補助LLM:
  Ollama + gemma4:e4b
```

The Japanese labels are avatar, first-choice TTS, backup TTS, low-latency paid or partly paid TTS, stream compositing, macOS audio routing, and local helper LLM. The example config's conversation model is `qwen3.5:4b` (§6.5). This stack still names `gemma4:e4b` as the light local helper.

Local AivisSpeech is the first choice because you can start free, it runs on Mac, the API matches VOICEVOX, and adding models is straightforward. VOICEVOX and COEIROINK sit on the same `TTSRouter` as free backups. Switch `primary` to the Aivis Cloud API when you are tightening latency.

### 16.2 TTS API adapters already in the code

This update includes the following official or near-official API shapes.

| Provider | Implementation | Default URL | Main API |
|---|---|---|---|
| AivisSpeech Local | `src/aituber/tts/aivis_local.py` | `http://127.0.0.1:10101` | `GET /speakers`, `POST /audio_query`, `POST /synthesis` |
| VOICEVOX | `src/aituber/tts/voicevox.py` | `http://127.0.0.1:50021` | `GET /speakers`, `POST /audio_query`, `POST /synthesis` |
| COEIROINK | `src/aituber/tts/coeiroink.py` | `http://127.0.0.1:50032` | `POST /v1/synthesis`, optional `GET /v1/speakers` |
| Aivis Cloud API | `src/aituber/tts/aivis_cloud.py` | `https://api.aivis-project.com/v1` | `POST /v1/tts/synthesize` |

AivisSpeech Local and VOICEVOX build a query with `/audio_query` and synthesize with `/synthesis`. COEIROINK posts JSON to `/v1/synthesis` with `speakerUuid`, `styleId`, `text`, and related fields. The Aivis Cloud API uses a minimal payload of `model_uuid` and `text`, with Bearer auth.

### 16.3 API keys and model settings

To use the Aivis Cloud API, set these environment variables.

```bash
export AIVIS_CLOUD_API_KEY="your_api_key"
export AIVIS_MODEL_UUID="your_model_uuid"
```

For local AivisSpeech, start the app or engine, then check it.

```bash
curl http://127.0.0.1:10101/speakers
```

For VOICEVOX.

```bash
curl http://127.0.0.1:50021/speakers
```

For COEIROINK.

```bash
curl http://127.0.0.1:50032/v1/speakers
```

### 16.4 TTS probe script

You can call a TTS API directly and save an audio file.

```bash
# AivisSpeech Local
PYTHONPATH=src python scripts/tts_probe.py \
  --provider aivis_local \
  --base-url http://127.0.0.1:10101 \
  --speaker-id 888753760 \
  --text "コメントありがとうございます。" \
  --out aivis_local.wav

# VOICEVOX
PYTHONPATH=src python scripts/tts_probe.py \
  --provider voicevox \
  --speaker-id 3 \
  --text "〇〇さん、こんばんは。" \
  --out voicevox.wav

# COEIROINK
PYTHONPATH=src python scripts/tts_probe.py \
  --provider coeiroink \
  --speaker-uuid 3c37646f-3881-5374-2a83-149267990abc \
  --style-id 0 \
  --text "今日はいい天気ですね。" \
  --out coeiroink.wav

# Aivis Cloud API
AIVIS_CLOUD_API_KEY=... AIVIS_MODEL_UUID=... \
PYTHONPATH=src python scripts/tts_probe.py \
  --provider aivis_cloud \
  --text "画面見ますね。" \
  --output-format mp3 \
  --out aivis_cloud.mp3
```

### 16.5 Credits and license notes

- The AivisSpeech application can be used commercially and non-commercially. Check the license of each voice model. Prefer ACML 1.0 or CC0 models.
- VOICEVOX requires a credit line. Example: `VOICEVOX:ずんだもん`. Also check each character's terms.
- COEIROINK requires a credit line. Example: `COEIROINK:つくよみちゃん`. Also check each character and MYCOEIROINK terms.
- A general Live2D model may allow ordinary VTuber use and monetization and still forbid "AI use" or "AI character use". Check that model's terms.

---

## 17. VTube Studio official API integration

`src/aituber/vtube/vts_client.py` implements the requests below.

```text
- AuthenticationTokenRequest
- AuthenticationRequest
- HotkeysInCurrentModelRequest
- HotkeyTriggerRequest
- InjectParameterDataRequest
```

In VTube Studio, enable plugin API access and load a model before you use the client. The first connection shows an approval popup in VTube Studio. After you approve it, the token is stored in `./data/vtube_studio_token.txt`.

Probe examples.

```bash
# ホットキー一覧
PYTHONPATH=src python scripts/vts_probe.py --list-hotkeys

# hotkeyIDまたは名前で実行
PYTHONPATH=src python scripts/vts_probe.py --trigger-hotkey happy

# 口開きパラメータを注入。モデル側のパラメータ名に合わせて調整が必要です。
PYTHONPATH=src python scripts/vts_probe.py --mouth 0.8
```

The comments mean list hotkeys, trigger by hotkey ID or name, and inject a mouth-open parameter. Adjust the parameter name to the model.

Leave lip sync to VTube Studio's audio-input lip sync at first. If you need to drive it yourself, use `InjectParameterDataRequest` on `ParamMouthOpenY`. The demo path does not call that. It uses BlackHole (§6.6).

---

## 18. Files added in this update

```text
src/aituber/tts/coeiroink.py
scripts/tts_probe.py
scripts/vts_probe.py
tests/unit/test_tts_provider_payloads.py
tests/unit/test_vts_client_payloads.py
```

Among existing files, these were updated toward the official API shape.

```text
src/aituber/tts/base.py
src/aituber/tts/aivis_local.py
src/aituber/tts/aivis_cloud.py
src/aituber/tts/voicevox.py
src/aituber/tts/__init__.py
src/aituber/vtube/vts_client.py
config/settings.example.yaml
```
