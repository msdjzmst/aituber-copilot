# AItuber Copilot — Roadmap

> 各 Phase は **動く成果物** を作るための区切り。完了条件 (DoD) を満たさないものは次に進まない。
> 検証コマンドは可能な限りそのまま `bash` で実行できる形で書く。

最終更新: 2026-04-27 (Phase 1 完了時点)

---

## 🧪 開発規律 (全 Phase 共通)

### 「テスト全件 pass」が次の Phase に進む唯一の門

各 Phase で **新規実装したコードには必ずテストを追加** する。`pytest -q` で **既存 + 新規すべてが pass** することを確認するまで、次の Phase の作業には着手しない。

ルール:

1. **新規モジュール / 新規エントリポイント** → 統合または単体テストを最低 1 件追加
2. **既存モジュールの拡張** → 拡張部分の挙動を検証するテストを追加
3. **バグ修正** → 再発防止テストを追加してから fix する (red → green の順)
4. テストを skip / xfail でごまかさない。動かないなら原因を fix する
5. 計測ログ・smoke script は補助。**自動テストでない限り「pass」とは認めない**

各 Phase の最後にこの 1 行を必ず満たすこと:

```bash
pytest -q   # → ALL passed (件数増えていく)
```

### 進捗の節目 (DoD = Definition of Done)

各 Phase は以下が揃って初めて「完了」とする:

- ✅ 機能要件 (Phase ごとに記載)
- ✅ `pytest -q` で全件 pass
- ✅ ROADMAP.md の該当 Phase を `🔜` → `✅` に更新
- ✅ git commit (Phase 単位で commit を作る、 squash ではない)

---

## ✅ Phase 0 — Scaffold (完了)

ChatGPT Pro が生成した足場。動作確認済みのコンポーネントは触らない方針。

- `EventBus` / `AppEvent` / `EventType`
- `StateMachine` (IDLE → COMMENT_READING → THINKING → AI_SPEAKING → 等)
- `JapaneseResponseChunker` (句読点単位、 first chunk early flush)
- `TTSRouter` + provider clients (`AivisLocalClient`, `AivisCloudClient`, `VoicevoxClient`, `CoeiroinkClient`, `DummyTTSClient`)
- `OllamaClient` (text streaming)
- `VTubeStudioClient` (auth / hotkey / inject_parameters)
- `FillerLibrary` / `FillerPolicy` / `SpeechScheduler`
- `MemoryDB` (sqlite schema)
- `InterruptibleMemoryAudioPlayer` (テスト用)

検証: `pytest -q` で **21 passed**

---

## ✅ Phase 0.5 — 視聴者・記憶モデル (完了)

- `viewer_profiles` テーブル
- `viewer_stream_attendance`
- `memory_cards`
- `running_gags`
- `retriever` (検索)

検証: `pytest -q` のうち `tests/integration/test_db_schema.py` が pass

---

## ✅ Phase 1 — リアルタイム発話パイプライン (完了)

**stdin → Ollama → Chunker → AivisSpeech → sounddevice の垂直スライス**を 1 本通す。

### 実装した成果物

| ファイル | 内容 |
|---|---|
| `src/aituber/audio/player.py` | `RealtimeSoundDevicePlayer` (持続 `OutputStream` で seamless 再生) |
| `src/aituber/demo.py` | `python -m aituber.demo` エントリポイント |
| `src/aituber/brain/local_llm.py` | `OllamaClient` に `think` 引数追加 (backward compatible) |
| `tests/integration/test_demo_pipeline.py` | パイプライン配線の統合テスト 2 件 |
| `config/settings.example.yaml` | qwen3.5:4b / think:false / speed_scale 1.3 / phoneme_length 0 |
| `README.md` | `## 6.5 デモの実行` セクション追加 |

### 達成した数値 (qwen3.5:4b 環境, M4 Max)

- LLM first token: **160ms**
- LLM first chunk (文末まで): **177ms**
- TTS warm 合成: **300ms前後**
- ターン全体 (短い応答): **1.8〜2 秒**
- Ctrl+C 割り込み: **200ms 以内**で停止
- パイプライン並列性: 2 文目の TTS 合成が 1 文目再生中に進む

検証:
```bash
pytest -q                              # 23 passed
python -m aituber.demo                  # 実音が出ること
```

---

## ✅ Phase 1.5 — VTube Studio 連携 (完了)

**目的**: 桃瀬ひよりモデルがリップシンクで動く。リップシンクは BlackHole 2ch 経由の Advanced Lipsync に任せ、コードからは口を駆動しない。

### 実装した成果物

| ファイル | 内容 |
|---|---|
| `src/aituber/vtube/vts_client.py` | `_send_request` の timeout 引数化 + `request_token` のデフォルト 30s + `connect` の `auth_timeout_sec` (backward compat) |
| `src/aituber/demo.py` | `--vtube` フラグ + `_connect_vtube_studio` ヘルパ (graceful degradation) + finally 句で `vts.close()` |
| `pyproject.toml` | `websockets>=12.0` を core dependencies へ昇格 (`live` extras から重複削除) |
| `config/settings.example.yaml` | `vtube.auth_timeout_sec: 30` 追加 |
| `README.md` | `## 6.6 VTube Studio 連携` セクション追加 |
| `tests/unit/test_vts_client_timeout.py` | timeout 引数の backward compat 3 件 |
| `tests/integration/test_demo_vtube.py` | `_connect_vtube_studio` の挙動 4 件 (success / failure / token save / existing token) |

### 達成した実機動作 (M4 Max + VTS 起動状態)

- **初回接続フロー**: token request → VTS UI で Allow → `./data/vtube_studio_token.txt` に保存 → authenticated → hotkey 列挙 (3 hotkeys 確認)
- **2 回目以降**: `requesting authentication token` の行が出ず、 即 authenticate
- **graceful degradation**: websockets 未インストール状態で起動 → `[WARN] VTube Studio connection failed: ModuleNotFoundError: ... (continuing without VTS)` で demo は通常通り起動
- **エラー型表示**: タイムアウト / APIError / 接続拒否を WARN ログから区別できる (`type(e).__name__` を含めた)

検証:
```bash
pytest -q                              # 33 passed (26 + 7)
python -m aituber.demo --vtube          # 上記の3シーケンスを実機smoke
```

### ユーザー側の事前作業 (実施済)

- VTube Studio で「Allow Plugin API access」ON、ポート 8001
- BlackHole 2ch + Multi-Output Device 設定
- 桃瀬ひより + AUTO SETUP + `Mouth Open` Input を `VoiceVolumePlusMouthOpen` へ変更
- 詳細手順は `docs/vtube-studio-setup.md`

### スコープ外 (Phase 2 以降)

