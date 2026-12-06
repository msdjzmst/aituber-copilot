# Session Handoff — Phase 2.4 完了 → Phase 2.5 着手前

> 2026-04-29 のセッション末尾、 `/compact` 直前のスナップショット。
> 同日中に Phase 2.4 (マイク + Silero VAD) を完了させた (Phase 2.2 + 2.3 を 2 連続で完了させた前セッションに続く)。
> **前 doc**: `docs/handoff-2026-04-29-phase2.3.md` (Phase 2.2 + 2.3 末) も併読推奨。

---

## TL;DR (3 行)

1. **Phase 2.4 完了** (`b2b89d8`、 95 passed): silero-vad + sounddevice mic capture + EventBus 経由 vad_worker + Phase 2.3 FillerPolicy 再利用の idle filler trigger + barge-in interrupt
2. **設計途中で大きな pivot**: 当初の Q4=α (AI 発話中は VAD interrupt 無効) は **barge-in (=「ストップ」で AI を止める) の核心機能を阻害する** ことが実機 smoke で発覚 → 撤回。 self-feedback 防止は物理層 (β = 物理マイク + ヘッドホン) に任せる方針に変更
3. **次は Phase 2.5** (画面キャプチャ + vision LLM) または **Phase 2.4.1** (echo cancel、 PaMacCore -50 警告対応)。 ユーザの growth strategy 次第で 2.5 を先にやる選択肢あり (memory `project_growth_strategy.md` 参照)

---

## リポジトリ状態

### Git

```
branch: main (remote 無し、 ローカルのみ — push 禁止ルール)
commits:
  b2b89d8 Phase 2.4: mic + Silero VAD (barge-in + idle filler + sticky stop)   ← NEW
  dfd9e3c docs: handoff snapshot — Phase 2.2 + 2.3 done, ready for Phase 2.4
  318e786 Phase 2.3: filler execution (prerender + first_token timeout + drain_task)
  d3fd0cc Phase 2.2: TTS fallback (TTSRouter buffered + demo integration)
  12f3375 docs: handoff snapshot — Phase 2.1 done, ready for Phase 2.2
  2b87696 Phase 2.1: <emotion> tag → VTS hotkey trigger
  1e95c3c docs: handoff snapshot — Phase 1.5 done, ready for Phase 2
  46e8501 Phase 1.5: --vtube flag + VTS authenticate / hotkey enumeration
  42c21d0 docs: handoff snapshot before /compact
  7c6a19e Phase 1 polish: Codex review fixes + VTS docs
  5888712 Initial commit: Phase 0/0.5 scaffold + Phase 1 realtime pipeline
```

### pytest

```
95 passed (75 Phase 2.3 末 + 20 Phase 2.4 unit/integration)
コマンド: ~/.venv/bin/python3 -m pytest -q
```

数値内訳 (Phase 2.4):
- unit 15 件: `test_mic_capture.py` 3 + `test_silero_vad_adapter.py` 3 + `test_vad_factory.py` 3 + `test_player_safe_write.py` 6
- integration 5 件: `test_demo_vad.py` 5

---

## Phase 2.4 で触ったファイル (Phase 2.4 完了時点 = `b2b89d8`)