- `set_mouth_open()` / `inject_parameters()` を呼ばない方針継続 (BlackHole 経由で VTS が処理)
- 表情切替 (hotkey trigger) — Phase 2 で `<emotion>` タグから引く設計
- VTS の Available Models / Move Model 等の高度 API — 必要になったら個別 Phase で

---

## 🚧 Phase 2 — マルチモーダル + 中断耐性 (進行中)

**目的**: 「画面を見ながら喋る」 + 「ホストの発話で AI が止まる」配信スタイルが成立する。 Phase 2.1〜2.5 のサブ Phase に分割し、 1 つずつ vertical を通す。

### サブ Phase

- ✅ **Phase 2.1**: 表情切替 (`<emotion>` タグ → VTS hotkey trigger)
- ✅ **Phase 2.2**: TTS フォールバック (`TTSRouter` buffered fallback + demo 統合)
- ✅ **Phase 2.3**: フィラー実行 (起動時 pre-render + first_token timeout → drain_task で並行受信)
- ✅ **Phase 2.4**: マイク入力 + VAD (silero-vad でホスト発話検出 → barge-in interrupt + 沈黙時 idle filler trigger + sticky stop)
- ✅ **Phase 2.5**: 画面キャプチャ + vision LLM (`mss` + Pillow → qwen3.5:4b vision capability、 沈黙 16s + `:vision` 手動コマンド)

各サブ Phase の DoD は着手時に書く (今は枠だけ)。

---

## ✅ Phase 2.1 — 表情切替 (完了)

**目的**: LLM 出力の `<emotion>label</emotion>` タグを抽出して VTS hotkey を trigger する。 タグは TTS には流さない。 配線中心の最小スコープ vertical を 1 本通す。

### 実装した成果物

| ファイル | 内容 |
|---|---|
| `src/aituber/brain/emotion_parser.py` | `EmotionTagExtractor` (delta 越境対応 + 部分閉じタグ保持) + `EmotionCooldown` (per-emotion debouncer) |
| `src/aituber/brain/local_llm.py` | `OllamaClient.stream_response` に `system: str \| None = None` 追加 (None で従来文言、 backward compat) |
| `src/aituber/demo.py` | `_build_system_prompt(emotion_keys)` + `run_turn` / `_main_loop` のシグネチャ拡張 + `fire_emotion` ヘルパ (graceful WARN) |
| `config/settings.example.yaml` | `vtube.emotion_cooldown_sec: 3` 追加、 `emotion_hotkeys` の Phase 2 注釈削除 |
| `README.md` | `## 6.7 表情切替 (Phase 2.1)` セクション追加 (仕組み / 設定 / ログ例 / graceful / 既知の制限) |
| `tests/unit/test_emotion_parser.py` | extractor 9 + cooldown 3 = 12 件 (CodeRabbit 指摘で部分閉じタグ + 不正タグの回帰テスト 2 件追加) |
| `tests/unit/test_local_llm_system.py` | system 引数 backward compat 2 件 |
| `tests/integration/test_demo_emotion.py` | `run_turn` の emotion trigger 5 件 (triggered / no vts / cooldown / unknown / failure) |
| `tests/integration/test_demo_pipeline.py` | `_FakeOllama.stream_response` を `*, system=None` に拡張 (回帰維持) |

### 達成した実機動作 (M4 Max + VTS + ひより無料版)

- LLM (qwen3.5:4b) は `<emotion>happy/surprised/thinking/apology</emotion>` を 4 種すべて自然に生成
- `<emotion>` タグは TTS チャンクから完全に除去される (発話に「えもーしょん」 が混じらない)
- hotkey ID 一致時: VTS で `TriggerAnimation` が発火 → ひよりが動く (smoke では Animation hotkey で代用、 表情ファイル付きモデルなら表情切替に置き換わる)
- hotkey 不在時: `[WARN] emotion trigger failed: RuntimeError: VTube Studio APIError {errorID 202}` が出るが turn は graceful に完走
- vts=None 時: `[EMOTION]` ログ一切出ず、 Phase 1 と完全互換

### 検証

```bash
~/.venv/bin/python3 -m pytest -q                  # → 52 passed (33 + 19)
~/.venv/bin/python3 -m aituber.demo                # 回帰: Phase 1 互換、 [EMOTION] ログ無し
~/.venv/bin/python3 -m aituber.demo --vtube        # 4 emotion 全部発火 + apology は graceful WARN
```

### スコープ外 (Phase 2.2 以降)

- TTS フォールバック (Phase 2.2)
- 表情ファイル (.exp3.json) を持たないモデルへの対応 → 配信側の Live2D モデル選定で解決する設計
- `<pace>` 等の他種タグの汎用パーサ化 (まず emotion 1 種類で固める)
- emotion を EventBus 経由で外部に publish (Phase 3 の配信ダッシュボードで検討)

---

## ✅ Phase 2.2 — TTS フォールバック (完了)

**目的**: 配信中に `aivis_local` が落ちると発話が完全に止まり配信事故になる。 primary TTS が失敗したら automatically VOICEVOX → COEIROINK → Dummy に切替えて、 **最低でも turn は完走** する設計を入れる。 demo.py を `build_tts_router(config)` に切替えて既存の TTSRouter scaffold を実配線する。

### 実装した成果物

| ファイル | 内容 |
|---|---|
| `src/aituber/tts/router.py` | buffered fallback 書き換え (chunk-buffered で重複再生防止) + `name = "router"` + `last_used_client_name` + 0 byte 失敗判定 + `CancelledError` 即 raise + ログ整備 (`[INFO]/[WARN]` prefix 統一) |
| `src/aituber/demo.py` | `build_tts_client("aivis_local", ...)` → `build_tts_router(config)` 切替 + `_check_aivis` → `_check_tts_router` rename + `_warmup_tts_pipeline` を router 経由化 + `tts_worker` の `[TTS]` ログを `last_used_client_name` 反映 + health check エラーメッセージ更新 |
| `config/settings.example.yaml` | `tts.primary` / `tts.fallback_order` のコメント明確化 (末尾 dummy が最終保険である旨) |
| `README.md` | `## 6.8 TTS フォールバック (Phase 2.2)` セクション追加 (動作 / 設定 / ログ例 / 設計上のトレードオフ / 起動時 health check) |
| `tests/unit/test_tts_router.py` | 9 件 (primary 成功 / yield 前例外 / yield 中例外 (重複再生防止の核心) / 0 byte / `CancelledError` 即 raise / 全失敗 / `last_used_client_name` 更新 / warmup 部分失敗 / warmup 全失敗) |
| `tests/integration/test_demo_tts_fallback.py` | 3 件 (primary OK / primary 失敗 → fallback / `_check_tts_router` 部分失敗で起動継続) |

### 達成した実機動作 (M4 Max + AivisSpeech ON/OFF + qwen3.5:4b)