| ファイル | 種別 | 内容 |
|---|---|---|
| `src/aituber/audio/mic.py` | 新規 | `MicCapture` class: sd.InputStream (16kHz/mono/float32/512sample blocksize) → asyncio.Queue (maxsize=8、 overflow drop + WARN)。 PortAudio realtime callback から `loop.call_soon_threadsafe` で event loop に橋渡し。 `start() / stop() / frames(): AsyncIterator[np.ndarray]`、 double-start ガード、 stop() 時の queue full 対策 (`put_nowait` + 古いフレーム 1 つ捨て) |
| `src/aituber/audio/vad.py` | 修正 | `SileroVADAdapter` 本実装 (`__init__` で `silero_vad.load_silero_vad()` + `torch` を **eager import** + load — ImportError は init 時点で raise → factory 側で catch)、 `is_speech(pcm, *, chunk_ms)` は `model(torch.from_numpy(pcm), 16000).item() >= threshold` 判定 + sliding ms 累積、 `reset()` で `model.reset_states()` 呼ぶ。 末尾に `build_vad(config)` factory 追加 (provider="silero" + ImportError なし → SileroVADAdapter / それ以外 → EnergyVAD + WARN ログ) |
| `src/aituber/audio/input_stream.py` | **削除** | NotImplementedError placeholder を `MicCapture` で置換 |
| `src/aituber/audio/player.py` | 修正 (大) | (1) **sticky stop semantics 導入**: play_stream 入口で `_stop_event.is_set()` なら drain producer + `PLAYBACK_STOP/aborted` publish で即 bail、 自動 `_stop_event.clear()` を撤去。 (2) `reset()` method 追加: `_stop_event.clear()` 1 行、 demo が turn 開始時に呼ぶ。 (3) `_safe_write(chunk)` ヘルパ: `to_thread(stream.write)` を try/except で囲み、 `_stop_event.is_set()` or `_current_stream is None` 時の例外は False で吸収 (= 早期 break)、 それ以外は raise。 (4) `AudioPlayer` Protocol に `reset()` 追加。 (5) `SoundDeviceAudioPlayer` delegate に `reset()` メソッド追加。 (6) `InterruptibleMemoryAudioPlayer` にも `reset()` (no-op 互換、 既存 last-wins セマンティクス維持) |
| `src/aituber/filler/policy.py` | 修正 (1 行) | `note_interrupt(*, now=None)` method 追加 (`last_any_used_at = now or utc_now()`)。 ホスト発話で AI 中断した直後に呼んで、 既存 `global_cooldown_sec` (20s) を idle filler 連発抑止に流用 |
| `src/aituber/demo.py` | 修正 (大) | imports 追加 (`MicCapture` / `FRAME_MS` / `build_vad` / `EventType` / `AppEvent`)。 module-level `_fire_idle_filler` (turn 外から呼ぶ専用、 `policy.decide(state="idle", action="general_talk")` 経由 → `record_used` → `player.play_stream(label="idle_filler:...")`)。 module-level **`vad_worker`**: EventBus subscribe で PLAYBACK_START/END/STOP を読んで `is_ai_speaking` を track (200ms hangover) — **interrupt 抑止には使わず、 silence_ms 累積防止のみ** (= AI 終了直後の idle filler 連発防止)、 mic frames 消費して 32ms ごとに VAD 判定、 発話 180ms 連続で `interrupt_event.set()` + `policy.note_interrupt()` + `bus.publish(VAD_INTERRUPT)` + `vad.reset()`、 沈黙 `idle_silence_sec` 経過で `_fire_idle_filler` を fire-and-forget task で起動、 `idle_tasks: set` で track + finally で cancel + gather (Codex 指摘の orphan 対策)。 `_main_loop` シグネチャ拡張 (`mic_factory` / `vad_factory` / `idle_silence_sec` / `interrupt_hangover_ms` / `stream_id` / `bus`)、 try ブロック先頭で **vad build → mic.start → vad_worker create** の順 (silero load ~500ms 中の mic queue full 防止)、 turn 開始前に `player.reset()` (sticky stop clear)、 finally で vad_task cancel + mic.stop。 `_run` で factory build (`audio.vad.enabled` 条件、 vad extras 未インストール / mic open 失敗の graceful fallback) |
| `config/settings.example.yaml` | 修正 | `audio.host_mic_device: 3` (= nuroum V11、 ユーザ環境固有)。 コメント補強で「null で default、 BlackHole 等 loopback 避ける、 起動時ログから device id 確認」 を明記。 `audio.vad.provider: silero` に default 強化、 `audio.vad.threshold: 0.55` (silero 確率)、 `audio.vad.interrupt_hangover_ms: 200` 追加、 `filler.idle_silence_sec: 8` 追加、 各キーにコメント |
| `README.md` | 修正 | `## 6.10 マイク入力 + VAD (Phase 2.4)` 追加 (仕組み 5 段 / 設定 / self-feedback ガードは β = 物理マイク方針 / ログ例 / graceful degradation / 既知の限界) |
| `ROADMAP.md` | 修正 | Phase 2.4 ✅ + 完了セクション (Phase 2.1 / 2.2 / 2.3 と同じ書式、 設計 pivot とハマりポイントも記録) |
| `tests/unit/test_mic_capture.py` | 新規 | 3 件 (frames yield / open 失敗 raise / stop で iterator 終了) |
| `tests/unit/test_silero_vad_adapter.py` | 新規 | 3 件 (silero load mock + speech / silence reset / chunk_ms 境界) |
| `tests/unit/test_vad_factory.py` | 新規 | 3 件 (silero 成功 / ImportError fallback / energy 強制) |
| `tests/unit/test_player_safe_write.py` | 新規 | 6 件 (race 吸収 4 件 + sticky stop 1 件 + reset 1 件) |
| `tests/integration/test_demo_vad.py` | 新規 | 5 件 (interrupt 発火 / **barge-in 中の interrupt 有効** / silence_ms 累積しない during AI / idle filler / mic_factory=None graceful) |
| `pyproject.toml` | **触らない** | `vad` extras (silero-vad>=5.1.2 + torch>=2.2.0) は既出。 graceful fallback なので必須化しない |
| `docs/phase-2.4-post-deployment-checks.md` | 新規 | 実配信での運用後チェックリスト 10 項目 (false positive / self-feedback / idle filler 体感 / barge-in 反応速度 / マイク機材変更 / Phase 2.4.1 検討トリガー / 配信ログメトリクス / PaMacCore -50 警告) |

---

## 完了した Phase 2.4 のコア vertical

「ホストが喋ると AI が止まる」 「ホストが沈黙すると AI が自発的にフィラーを挟む」 の経路を 1 本通した。

### 設計の重要 pivot (実機 smoke で発覚)

**初期設計** (Plan 時点で確定したつもり、 plan agent も approve):
- Q4 = **α. AI 発話中は VAD interrupt 無効** (= self-feedback 防止のため、 AI が喋ってる間はホスト発話を ignore)

**実機 smoke で問題発覚**:
- ユーザが AI 発話中に「ストップ」 と発話 → `[VAD] host speaking` ログが **出ない** → AI が止まらない
- これは設計通りの動作だが、 **barge-in (= ホストが「ストップ」で AI を止める) という Phase 2.4 の最重要機能が機能しない** = 配信用途として致命的

**修正方針** (ユーザ判断 = A 案):
- AI 発話中ガードを **撤去**、 VAD は常に active
- self-feedback は **物理層** で防ぐ (β = 物理マイク + ヘッドホン)
- `is_ai_speaking` は **silence_ms 累積防止のみに使う** (= AI 終了直後の idle filler 連発防止)
- 万一 self-feedback 残ったら threshold 上げ or Phase 2.4.1 で echo cancel

### 実機 smoke で発見した重大バグ 2 件 (commit 前 fix 済)

**Bug 1: PortAudio race (`-9986` PortAudioError)**
- VAD interrupt → `stop_now` の to_thread teardown と play_worker の進行中 `play_stream.write(chunk)` が同時に PortAudio device を触ってクラッシュ
- 最初の fix: `_safe_write()` で stop_event 立ってる時の write 失敗を graceful break

**Bug 2: PortAudio SIGTRAP (`zsh: trace trap`)**
- VAD interrupt 後、 後続の queued chunk が新しい play_stream を呼んで sd.RawOutputStream を開く → teardown 中の old stream と device 上で C 層競合 → SIGTRAP
- 根本原因: `play_stream` が入口で `_stop_event.clear()` してた → stop_now が立てた flag を後続が消す
- 真の fix: **sticky stop semantics** — auto-clear 撤去、 入口で `is_set()` チェック → 早期 bail (drain producer + PLAYBACK_STOP/aborted publish)。 demo の turn 開始時に `player.reset()` で明示的に clear

### Codex セカンドオピニオン採用の重要点

Codex は実装直後 (smoke 前) のレビューで race を 2 件指摘:

1. **`MicCapture.stop()` が queue full で hang し得る**: vad_task cancel 時に sentinel `await put` が空き待ちで詰まる → `put_nowait` + queue full 時に古いフレーム 1 つ捨てる修正
2. **idle filler task の orphan 化**: vad_worker cancel 後も走り続けて player.close 後の player を触る race → `idle_tasks: set` で track + finally で cancel + gather (return_exceptions=True)