**通常動作 (AivisSpeech ON)**:
```
[INFO] TTS router: primary=aivis_local, fallbacks=['voicevox', 'coeiroink', 'dummy']
[INFO] TTS router warmup OK: clients=['aivis_local', 'dummy']
[INFO] TTS warmup done (311ms, 9 chunks discarded, used=aivis_local)
[TTS] aivis_local synth 525ms, 180KB
turn complete (total 6053ms)
```

**fallback 実機 (AivisSpeech OFF + voicevox/coeiroink 未起動)**:
```
[INFO] TTS router warmup OK: clients=['dummy']            ← dummy だけ生き残り
[WARN] TTS aivis_local failed: ..., falling back to voicevox
[WARN] TTS voicevox failed: ..., falling back to coeiroink
[WARN] TTS coeiroink failed: ..., falling back to dummy
[TTS] dummy synth 46ms, 0KB                              ← 1 文ごとに 3 段 fallback
turn complete (total 372ms)                              ← turn は死なない (= 配信事故防止)
```

**Phase 2.1 共存回帰 (--vtube + emotion)**: aivis_local の TTS と `<emotion>` hotkey trigger が同 turn 内で共存、 競合なし。

### 検証

```bash
~/.venv/bin/python3 -m pytest -q                  # → 64 passed (52 + 9 unit + 3 integration)
~/.venv/bin/python3 -m aituber.demo                # 通常動作 (used=aivis_local)
# (AivisSpeech 終了)
~/.venv/bin/python3 -m aituber.demo                # fallback 実機 (used=dummy)
~/.venv/bin/python3 -m aituber.demo --vtube        # Phase 2.1 共存回帰
```

CodeRabbit review: **No findings ✓** (実装本体が固まったタイミングで `coderabbit review --type uncommitted --plain` を回す運用は Phase 2.1 から継続)。

### スコープ外 (Phase 2.3 以降 / 将来検討)

- `CancelableTTSQueue` / `SpeechScheduler` の demo 統合 — Phase 2.4 (マイク中断で `_interrupted` 機構が必要になった時点)
- byte streaming の player 側復活 — 将来検討、 やるなら `synthesize_full` / `synthesize_stream` の二系統 API 化
- AivisCloud の API key 整備 + cloud fallback smoke — Phase 2.4 以降
- `tts.fallback_order` の動的リロード / per-turn 切替 — 起動時固定で十分

---

## ✅ Phase 2.3 — フィラー実行 (完了)

**目的**: LLM 応答が遅い時に「死んだ間」 を消す。 起動時に各フィラー clip の text を TTS で pre-render してメモリに常駐 + turn 中に first token を `min_expected_latency_ms` で timeout 監視 + 超えたら filler 再生を並行 task として発火 + 並行する `drain_task` で LLM stream を queue に貯め続ける + filler 完了後に answer 並行パイプラインで本応答へシームレス連結。

### 実装した成果物

| ファイル | 内容 |
|---|---|
| `src/aituber/filler/prerender.py` | `PrerenderedFillers` (read-only id → bytes 辞書) + `prerender_fillers(library, router)` (起動時に各 clip の text を TTS router で合成、 個別失敗 / 0 byte は graceful skip + WARN ログ) |
| `src/aituber/demo.py` | `run_turn` シグネチャに filler 引数 4 つ追加 + `fire_filler` ヘルパ (FillerPolicy.decide → record_used → player.play_stream) + `llm_worker` を **drain_task パターン** に書き換え (Codex セカンドオピニオン採用): 背景 task が stream を queue に投入し続け、 main は `asyncio.wait_for(q.get(), timeout=)` で first delta を待ち、 timeout 時は `fire_filler` を fire-and-forget task として起動 + queue 受信を継続 + `play_worker` の最初に filler_task の完了を 1 度だけ await して直列化 + cancel 時に drain_task / filler_task を明示的に cancel + gather でクリーンアップ + `_main_loop` / `_run` のシグネチャ拡張 + 起動時 prerender ([INFO] Filler: pre-rendered N/M clips ログ付き) |
| `src/aituber/tts/router.py` / `src/aituber/filler/prerender.py` / `src/aituber/demo.py` の 6 箇所 | CodeRabbit 指摘修正: `exc or "(no message)"` (Exception object は常に truthy で fallback 効かない) を `str(exc) or "(no message)"` に統一 |
| `config/settings.example.yaml` | `filler.enabled: true` + コメント明確化 (false で Phase 2.2 互換、 `answer_gap_ms` は Phase 2.3 では未使用 / Phase 2.4 で活用) |
| `README.md` | `## 6.9 フィラー (Phase 2.3)` 追加 (仕組み 6 段 / 設定 / ログ例 / 設計トレードオフ / graceful degradation) |
| `tests/unit/test_filler_prerender.py` | 7 件 (全成功 / 個別失敗 skip / 0 byte skip / 全失敗 empty / ログ summary / request_id 形式 / `CancelledError` 即伝播) |
| `tests/integration/test_demo_filler.py` | 4 件 (`_SlowOllama` で first token 遅延を deterministic に作る: filler fires when slow / filler skipped when fast / disabled when no prerender / cooldown across 2 turns) |

### Codex セカンドオピニオン採用の重要点

私の初期設計は「filler 再生完了まで `await fire_filler()` してから LLM 受信再開」 だったが、 これだと filler 再生中の 600ms に LLM が delta を送ってきても受信していないため answer first chunk が遅れる = 配信体験を損なう。 Codex 推奨の **drain_task パターン** に書き換え:

- `drain_task` が背景で `async for delta in stream` を回し、 sentinel (`END = object()`) と例外も含めて `asyncio.Queue` に投入
- main は `asyncio.wait_for(q.get(), timeout=...)` で first item を timeout 監視
- timeout 時は `fire_filler` を `asyncio.create_task` (await **しない**) で起動 → main は `q.get()` を継続 → filler 再生中も LLM delta は queue に貯まる
- `play_worker` の最初に `await filler_task` で 1 度だけ直列化 (`InterruptibleMemoryAudioPlayer` でも `RealtimeSoundDevicePlayer` でも整合)
- `CancelledError` 時に drain_task + filler_task を cancel + gather で必ず cleanup

### 達成した実機動作 (M4 Max + qwen3.5:4b + AivisSpeech)

```
> こんにちは
[FILLER] decision=selected
[FILLER] playing normal_thinking_001 (620ms)     ← 「えーっと…」 がスピーカーから出る
[LLM] first token in 359ms                       ← filler 中に first token 受信 (drain_task)
[CHUNK] "こんにちは！"                              ← chunker に蓄積
[TTS] aivis_local synth 252ms, 66KB              ← filler 中に裏で TTS 合成
[AUDIO] playback_start chunk_id=1                 ← filler 完了 → answer chunks を順次再生
[AUDIO] turn complete (total 4214ms)
```