Codex P2 (Ctrl+C idle UX、 silero on event loop の latency) は Future work として handoff doc + ROADMAP に記録。

### CodeRabbit 指摘 (1 件)

- `MicCapture.start()` の double-start ガード抜け → `if self._stream is not None: raise RuntimeError("MicCapture already started")` 追加

### 実機 smoke 結果 (M4 Max + nuroum V11 + qwen3.5:4b + AivisSpeech)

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
[AUDIO] playback_start chunk_id=5 (queued)
[AUDIO] playback_end chunk_id=5               ← sticky stop で即 bail (新 stream 開かず)
[AUDIO] turn complete (total 5962ms)
||PaMacCore (AUHAL)|| Error on line 2796: err='-50'   ← warning、 fatal でない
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
> (cooldown 解除後再度沈黙)
[FILLER] idle decision=no_available_clip      ← clip 個別 60 秒 cooldown
```

### 残された軽微 issue

- **`||PaMacCore (AUHAL)|| Error on line 2796: err='-50'`**: stream teardown 時の Core Audio 警告 (paramErr)。 demo は正常継続、 turn / 次 turn とも問題なし。 SIGTRAP のような fatal ではない
- 対処方針: `docs/phase-2.4-post-deployment-checks.md` に記録、 配信で 1 時間あたり 5 回超出るようなら Phase 2.4.1 で深掘り

---

## 環境状態 (2026-04-29 末時点)

### ローカルサービス

```
AivisSpeech Local Engine    : http://127.0.0.1:10101  (起動中)
Ollama                       : http://127.0.0.1:11434  (起動中)
VTube Studio Plugin API      : ws://0.0.0.0:8001       (起動中、 token 保持済み)
VOICEVOX                     : http://127.0.0.1:50021  (未起動 — fallback test target)
COEIROINK                    : http://127.0.0.1:50032  (未起動 — fallback test target)
```

### Ollama にあるモデル

```
qwen3.5:4b    3.4 GB    (default、 think:false で運用、 first token 200ms 程度で速い)
```

memory `project_qwen_model_options.md` に **qwen3.6-35b-a3b** (Mac Studio に常駐済) のトレードオフ記録済。 4b で問題なければ切替不要。

### macOS 音声出力

```
default output: AItuber Multi  ← 維持 (Phase 2.2 末から変更なし)
```

### マイク device (Phase 2.4 で初配線)

```
audio.host_mic_device: 3  ← 現在 nuroum V11 (16kHz native + 2ch)
```

その他選択肢 (起動時に sd.query_devices() 出力):
- [4] USB PnP Audio Device (1ch, 48kHz)
- [5] BlackHole 2ch ← 絶対避ける (loopback)
- [6] 外部マイク (1ch, 48kHz)
- [9] iPhone のマイク (Continuity 経由)
- [11] Altuber Output ← 絶対避ける (AItuber 自分の声)

device id は USB マイク差し替え / Bluetooth ヘッドホン接続で **変動する** (実例: テスト中に soundcore Liberty 4 Pro を接続したら device 3 が earbud に化けた)。 device 名で固定するなら `audio.host_mic_device: "nuroum V11"`。

### config 状態 (Phase 2.4 関連)

`config/settings.example.yaml`:
```yaml
audio:
  host_mic_device: 3                # nuroum V11 (環境固有、 他環境では要変更)
  vad:
    enabled: true
    provider: "silero"              # ImportError 時 energy 自動 fallback
    threshold: 0.55                 # silero 確率、 0.55 で false positive なし確認済
    min_speech_ms: 120
    interrupt_min_speech_ms: 180    # 確認窓
    interrupt_hangover_ms: 200      # silence_ms 累積防止用
    post_silence_ms: 350

filler:
  enabled: true
  min_expected_latency_ms: 700
  global_cooldown_sec: 20
  idle_silence_sec: 8               # ホスト沈黙でこの秒数経過で idle filler 発火
  answer_gap_ms: 100
```

### Python 環境

```
~/.venv/bin/python3 (Python 3.12.8, uv 管理)
新規依存: silero-vad 6.2.1, torch 2.11.0, torchaudio 2.11.0 (vad extras から)
```

`~/.venv/bin/pip` は **存在しない** (uv 管理)。 追加 install は `uv pip install --python ~/.venv/bin/python3 -e '.[extras]'`。

---

## ユーザーが下した判断と理由 (Phase 2.4)

| 判断 | 選んだ選択肢 | 理由 |
|---|---|---|
| Q1 VAD provider | C. Silero default + ImportError 時 Energy fallback (graceful) | 配信品質に直結。 開発環境では vad extras 未インストールでも graceful 起動 |
| Q2 中断確認窓 | 180ms 連続発話確認 (`audio.vad.interrupt_min_speech_ms`) | 咳・ノイズで誤中断しない |
| Q3 idle filler 沈黙閾値 | 8s + config 露出 (`filler.idle_silence_sec`) | 配信感覚として「ちょっと沈黙が気になる」 程度 |
| Q4 self-feedback ガード | **当初 α (撤去) → 実機 smoke で A 案に変更**: ガード撤去、 物理層で防ぐ | barge-in (=「ストップ」で AI を止める) 機能を成立させるため。 物理マイク + ヘッドホン前提 |
| Q5 マイク未検出時 | graceful (キーボード REPL で Phase 2.3 動作維持) | dev 環境互換 |
| Q6 demo 統合 depth | config 一元 (`audio.vad.enabled: true/false`) | filler / TTS と同パターン |
| 設計 pivot (Q4 撤回) | A 案 (撤去)、 だめだったら echo cancel | barge-in 必須 + 物理層で防げる確率高い + 後で fallback ある |
| 運用後チェック doc | 専用 doc 作成 (`docs/phase-2.4-post-deployment-checks.md`) | 実運用でしか分からない項目を先回り記録 |
| Codex セカンドオピニオン | 取り入れた (mic.stop fix + idle task track) | 実機 smoke 前に race 2 件捕まえられた |
| CodeRabbit | 1 件指摘 → fix (double-start ガード) | 同パターン他箇所にはなし |

---

## 開発規律 (継続)

> 各 Phase で **新規実装したコードには必ずテストを追加**し、 `pytest -q` で **既存 + 新規すべてが pass** することを確認するまで、 次の Phase の作業に着手しない。

Phase 2.4 で 20 件追加して 95 passed まで持っていった。

レビューサイクル (継続):
- 実装本体が固まったタイミングで `coderabbit review --type uncommitted --plain` を回す
- async / concurrency 系の難所は **Codex セカンドオピニオン必須** (Phase 2.3 の drain_task に続いて Phase 2.4 でも 2 件 race を救ってもらった)
- 実機 smoke で **必ず動かす** (Phase 2.4 では smoke で SIGTRAP / 設計 pivot 発見、 統合テスト pass だけでは不十分)

---

## 次セッションでやること

### 選択肢 A: Phase 2.5 (画面キャプチャ + vision LLM) を Plan モードで設計

memory `project_growth_strategy.md` の「配信で映える機能優先」 と memory `project_content_ideas.md` の「ゲーム実況 + AI 相方ツッコミ」 が完成する。 Phase 2.4 の VAD と組み合わせると配信としてかなり強い。

- 既存資産: `pyproject.toml` の core deps に `mss>=9.0.0` + `Pillow>=10.0.0` あり
- config に `screen.*` セクションあり (`enabled`, `interval_sec: 3`, `buffer_size: 5`, `jpeg_quality: 70`, `monitor_index: 1`)
- LLM は qwen3.5:4b multimodal? あるいは別モデル (qwen3-vl) 使う?
- vision LLM 経由で「画面の内容について喋る」 → Phase 2.4 の idle filler が「画面見ますね」 に置き換わる流れ

### 選択肢 B: Phase 2.4.1 (echo cancel + PaMacCore -50 警告対応) を Plan

実配信を 1〜2 回回してから判断する案件。 まだ早い。

### 選択肢 C: 実配信を 1 本やってから判断

`docs/phase-2.4-post-deployment-checks.md` の項目を実配信で集計 → false positive / self-feedback / PaMacCore 警告の頻度を見て、 Phase 2.4.1 vs 2.5 vs その他の優先順位を決める。 これが最も情報量多い。

### 推奨: A (Phase 2.5) を進めつつ、 配信したくなったら C で smoke しに行く

memory `project_growth_strategy.md` 方針に沿うなら A を先。 ただし Phase 2.4 が出たての状態で長時間配信して安定性確認するのも価値あり。

### Step 1: 着手前のヘルスチェック

```bash
cd aituber-copilot