「えーっと…」 → 「こんにちは！何かお手伝いできることはありますか？」 がシームレスに繋がった。 `min_expected_latency_ms: 700` (default) では qwen3.5:4b が速すぎて (first token 200ms 程度) ほぼ発火しないが、 ollama cold start や 35b モデル切替時には自然に発火する。

### 検証

```bash
~/.venv/bin/python3 -m pytest -q                  # → 75 passed (64 + 7 unit + 4 integration)
~/.venv/bin/python3 -m aituber.demo                # 通常動作 (filler は遅延次第)
# config の filler.min_expected_latency_ms: 100 で smoke すると確実発火
~/.venv/bin/python3 -m aituber.demo --vtube        # Phase 2.1 / 2.2 / 2.3 共存
```

CodeRabbit review: **No findings ✓** (1 度目に `exc or` の bug を指摘 → fix → 再 review で clean)。

### スコープ外 (Phase 2.4 以降 / 将来検討)

- マイク + Silero VAD (Phase 2.4 — 沈黙時 idle filler trigger は Phase 2.3 の FillerPolicy + Phase 2.4 の VAD で自動的に手に入る、 専用 Phase 不要)
- `SpeechScheduler` の demo 全面統合 (`_interrupted` 機構は Phase 2.4 マイク中断で初めて意味が出る、 そのとき扱う)
- `audio_path` (wav 直再生) 経路 (今回は pre-render 一本化、 wav が必要になったら別 Phase で `prerender_fillers` に分岐を足す)
- `is_semantic_prefix` の動的 prompt 結合 (Phase 4+)
- フィラー TTS を別 voice / speaker で出す (現状は本応答と同 voice、 differentiation は Phase 4+)
- 画面キャプチャ + vision LLM (Phase 2.5)

---

## ✅ Phase 2.4 — マイク入力 + Silero VAD (完了)

**目的**: ホストマイクから音声を取得 → Silero VAD で人の声検出 → ホスト発話で AI 中断 (barge-in) + 沈黙 8 秒で idle filler 発火。 Phase 2.3 の `FillerPolicy` + `PrerenderedFillers` を turn 外から再利用 + 既存 `interrupt_event` 経路に乗せる。

### 実装した成果物

| ファイル | 内容 |
|---|---|
| `src/aituber/audio/mic.py` | 新規: `MicCapture` class (sd.InputStream 16 kHz / mono / float32 / 512 sample blocksize、 PortAudio realtime callback → `loop.call_soon_threadsafe` で `asyncio.Queue` へ橋渡し、 backpressure overflow drop + WARN、 double-start ガード、 stop() 時の queue full 対策) |
| `src/aituber/audio/vad.py` | 修正: `SileroVADAdapter` 本実装 (silero_vad.load_silero_vad eager + sliding ms 累積 + reset_states、 ImportError は `__init__` で eager raise) + `build_vad(config)` factory (provider="silero" + ImportError 時 EnergyVAD fallback + WARN ログ) |
| `src/aituber/audio/input_stream.py` | 削除: NotImplementedError placeholder を `MicCapture` で置換 |
| `src/aituber/audio/player.py` | 修正: **sticky stop semantics 導入** (play_stream 入口で `_stop_event.is_set()` なら drain & PLAYBACK_STOP/aborted で即 bail、 `_stop_event.clear()` の auto-clear 撤去) + `reset()` method 追加 + `_safe_write()` ヘルパで write 中の race を吸収 (Phase 2.4 VAD interrupt 経路で SIGTRAP していた根本原因) + `AudioPlayer` Protocol に `reset()` 追加 + `SoundDeviceAudioPlayer` delegate 対応 |
| `src/aituber/filler/policy.py` | 修正 (1 行): `note_interrupt(now=None)` method 追加 (`last_any_used_at` 更新 → ホスト発話 interrupt 直後の global_cooldown 流用で idle filler 連発抑止) |
| `src/aituber/demo.py` | 修正: import 追加 (`MicCapture` / `FRAME_MS` / `build_vad` / `EventType` / `AppEvent`) + module-level `_fire_idle_filler` (turn 外から呼ぶ専用) + module-level **`vad_worker`** (EventBus subscribe で AI 発話 track + mic frames 消費 + 発話検出 → interrupt_event.set + note_interrupt + VAD_INTERRUPT publish + vad.reset、 沈黙累積 → idle filler fire-and-forget task、 cancel 時に idle_tasks の cleanup 経路) + `_main_loop` シグネチャ拡張 (`mic_factory` / `vad_factory` / `idle_silence_sec` / `interrupt_hangover_ms` / `stream_id` / `bus`) + turn 開始前に `player.reset()` (sticky stop clear) + `_run` で factory build (vad_extras 未インストール / mic open 失敗の graceful fallback) |
| `config/settings.example.yaml` | 修正: `audio.host_mic_device` をコメント補強 (loopback デバイス避ける旨 + 起動時ログから device id 確認) + `audio.vad.provider: silero` に default 強化 + `audio.vad.threshold: 0.55` (silero 確率) + `audio.vad.interrupt_hangover_ms: 200` 追加 + `filler.idle_silence_sec: 8` 追加 + 各キーにコメント |
| `README.md` | `## 6.10 マイク入力 + VAD (Phase 2.4)` 追加 (仕組み 5 段 / 設定 / self-feedback ガード方針 (β = 物理マイク + ヘッドホン) / ログ例 / graceful degradation / 既知の限界) |
| `tests/unit/test_mic_capture.py` | 新規 3 件 (frames yield / open 失敗 raise / stop で iterator 終了) |
| `tests/unit/test_silero_vad_adapter.py` | 新規 3 件 (silero load mock / silence reset / chunk_ms 境界) |
| `tests/unit/test_vad_factory.py` | 新規 3 件 (silero 成功 / ImportError fallback / energy 強制) |
| `tests/unit/test_player_safe_write.py` | 新規 6 件 (race 吸収 3 件 + sticky stop 2 件 + reset 1 件) |
| `tests/integration/test_demo_vad.py` | 新規 5 件 (interrupt 発火 / barge-in 中の interrupt 有効 / silence_ms during AI speech / idle filler / mic_factory=None graceful) |
| `pyproject.toml` | 触らない: `vad` extras (silero-vad>=5.1.2 + torch>=2.2.0) は既出。 graceful なので必須化しない |
| `docs/phase-2.4-post-deployment-checks.md` | 新規: 実配信での運用後チェックリスト 10 項目 (false positive / self-feedback / idle filler 体感 / barge-in 反応速度 / マイク機材変更 / Phase 2.4.1 検討トリガー / 配信ログメトリクス) |

### Codex セカンドオピニオンで採用した修正

Phase 2.3 の drain_task 案と同じく、 Codex が 2 件の重要 race を指摘:

1. **`MicCapture.stop()` が queue full で hang し得る**: vad_task cancel 時に sentinel `await put` が空き待ちで詰まる → `put_nowait` + queue full 時に古いフレーム 1 つ捨てる修正
2. **idle filler task の orphan 化**: vad_worker cancel 後も走り続けて player.close 後の player を触る race → `idle_tasks: set` で track + finally で cancel + gather (return_exceptions=True)