# 全サービス到達確認
curl -s -o /dev/null -w "AivisSpeech: %{http_code}\n" http://127.0.0.1:10101/speakers
curl -s -o /dev/null -w "Ollama: %{http_code}\n" http://127.0.0.1:11434/api/tags
lsof -nP -iTCP:8001 -sTCP:LISTEN

# pytest baseline
~/.venv/bin/python3 -m pytest -q   # → 95 passed が現在の基準

# Phase 2.4 demo 動作確認 (オプション)
~/.venv/bin/python3 -m aituber.demo
# 起動時 [INFO] mic: <name> (16000Hz, mono) が出れば OK
# 8 秒沈黙で [VAD] idle silence + [FILLER] idle が出れば OK

# vad extras 確認 (Phase 2.4 で導入済)
~/.venv/bin/python3 -c "import torch; import silero_vad; print('OK', torch.__version__)"
```

---

## 今日新たに学んだハマりポイント

### 1. **plan が approve されても実機 smoke で設計が崩れることがある**

Phase 2.4 の Q4=α は plan 時点で確定してた。 plan agent もレビューで OK 出した。 でも実機で「ストップ」 と言ったら AI が止まらず、 **核心機能を阻害してた**。

教訓: **設計 → 実装 → テスト → 実機 smoke** のサイクルで、 実機 smoke を「最終確認」 ではなく「設計の最終検証」 として回す。 統合テストが green でも実機で目的の体験が成立してるかは別問題。 Phase 2.3 の「えーっと…」 確認、 Phase 2.4 の「ストップ」 確認、 どちらも実機 smoke で初めて分かったことがあった。

### 2. **PortAudio race は SIGTRAP でクラッシュするので Python 例外で catch できない**

最初の race fix (`_safe_write`) では Python 層の `try: write except: break` で吸収できた。 でも次の race (queued chunk が新ストリーム開く) は **C 層 (libportaudio) で device 上競合** → SIGTRAP で Python が即死、 try/except 効かず。

教訓: 外部 C ライブラリと並行アクセスする時は、 競合を **Python 層で構造的に避ける** 設計が必要。 sticky stop semantics + reset() への refactor がそれ。 Python 例外でゴリ押しは無理。

### 3. **`play_stream` の自動 `_stop_event.clear()` は API 設計のミス**

stop_now の effect が次の play_stream で勝手にクリアされる = 「stop は in-flight 再生のみ止める、 後続には効かない」 という暗黙の契約だった。 これが SIGTRAP race の根本原因。

教訓: stop の effect は **明示的にクリアされるまで sticky** にすべき。 demo の turn 開始時に `player.reset()` を呼ぶ責務を明示化。 これで後続 play_stream が race せず早期 bail する。 同じパターンが SpeechScheduler の `reset_interrupt()` にもあった (Phase 0 scaffold) ので、 既に正しい設計の前例があった = もっと早く気付けた。

### 4. **device id は環境で動的に変わる**

USB マイク差し替え / Bluetooth ヘッドホン接続で device id がシフトする。 テスト中に nuroum V11 (id=3) のつもりで起動したら earbud (= soundcore Liberty 4 Pro) が id=3 になってた → AI 自分の声を拾うリスク。

教訓: device 名固定 (`audio.host_mic_device: "nuroum V11"` のような文字列) も検討。 ただし OS 側の表示名と一致が必要。 起動時 `[INFO] mic: <name>` ログで毎回確認する習慣を post-deployment doc に書いた。

### 5. **silero-vad の eager load 判断は正解だった**

最初の plan で「lazy か eager か」 悩んだが Codex 推奨で eager を選んだ。 これが正解で、 demo 起動時 (= 配信開始前) に ImportError や model load 失敗が発覚するので、 配信中にホスト発話で初めて落ちる事故を防げる。

教訓: ライブラリ load の失敗は **可能な限り起動時に発覚させる**。 配信中に失敗するパスがあると致命的。

### 6. **CodeRabbit + Codex は補完関係**

- CodeRabbit: スタイル / バグパターン / Pythonic イディオム (1 件指摘)
- Codex: async / concurrency / race / 設計穴 (2 件指摘 + 後で smoke で発覚した race の前駆認識)

両方走らせる規律を継続。 特に Codex は async 系難所で鋭い。

### 7. **ユーザの environment 情報を memory に書いてないことが多い**

audio.host_mic_device を nuroum V11 (id=3) に変えた経緯、 macOS 上の input device 一覧、 BlackHole + Multi-Output 構成 — これらは memory に書いてないと次セッションで再質問する羽目になる。 handoff doc には書いてあるので OK だが、 **memory の方が auto-load されるので重要情報は memory にも入れる** 方針に変更した方がよさそう。 (今回は handoff doc で十分)

---

## 重要なコマンド集

### 起動

```bash
cd aituber-copilot