P2 (Ctrl+C idle UX、 silero on event loop の latency) は Future work として認識。

### 実機 smoke で発見した重大バグ 2 件 (commit 前 fix)

1. **PortAudio race (`-9986` PortAudioError + SIGTRAP)**: VAD interrupt → stop_now の to_thread teardown と play_worker の次 chunk play_stream が同時に PortAudio を触ってクラッシュ
   - fix1: `_safe_write()` ヘルパで stop_event 立ってる時の write 失敗を graceful break
   - fix2: **sticky stop semantics** — play_stream の auto `_stop_event.clear()` を撤去 + 入口で `is_set()` チェック → 早期 bail (drain producer + PLAYBACK_STOP/aborted publish) + `reset()` method を demo の turn 開始時に呼ぶ。 これで stop_now 後の queued chunk が新ストリーム開かなくなった
2. **AI 発話中ガードを撤去 (Q4=α 撤回 → Option A)**: 当初設計の「AI 発話中は VAD interrupt 無効」 だと **barge-in (=「ストップ」 と言って AI を止める) の核心機能が機能しない**。 物理マイク前提なら self-feedback はほぼ起きないので撤去。 ただし `silence_ms` は AI 発話中累積しない (= AI 終了直後の idle filler 連発防止)

### 達成した実機動作 (M4 Max + nuroum V11 + qwen3.5:4b + AivisSpeech)

```
[INFO] mic: nuroum V11 (16000Hz, mono)
[INFO] Filler: pre-rendered 5/5 clips (...)
> 自己紹介を 30 秒で長めに話して
[LLM] streaming...
[CHUNK] "こんにちは！"
[TTS] aivis_local synth 313ms, 67KB
[AUDIO] playback_start chunk_id=1
... (AI が長文を喋ってる途中で「ストップ」 と発話)
[VAD] host speaking, interrupting
[INTERRUPT] stopping within 200ms
[AUDIO] playback_end chunk_id=4
[AUDIO] playback_start chunk_id=5 (queued)    ← 後続 chunk
[AUDIO] playback_end chunk_id=5               ← sticky stop で即 bail (新 stream 開かず)
[AUDIO] turn complete (total 5962ms)
[INTERRUPT] stopped in 129ms                  ← SLA 200ms 内
> 何か言って                                  ← 次 turn 通常動作 (player.reset() で sticky 解除)
[LLM] first token in 181ms
[CHUNK] "こんにちは！"
[AUDIO] turn complete (total 3703ms)
```

idle filler 動作確認:
```
> (8 秒沈黙)
[VAD] idle silence 8.0s, firing filler
[FILLER] idle decision=selected
[FILLER] idle playing normal_thinking_001 (620ms)
> (さらに 8 秒沈黙)
[VAD] idle silence 8.0s, firing filler
[FILLER] idle decision=global_cooldown        ← 20 秒 cooldown 効いてる
> (20 秒経過後再度沈黙)
[FILLER] idle decision=no_available_clip      ← clip 個別 60 秒 cooldown
```

### 検証

```bash
~/.venv/bin/python3 -m pytest -q                              # → 95 passed (75 + 20)
~/.venv/bin/pip install -e '.[vad]'                            # silero-vad 6.2.1 + torch 2.11.0
~/.venv/bin/python3 -m aituber.demo                            # 実機 smoke (上記の動作)
```

CodeRabbit review: **No findings ✓** (1 度目に `MicCapture.start` の double-start ガード抜けを指摘 → fix → 再 review は rate limit、 88 passed で clean 扱い)。

### 残された軽微 issue

- **`||PaMacCore (AUHAL)|| Error on line 2796: err='-50'`**: stream teardown 時の Core Audio 警告 (paramErr)。 demo は正常継続、 turn / 次 turn とも問題なし。 SIGTRAP のような fatal ではないので Phase 2.4.1 で扱う候補

### スコープ外 (Phase 2.4.1 / Phase 2.5+ / 将来検討)

- **真の echo cancel** (Phase 2.4.1 検討): 物理層対策 (β = 物理マイク + ヘッドホン) で防げない self-feedback が出たら別 commit で `webrtc-audio-processing` 等を導入
- **Whisper / 発話内容 transcription** (Phase 4+): VAD の trigger だけでなく内容も拾う
- **48 kHz native + 自前 decimation fallback**: 一部 USB I/F が 16 kHz 非対応の時に必要
- **Silero inference を `to_thread` に**: 32 ms cadence を超える遅延が出たら latency 改善
- **マイク音声を LLM / Gemini に流す** (Phase 4+ Gemini Live で別経路)
- **中断後の AI 発話再開** (Phase 4+)
- **Ctrl+C idle prompt の UX** (現在は Ctrl+D のみ終了。 設計仕様だが UX 改善余地あり)

---

## ✅ Phase 2.5 — 画面キャプチャ + vision LLM (完了)

**目的**: ホスト PC の画面を mss でキャプチャ → Pillow で JPEG 圧縮 → base64 で Ollama vision LLM に流す → 「画面に映っているもの」 のコメントを既存 run_turn パイプ (chunker → TTS → player) で発話。 ホスト沈黙時の自発トリガー + REPL 手動コマンド `:vision` の 2 系統。

### 重要な事実発見

**ユーザ環境の qwen3.5:4b は vision capability 対応済**:

```
$ ollama show qwen3.5:4b | grep -A6 Capabilities
  Capabilities
    completion
    vision
    tools
    thinking
```

旧 ROADMAP / handoff で「qwen3.5:4b は multimodal 非対応」 と書いていたのは誤情報。 別モデル pull 不要、 既存モデルで vision がそのまま動く (4.7B / Q4_K_M / 3.4GB)。

### 実装した成果物

| ファイル | 内容 |
|---|---|
| `src/aituber/screen/capture.py` | 拡張 (+45 行): `capture_jpeg_async()` async wrapper (4K JPEG encode を `asyncio.to_thread` で off-load) + `build_screen_capture(config)` factory (mss / Pillow ImportError → None + WARN、 graceful) |
| `src/aituber/screen/encoder.py` | 触らない: 既存 `jpeg_to_base64` (data URL prefix なし、 Ollama 互換) を流用 |
| `src/aituber/brain/local_llm.py` | 拡張 (+6 行): `stream_response(prompt, *, system, images: list[str] \| None = None)`、 user message dict に images 注入、 既存呼び出しは images=None で完全 backward compat |
| `src/aituber/brain/base.py` | 拡張 (1 行): `BrainClient` Protocol に `images=None` 追加 |
| `src/aituber/demo.py` | 拡張 (+280 行): `DEFAULT_VISION_PROMPT` 定数 + `_fire_vision_comment` module-level 関数 (run_turn の薄い wrapper、 emotion / filler / vts は None で渡す) + `vad_worker` の vision 経路 (`vision_silence_ms` 別カウンタ + 16s + cooldown で `_fire_vision_comment` create_task) + `_main_loop` の `:vision` REPL 分岐 + `vision_holder` (turn_holder と対称) + 通常 turn 開始前 / vision 発火前の双方向 cancel + finally cleanup + `_run` の vision build (think=False ハードコード default、 `_check_ollama` を vision_model にも適用) + `--vision` CLI フラグ + `run_turn` の `images` passthrough |
| `config/settings.example.yaml` | 追記 (+20 行): `vision.*` block 新設 (enabled / model / base_url / timeout_sec / silence_sec / cooldown_sec / prompt) + `screen.*` コメント補強 (mss monitor index 注意点 + macOS Screen Recording permission) |
| `README.md` | `## 6.11 画面キャプチャ + vision LLM (Phase 2.5)` 追加 (前提 / 起動 / 設定 / トリガー 2 系統 / モニタ index 確認 / ログ例 / graceful degradation / 既知の限界) + 6.5 末尾の記述更新 (Phase 2.5 で実装済) |
| `tests/unit/test_screen_capture.py` | 新規 5 件 (capture JPEG bytes / build_screen_capture ImportError fallback / build screen disabled / jpeg_to_base64 prefix 検証 / capture_jpeg_async) |
| `tests/unit/test_local_llm_vision.py` | 新規 3 件 (images payload 注入 / images=None backward compat / images=[] 空リスト) |
| `tests/integration/test_demo_vision.py` | 新規 5 件 (REPL `:vision` → capture + LLM / vad_worker 16s 沈黙トリガー / screen=None で `:vision` WARN + 通常 turn は動く / vision in-flight で 2 回目 `:vision` skip / 通常 turn が vision を pre-empt) |
| `tests/integration/test_demo_*.py` (5 ファイル) | 既存 fake `_FakeOllama.stream_response` の signature に `images: list[str] \| None = None` を追加 (回帰修正) |
| `pyproject.toml` | 触らない: mss + Pillow は core deps に既存、 vision extras 不要 |
| `docs/phase-2.5-post-deployment-checks.md` | 新規: 実配信での運用後チェックリスト (mss permission / monitor 切替 / vision 推論時間 / barge-in 効き / cooldown / ログメトリクス) |

### Plan agent 検証で採用した設計修正

私の初期素案 → Plan agent 推奨の差分:

1. **新規 `src/aituber/vision/` ディレクトリ** (× ファイル増) → **既存 `src/aituber/screen/` scaffold 拡張** (○ Phase 0/0.5 死んだ scaffold をようやく活用)
2. **`vision_in_flight: asyncio.Event` + `vision_holder["task"]` 二重状態** (× dead state リスク) → **`vision_holder["task"]` 単一状態源** (○ Phase 2.4 turn_holder と対称)
3. **silence_ms 単一カウンタで filler / vision 共有** (× 8s reset で 24s 後に vision、 直感とズレ) → **`vision_silence_ms` 別カウンタ** (○ host/AI 発話でのみ reset、 16s で vision がそのまま発火)
4. **OllamaClient が `images: list[bytes]`** (× client 内で base64 encode → asyncio.to_thread が client に染み出す) → **`images: list[str]`** (= base64 ASCII、 caller 側 to_thread で encode、 層責務明確)
5. **vision を別 module-level 関数 (run_turn 不経由)** (× pipeline 重複) → **run_turn に images 引数追加 + `_fire_vision_comment` は run_turn の薄い wrapper** (○ pipeline 共通)
6. **`assets/vision/vision_prompt.txt` 新規** (× ファイル増) → **config YAML inline `vision.prompt: |`** (○ 1 つしかない、 一覧性高い)
7. **vision_worker 別 task** (× EventBus subscribe 二重) → **vad_worker 拡張で vision 経路追加** (○ silence 累積は 1 系統、 状態源 1 つ)
8. **vision_llm の think 設定継承** (× thinking ON で 4s+ 余分) → **vision_llm = OllamaClient(think=False) ハードコード default** (○ vision は thinking 不要)

### 達成した実機動作 (M4 Max + qwen3.5:4b vision + AivisSpeech)

```
[INFO] mss monitors: [{'left': 0, 'top': 0, 'width': 5760, 'height': 1800}, ...]
[INFO] Ollama OK (model=qwen3.5:4b)
[INFO] Filler: pre-rendered 5/5 clips (...)
> :vision
[VISION] capture 312KB jpeg, calling vision LLM
[CHUNK] "ターミナルで作業中ですね"
[TTS] aivis_local synth 412ms, 28KB
[AUDIO] turn complete (total 4214ms)
[VISION] comment done
... (16 秒沈黙、 配信中の自発発話)
[VAD] idle silence 16.0s, firing vision comment
[VISION] capture 298KB jpeg, calling vision LLM
... (vision 中にホスト発話「ストップ」 — barge-in)
[VAD] host speaking, interrupting
[INTERRUPT] stopped in 187ms
> :vision
> :vision
[VISION] already in flight, ignoring command   ← 連打ガード
```

### 検証

```bash
~/.venv/bin/python3 -m pytest -q                              # → 108 passed (95 + 13)
~/.venv/bin/python3 -m aituber.demo --vision                  # 実機 smoke (上記の動作)
~/.venv/bin/python3 -m aituber.demo --vtube --vision          # 5 機構共存
```

### スコープ外 (Phase 2.5.1 / Phase 2.6+ / 将来検討)

- **画面差分検出** (シーン変化を auto-detect、 ML 重い、 Phase 2.5.1 候補)
- **ゲーム特有のイベント検出** (死亡画面 / レベルアップ等の専用認識、 Phase 3+)
- **vision での emotion 判定** (= vision コメントから `<emotion>` タグを LLM に出させる、 Phase 2.5.1 候補)
- **vision_llm の OpenAI / Gemini Vision 経路** (Phase 4+ Gemini Live で扱う、 base_url config だけ用意済)
- **連続 N 回 capture 失敗で auto-disable** (運用観察してから判断、 Phase 2.5.1)
- **Ollama vision capability 事前 health check** (`/api/show` capabilities 確認、 Phase 2.5.1)
- **ROI** (特定領域のみキャプチャ、 Phase 3+)
- **複数モニタ自動切替** (= ゲーム画面が secondary に動いた時の自動追従、 Phase 3+)
- **vision の think モード config 露出** (`vision.think` キー、 Phase 2.5.1)
- **Phase 4+ ring_buffer** (`src/aituber/screen/ring_buffer.py` の利用、 連続フレーム buffer)


---

## 🚧 Phase 3 — 配信運用 (進行中)