# Phase 2.4 demo (mic + VAD + filler + emotion + VTS 全部 ON)
~/.venv/bin/python3 -m aituber.demo --vtube

# キーボード REPL のみ (audio.vad.enabled: false で起動)
# config を一時編集してから起動
~/.venv/bin/python3 -m aituber.demo

# device id 一覧確認
~/.venv/bin/python3 -c "import sounddevice as sd; print(sd.query_devices())"

# token をリセット (VTS)
rm -f data/vtube_studio_token.txt
```

### テスト

```bash
~/.venv/bin/python3 -m pytest -q                                          # → 95 passed
~/.venv/bin/python3 -m pytest -q tests/unit/test_mic_capture.py           # mic 3 件
~/.venv/bin/python3 -m pytest -q tests/unit/test_silero_vad_adapter.py    # silero 3 件
~/.venv/bin/python3 -m pytest -q tests/unit/test_vad_factory.py           # factory 3 件
~/.venv/bin/python3 -m pytest -q tests/unit/test_player_safe_write.py     # race / sticky 6 件
~/.venv/bin/python3 -m pytest -q tests/integration/test_demo_vad.py       # demo 統合 5 件
```

### コードレビュー

```bash
coderabbit review --type uncommitted --plain --no-color
```

### 状態確認

```bash
# 全サービス到達確認
curl -s -o /dev/null -w "AivisSpeech: %{http_code}\n" http://127.0.0.1:10101/speakers
curl -s -o /dev/null -w "Ollama: %{http_code}\n" http://127.0.0.1:11434/api/tags
curl -s -o /dev/null -w "VOICEVOX: %{http_code}\n" http://127.0.0.1:50021/speakers
curl -s -o /dev/null -w "COEIROINK: %{http_code}\n" http://127.0.0.1:50032/v1/speakers
lsof -nP -iTCP:8001 -sTCP:LISTEN

# Ollama モデル
ollama list
ollama ps

# vad extras 確認
~/.venv/bin/python3 -c "import torch; import silero_vad; print('OK', torch.__version__)"

# macOS 出力 / 入力
~/.venv/bin/python3 -c "import sounddevice as sd; print('out:', sd.query_devices(kind='output')['name'])"
~/.venv/bin/python3 -c "import sounddevice as sd; print('in:',  sd.query_devices(kind='input')['name'])"
```

### Phase 2.5 着手前の準備

```bash
# 既に core deps に mss + Pillow あり、 追加 install 不要のはず
~/.venv/bin/python3 -c "import mss; import PIL; print('OK')"