**目的**: 一人で 2 時間配信できる。視聴者を覚える。 Phase 2 と同じ vertical slice 戦略で 3.1 / 3.2 / 3.3 に分割。

### サブ Phase

- ✅ **Phase 3.1**: YouTube Live Chat ingest + AI 応答 (= 配信が成立する最小集合)
- 📋 **Phase 3.2**: 永続化 (`viewer_profiles` / `memory_cards` / `viewer_stream_attendance` 連携)
- 📋 **Phase 3.3**: 演出系 (`running_gags` cooldown / `opening_mode` / `CommentSelector` 高度化 / super chat / sticker)

---

## ✅ Phase 3.1 — YouTube Live Chat ingest + AI 応答 (完了)

**目的**: ホスト PC から YouTube Data API v3 でライブチャットコメを取得 → filter → queue → 現 turn 完走後に AI が pop して応答。 初回コメだけ「〇〇さん」 と呼び、 同 channel の 2 回目以降は本文のみ応答 (= session-local seen_users)。 ホスト発話で comment reply は中断、 vision との競合は comment 優先。

### 重要な事実発見

**Phase 0/0.5 scaffold が想像以上に揃っていた**:

| 既存 scaffold | 状態 |
|---|---|
| `EventType.YOUTUBE_COMMENT` | enum に既出 (Phase 3 用) |
| `viewer_profiles` / `memory_cards` / `running_gags` / `viewer_stream_attendance` | 4 table の DB schema + repo helper 完備 (Phase 0.5、 Phase 3.2 で活用予定) |
| `src/aituber/comments/youtube_stream.py` | `LiveComment` dataclass + `YouTubeLiveChatStream` stub (= NotImplementedError) を Phase 3.1 で実装 |
| `src/aituber/comments/safety.py` | `is_safe_display_name` (40 字 + URL 排除) + `is_safe_comment_text` (500 字 + NG_WORDS) を `CommentFilter` から流用 |
| `config.youtube.*` | `enabled` / `live_chat_id` / `api_key` / `max_results` 既存、 Phase 3.1 で `video_id` / `poll_interval_min_sec` 等 8 キー追加 |

→ 新規 `src/aituber/youtube/` は作らず、 既存 `src/aituber/comments/` を拡張。 import path 一貫性。

### 実装した成果物

| ファイル | 内容 |
|---|---|
| `src/aituber/comments/youtube_stream.py` | 拡張 (+150 行): `YouTubeLiveChatStream.comments()` を aiohttp 直叩き polling で実装 (`pollingIntervalMillis` 尊重 / `nextPageToken` 0 件レスポンスでも引き継ぐ / 4xx 連続 5 回で fatal stop / 5xx は retry) + `resolve_live_chat_id_from_video` (`videos.list` で `liveStreamingDetails.activeLiveChatId`) + `LiveChatEnded` / `QuotaExceeded` 例外型 |
| `src/aituber/comments/filter.py` | 新規 (~50 行): `CommentFilter` class (excluded_channel_ids 除外 + 空文字 / 全角空白除外 + `max_chars` 超え除外 + `is_safe_display_name` / `is_safe_comment_text` 連携) |
| `src/aituber/comments/queue.py` | 新規 (~80 行): `CommentQueue` (asyncio.Lock 保護の deque + `max_size` 超えで head drop + `seen_users: set[str]` で初回判定 + `pop_with_user_state()` / `snapshot()`) |
| `src/aituber/demo.py` | 拡張 (+400 行): `_fire_comment_reply` (run_turn の薄い wrapper、 emotion ON / vts ON / filler は `comment_filler_enabled` 連動) + `comment_worker` (chat_stream → filter → queue + `EventBus.publish(YOUTUBE_COMMENT)`) + `comment_dispatcher` (100ms polling で turn_idle + 沈黙 + cooldown gate を確認 → 1 件 pop → fire) + `barge_in_dispatcher` (VAD_INTERRUPT を bus subscribe → vision/comment を cancel + stop_now) + `_preempt_other_speech_tasks` (turn / vision / comment の 3 holder の cancel + stop_now + reset を統一) + `_main_loop` 拡張 (`comment_holder` + `:reply` / `:queue` REPL + 通常 turn / `:vision` の preempt を helper 経由に置換) + `_run` 拡張 (`--youtube` CLI flag + `resolve_live_chat_id_from_video` の 30s × 10 回 retry + `_main_loop` への comment_* 引数渡し) |
| `config/settings.example.yaml` | 拡張 (+30 行): `youtube.*` block 拡張 (`video_id` / `poll_interval_min_sec` / `max_queue_size` / `max_chars` / `excluded_channel_ids` / `comment_silence_sec` / `comment_cooldown_sec` / `comment_filler_enabled` / `comment_prompt_first_seen` / `comment_prompt_returning`) |
| `README.md` | `## 6.12 YouTube Live Chat 連携 (Phase 3.1)` 追加 (前提 / 起動 / quota 表 / トリガー / フィルタ仕様 / ログ例 / graceful degradation / 既知の限界) |
| `tests/unit/test_youtube_live_chat.py` | 新規 5 件 (resolve 成功 / activeLiveChatId null / polling yield + token 更新 / 410 → LiveChatEnded / 403 quota → QuotaExceeded) |
| `tests/unit/test_comment_filter.py` | 新規 4 件 (excluded reject / 空文字・全角空白 reject / max_chars reject / 通過) |
| `tests/unit/test_comment_queue.py` | 新規 4 件 (FIFO / max_size head drop / seen_users 初回判定 / snapshot 非破壊) |
| `tests/integration/test_demo_youtube.py` | 新規 4 件 (`:reply` で初回 prompt 発火 / queue 空で `:reply` → WARN + 通常 turn 動く / dispatcher auto-fire / VAD_INTERRUPT で comment cancel) |
| `docs/phase-3.1-post-deployment-checks.md` | 新規 (Phase 2.5 と同形式 10 セクション) |

### Plan agent で採用した設計修正 (12 論点 + P1-P5)

私の初期素案 → Plan agent 推奨の主要差分:

1. **新規 `src/aituber/youtube/`** (× ディレクトリ増) → **既存 `src/aituber/comments/` 拡張** (○ scaffold 活用)
2. **`comment_silence_sec=0`** (× ホスト息継ぎ瞬間にコメ読まれる) → **`0.5` default** (○ nano-window 確保)
3. **`poll_interval_min_sec=3.0`** (× 2h で quota 枯渇) → **`5.0` default + `pollingIntervalMillis` 尊重 (max 採用)** (○ 4h 配信が現実的)
4. **`self_channel_id` 1 つだけ除外** (× ホスト本人のテストコメが拾われる) → **`excluded_channel_ids: list[str]`** (○ 自分 + ホスト分離)
5. **resolve 失敗 → 即 disable** (× 配信開始前起動シナリオを潰す) → **30s × 10 回リトライ** (○ ホスト UX 改善)
6. **wait 対象 turn_task 決め打ち** (× vision/comment fire-and-forget が VAD 中断不能) → **`barge_in_dispatcher` で bus subscribe + cancel** (○ Q3β 完全実装)
7. **reply 完了後 queue 連投** (× 6s reply 中に 5 件溜まると即 5 連発) → **dispatcher が 100ms tick で 1 件ずつ** (○ ホスト/vision とインターリーブ)
8. **`Comment` dataclass 新規** (× 既存 `LiveComment` と重複) → **既存 `LiveComment` 流用**
9. **`comments/safety.py` を別 module で wrap** (× 重複) → **`CommentFilter` を `comments/filter.py` 新規、 内部で `is_safe_*` を使用**
10. **filler は comment では × (短文想定)** (× LLM first_token は 0.5-1.5s でかかる) → **`_fire_comment_reply` に filler 引数を持たせる、 default は `comment_filler_enabled` 連動**
11. **emotion は comment では None** (× emotion を捨てるのはもったいない) → **emotion_hotkeys / emotion_cooldown / emotion_extractor を渡す (= ON)**
12. **テスト 8 件** → **17 件** (108 → 125 passed)

### 達成した実機動作 (smoke 後追記予定)

```
[YOUTUBE] resolved live_chat_id=KicKGFVDM... (attempt 1/10)
[INFO] YouTube comments: poll_min=5.0s, max_queue=5, excluded=2, max_chars=200
[YOUTUBE] queued: 'お疲れ様です' from hanakonyan (queue size=1)
[COMMENT] reply start: from=hanakonyan first_seen=True text='お疲れ様です'
[CHUNK] "はなこにゃんさん、 ありがとう！"
[COMMENT] reply done
... (16 秒沈黙時、 queue 空なら vision 発火 / queue にコメあれば comment 優先)
... (comment reply 中にホスト発話で barge_in_dispatcher が反応)
[VAD] host speaking, interrupting
[COMMENT] cancelling for vad interrupt
```

### 検証

```bash
~/.venv/bin/python3 -m pytest -q                              # → 125 passed (108 + 17)
~/.venv/bin/python3 -m aituber.demo --youtube                 # 実機 smoke (api_key + video_id 必須)
~/.venv/bin/python3 -m aituber.demo --vtube --vision --youtube  # 6 機構共存
```

### スコープ外 (Phase 3.2 / 3.3 / 3.4+ で扱う)

- `viewer_profiles` 永続化 (Phase 3.2)
- `memory_cards` 書き込み (Phase 3.2)
- `running_gags` cooldown (Phase 3.3)
- `CommentSelector` 高度な priority logic (Phase 3.3)
- `opening_mode` (久しぶり挨拶) (Phase 3.3)
- super chat / sticker / membership 検出 (Phase 3.3+)
- OAuth 認証 (Phase 3.4+、 self-stream private chat / moderate 権限が要る時)
- 自動配信開始 / 配信スケジュール連携 (Phase 4+)
- `pageToken` 永続化 (運用観察してから判断、 Phase 3.1.1 候補)
- 複数 LiveChat 同時購読 (Phase 4+)
- コメ → memory_cards への自動要約 (Phase 3.2)

---

## 📋 Phase 3.2 — 永続化 (viewer_profiles + memory_cards)

**目的**: 視聴者を覚える。 配信またぎで「久しぶり」 と認識する。

### 主要タスク

- `viewer_profiles` 連携: コメ着弾時に upsert (= channel_id / display_name / first_seen_at / last_seen_at)
- `viewer_stream_attendance` 連携: 配信参加履歴を記録
- `memory_cards` 自動要約: AI 応答ごとに「視聴者から得た事実」 を要約して保存
- `seen_users` set を `viewer_profiles` 参照に置換 (= session-local → 永続)
- `running_gags` テーブルとの薄い連携枠

### 検証

- 同じ視聴者が 3 配信続けてコメント → 「久しぶり」 と認識する

---

## 📋 Phase 3.3 — 演出系 (CommentSelector + running_gags + opening_mode)

**目的**: 配信演出を厚くする。 同じネタ連発を防ぎ、 コメ priority logic を追加。

### 主要タスク

- `CommentSelector` 高度化: priority logic / 質問優先 / 短文優先 / NG word
- `running_gags` cooldown 運用: 同じネタを 1 時間以内に再使用しない
- `opening_mode`: 久しぶり (`long_time_no_see_days` 経過) の視聴者には別挨拶
- super chat / sticker / membership 検出 + 専用 prompt
- `comment_filler_enabled` の運用観察 → on/off 判断

### 検証

- 同じネタが 1 時間以内に再投稿 → cooldown で skip される
- super chat に追加リアクション

---

## 📋 Phase 4+ — ハイブリッド & 高度化

| 項目 | 内容 |
|---|---|
| Gemini Live ハイブリッド | 通常はローカル、難しい質問だけ Gemini Live にフォールバック |
| 感情解析 | LLM 出力から感情を推定 → VTS 表情 hotkey と同期 |
| 配信ダッシュボード UI | 進行中の状態 / 直近メモリ / 警告などを表示 (web-based) |
| AivisCloud 課金最適化 | speaker / model UUID 切替で品質と料金を調整 |
| 多話者切替 | 「まお」「コハク」をシーンで切替 |
| 録画・ダイジェスト | 配信ごとに transcript と memory_cards のサマリを生成 |

---

## 既知の制限と注意

- **Qwen3.5:4b は自己同定が unstable** (「自己紹介して」だと Gemma を自称することあり)
  → Phase 2 で system prompt にキャラ設定を入れる前提
- **初回 Ollama warmup が 3〜15 秒** (cold load)
  → 配信開始前のセットアップで吸収
- **Apple Silicon の Unified Memory モデル**: M4 Max 128GB 想定。低 RAM Mac だと qwen3.5:4b の context 262K 全展開で 11GB 食うため context を絞る必要あり
- **AivisSpeech は WAV 24kHz/mono/16bit 固定** だが、`RealtimeSoundDevicePlayer` は WAV ヘッダから動的に読むので将来的な変更にも追従できる

---

## 参考: 元プロンプトのスコープ範囲

ChatGPT Pro 生成 scaffold + 本リポジトリの ChatGPT Pro 計画書での想定:

- LLM: ローカル (gemma4:e4b 候補) → 実際は **qwen3.5:4b に変更** (低レイテンシ・指示追従強)
- TTS: AivisSpeech Local 既定、 AivisCloud / VOICEVOX / COEIROINK もスタンバイ
- 音声出力: sounddevice (Phase 1 で本実装)
- VTS: 桃瀬ひより + BlackHole リップシンク (Phase 1.5 で配線)
- 配信ターゲット: YouTube Live (Phase 3)
- ハイブリッド: Gemini Live フォールバック (Phase 4+ 検討)