# vision LLM 候補 (qwen3.5:4b は multimodal 非対応、 qwen2.5-vl 系か別モデル要検討)
ollama list | grep -i vl
```

---

## 残タスク (TaskList)

```
#41 Step 1: mic.py 実装 + unit テスト 3 件                          — completed
#43 Step 2: SileroVADAdapter 本実装 + build_vad factory + unit 6 件 — completed
#48 Step 3: policy.note_interrupt 1 行追加                         — completed
#42 Step 4: demo.py 配線 (_fire_idle_filler + vad_worker)           — completed
#44 Step 5: Codex セカンドオピニオン                                — completed (2 件 race 発見 → fix)
#45 Step 6: CodeRabbit review                                       — completed (1 件指摘 → fix)
#49 Step 7: config + README 更新                                    — completed
#46 Step 8: 手動 smoke (キーボード回帰 / 発話 / 沈黙 / VTS 共存)     — completed (smoke で SIGTRAP / 設計 pivot 発見)
#51 Step 8.1: AI 発話中ガード撤去 (Option A) + silence_ms リセット   — completed
#50 Step 8.2: 運用後チェックドキュメント作成                          — completed
#47 Step 9: ROADMAP 更新 + commit                                   — completed (commit b2b89d8)
```

すべてクリア。 Phase 2.5 (or 2.4.1) のサブタスクは次セッションで Plan モードに入った時に作成。

---

## 引き継ぎチェックリスト (次セッション開始時)

- [ ] このファイル (`docs/handoff-2026-04-29-phase2.4.md`) を読む
- [ ] 必要に応じて前 doc (`docs/handoff-2026-04-29-phase2.3.md`) も読む (Phase 2.3 の判断を拾える)
- [ ] memory `MEMORY.md` インデックス確認 (auto-loaded)
- [ ] `ROADMAP.md` の `## ✅ Phase 2.4` 完了セクションと Phase 2.5 枠を確認
- [ ] サービス起動状態確認 (上記の状態確認コマンド)
- [ ] AivisSpeech / Ollama / VTS が落ちてたら起動依頼
- [ ] vad extras インストール済 (silero-vad 6.2.1 + torch 2.11.0) — 再 install 不要
- [ ] 起動時 `[INFO] mic: <name>` で device 確認 (USB / Bluetooth 機材変更後は要 device id 更新)
- [ ] **次の選択肢を提示** (Phase 2.5 / Phase 2.4.1 / 実配信 smoke のどれを先にやるか)

---

## 個人メモ (今日の特殊事情)

- 1 セッション内で **Phase 2.4 完了** (Phase 2.2 + 2.3 を 2 連続で完了させた前セッションに続く生産性)
- Codex セカンドオピニオン投入 1 回 (2 件 race 発見、 Phase 2.3 と同じく async 系で鋭い)
- CodeRabbit 1 件指摘 (double-start ガード) → fix
- **実機 smoke で 2 件の重大バグ発見** (PortAudio -9986 + SIGTRAP) → 統合テストでは捕まえられない、 実機での最終検証の重要性を再認識
- **設計 pivot 1 件** (Q4=α 撤回) → plan 時点で決めた選択肢が実機で破綻するパターンの初体験 (Phase 2.3 では起きなかった)
- ユーザの判断確認: 「barge-in 機能を成立させるためには Q4=α 撤回が必須」 を即決断、 「だめだったら echo cancel」 という後退路を確保
- 「実際に運用してみて分かることもありそう」 から `docs/phase-2.4-post-deployment-checks.md` 作成依頼が来た = **運用後検証の規律** が確立した
- 1 日で `5888712` (Phase 0/1) → `b2b89d8` (Phase 2.4) まで来ているが、 各 Phase の commit 履歴が clean に分かれている (Phase 単位で 1 commit + 必要に応じて handoff doc commit を間に挟む) のが規律として効いている
- Vercel スキル提案 (UserPromptSubmit hook で自動提案) はこのプロジェクトで全部無視 (memory `project_aituber_overview.md` に明記済) — 今セッションでも何度か出たが全部スルー
- ユーザ環境メモ: マイクは nuroum V11 がメイン (16kHz native + 2ch)、 出力は AItuber Multi (BlackHole 2ch + 物理スピーカー)、 BlackHole loopback はマイク側に絶対選ばないルール
- silero-vad の load 時間は M4 Max で 576ms (推定 1〜3 秒より速かった)、 推論 latency は frame 単位で十分速く idle filler / barge-in とも体感問題なし
