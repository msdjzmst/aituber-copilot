# Session Handoff — Phase 2.2 + 2.3 完了 → Phase 2.4 着手前

> 2026-04-29 のセッション末尾、 `/compact` 直前のスナップショット。
> 同日中に Phase 2.2 (TTS フォールバック) と Phase 2.3 (フィラー実行) を 2 連続で完了させた。
> **前 doc**: `docs/handoff-2026-04-29-phase2.1.md` (Phase 2.1 末) も併読推奨。

---

## TL;DR (3 行)

1. **Phase 2.2 完了** (`d3fd0cc`): TTSRouter buffered fallback + demo の `build_tts_router(config)` 切替 + name / last_used_client_name / 0 byte / CancelledError の明示
2. **Phase 2.3 完了** (`318e786`): 起動時 pre-render + first_token timeout 監視 + Codex 推奨の **drain_task パターン** で filler 再生中も LLM 受信を並行継続 + 「えーっと…」 → answer のシームレス連結を実機実証
3. **次は Phase 2.4** (マイク入力 + Silero VAD): ホスト発話で AI 中断 + 沈黙時 idle filler trigger (Phase 2.3 基盤 + Phase 2.4 VAD で自動的に手に入る、 専用 Phase 不要)

---

## リポジトリ状態

### Git

```
branch: main (remote 無し、 ローカルのみ — push 禁止ルール)
commits:
  318e786 Phase 2.3: filler execution (prerender + first_token timeout + drain_task)   ← NEW
  d3fd0cc Phase 2.2: TTS fallback (TTSRouter buffered + demo integration)              ← NEW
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
75 passed (52 Phase 2.1 末 + 9 Phase 2.2 unit/integration + 11 Phase 2.3 unit/integration + 3 misc)
コマンド: ~/.venv/bin/python3 -m pytest -q
```

数値内訳:
- Phase 2.2: unit 9 件 (`test_tts_router.py`) + integration 3 件 (`test_demo_tts_fallback.py`) = 12 件追加
- Phase 2.3: unit 7 件 (`test_filler_prerender.py`) + integration 4 件 (`test_demo_filler.py`) = 11 件追加

---

## Phase 2.2 で触ったファイル (Phase 2.2 完了時点 = `d3fd0cc`)

| ファイル | 種別 | 内容 |
|---|---|---|
| `src/aituber/tts/router.py` | 修正 | buffered fallback (chunk-buffered で重複再生防止) + `name = "router"` + `last_used_client_name` + 0 byte 失敗判定 + `CancelledError` 即 raise + ログ整備 |
| `src/aituber/demo.py` | 修正 | `build_tts_client("aivis_local", ...)` → `build_tts_router(config)` 切替 + `_check_aivis` → `_check_tts_router` rename + `_warmup_tts_pipeline` を router 経由 + `[TTS] {used} synth ...` で実 client 名表示 |
| `config/settings.example.yaml` | 微修正 | `tts.primary` / `tts.fallback_order` のコメント明確化 |
| `README.md` | 修正 | `## 6.8 TTS フォールバック (Phase 2.2)` セクション追加 |
| `tests/unit/test_tts_router.py` | 新規 | 9 件 (primary 成功 / yield 前例外 / yield 中例外 / 0 byte / CancelledError / 全失敗 / last_used 更新 / warmup 部分失敗 / warmup 全失敗) |
| `tests/integration/test_demo_tts_fallback.py` | 新規 | 3 件 (primary OK / fallback / health check 部分失敗で起動継続) |

**検証**: 実機 smoke で AivisSpeech 落とし → 3 段 fallback → dummy 着地 → turn 完走 372ms (= 配信プロセスは死なない) を確認。

---

## Phase 2.3 で触ったファイル (Phase 2.3 完了時点 = `318e786`)

| ファイル | 種別 | 内容 |
|---|---|---|
| `src/aituber/filler/prerender.py` | 新規 | `PrerenderedFillers` (read-only id → bytes 辞書) + `prerender_fillers(library, router)` (起動時に各 clip text を TTS で合成、 個別失敗 / 0 byte は graceful skip + WARN ログ + `CancelledError` 即伝播) |
| `src/aituber/demo.py` | 修正 | filler imports + `run_turn` シグネチャに filler 引数 4 つ追加 + `fire_filler` ヘルパ + **`llm_worker` を drain_task パターンに書き換え** + `play_worker` の最初に filler_task の完了を 1 度だけ await + `_main_loop` / `_run` の連結 + 起動時 prerender ([INFO] Filler: pre-rendered N/M clips ログ) |
| `src/aituber/tts/router.py` / `src/aituber/filler/prerender.py` / `src/aituber/demo.py` の 6 箇所 | バグ修正 | CodeRabbit 指摘: `exc or "(no message)"` (Exception object は常に truthy で fallback 効かない) を `str(exc) or "(no message)"` に統一。 Phase 2.1 から残ってた既存バグも一掃 |
| `config/settings.example.yaml` | 微修正 | `filler.enabled: true` + コメント明確化 (false で Phase 2.2 互換、 `answer_gap_ms` は Phase 2.4 用) |
| `README.md` | 修正 | `## 6.9 フィラー (Phase 2.3)` 追加 (仕組み 6 段 / 設定 / ログ例 / 設計トレードオフ / graceful degradation) |
| `ROADMAP.md` | 修正 | Phase 2.2 ✅ + Phase 2.3 ✅ + 完了セクション 2 つ追加 |
| `tests/unit/test_filler_prerender.py` | 新規 | 7 件 (全成功 / 個別失敗 skip / 0 byte skip / 全失敗 empty / ログ summary / request_id 形式 / CancelledError 即伝播) |
| `tests/integration/test_demo_filler.py` | 新規 | 4 件 (`_SlowOllama` で deterministic 遅延: filler fires when slow / skipped when fast / disabled when no prerender / cooldown across 2 turns) |

---

## 完了した Phase 2.3 のコア vertical

LLM first token が遅い時に「死んだ間」 を消す経路を 1 本通した。

### Codex セカンドオピニオン採用の重要点

**初期設計のミス** (私): `await fire_filler()` で完了まで待つ → filler 600ms 中に LLM delta が来ても受信していない → answer first chunk が遅れる = **配信体験を損なう**

**Codex 推奨の修正** (採用): **drain_task パターン**
- `drain_task` が背景で `async for delta in stream` を回し、 sentinel + 例外も含めて `asyncio.Queue` に投入
- main は `asyncio.wait_for(q.get(), timeout=...)` で first item を timeout 監視
- timeout 時は `fire_filler` を `asyncio.create_task` (await **しない**) で起動 → main は `q.get()` を継続 → filler 再生中も LLM delta は queue に貯まる
- `play_worker` の最初に `await filler_task` で 1 度だけ直列化 (Memory player でも Realtime player でも整合)
- `CancelledError` 時に drain_task + filler_task を cancel + gather で必ず cleanup

### 実機 smoke 結果 (M4 Max + qwen3.5:4b + AivisSpeech)

`min_expected_latency_ms: 100` (smoke 用に一時下げた、 commit 後に 700 へ復元):

```
> こんにちは
[FILLER] decision=selected
[FILLER] playing normal_thinking_001 (620ms)     ← 「えーっと…」 がスピーカーから出る
[LLM] first token in 359ms                       ← filler 中に first token 受信 (drain_task 効果)
[CHUNK] "こんにちは！"                              ← chunker 蓄積
[TTS] aivis_local synth 252ms, 66KB              ← filler 中に裏で TTS 合成
[AUDIO] playback_start chunk_id=1                 ← filler 完了 → answer chunks を順次再生
[AUDIO] turn complete (total 4214ms)
```

ユーザの聴感: **「えーっと…」 → 「こんにちは！何かお手伝いできることはありますか？」 がシームレスに繋がった**。

### default 700ms の場合

qwen3.5:4b warm 状態だと長 prompt でも first token が **214ms** で来てしまうので **ほぼ filler は出ない** (= filler stage に入らない、 通常パイプラインだけ動く)。 これは Phase 1 の qwen3.5:4b 速度設計の利点が効いている。 cold start や 35b モデル切替時に自然に発火する想定。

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

memory `project_qwen_model_options.md` に **qwen3.6-35b-a3b** (Mac Studio に常駐済) のトレードオフを記録済。 4b で問題なければ切替不要。

### macOS 音声出力

```
default output: AItuber Multi  ← 維持 (Phase 2.2 末から変更なし)
```

### config 状態

`config/settings.example.yaml` の Phase 2.3 関連:
```yaml
filler:
  enabled: true
  library_path: "assets/fillers/fillers.example.json"
  min_expected_latency_ms: 700      ← default に復元済 (smoke 中は 100 に下げて確認)
  global_cooldown_sec: 20
  answer_gap_ms: 100                ← Phase 2.3 では未使用、 Phase 2.4 で活用予定
```

### Python 環境

```
~/.venv/bin/python3 (Python 3.12.8, uv 管理)
新規依存: なし (asyncio / logging で完結)
```

Phase 2.4 で **silero-vad / torch** が初めて導入される (`pyproject.toml` の `vad` extras に既に記載あり、 `pip install -e '.[vad]'` で入る)。

---

## ユーザーが下した判断と理由 (Phase 2.2 + 2.3)

| 判断 | 選んだ選択肢 | 理由 |
|---|---|---|
| Phase 2.2 buffered vs streaming fallback | buffered (Codex 推奨で確認) | demo の tts_worker が元々 buffered だったので挙動劣化ゼロ。 yield 中の primary 例外で重複再生する corner case を構造的に排除 |
| Phase 2.3 トリガー | A. 推定遅延 (first token 700ms timeout) | 配信体験が自然 + Phase 2.3 単独で完結 |
| Phase 2.3 音声ソース | γ. 起動時 pre-render (TTS で合成 → メモリ常駐) | wav 運用負荷ゼロ + 配信中の filler latency ゼロ |
| Phase 2.3 demo 統合 depth | i. config 一元 (`filler.enabled: true/false`) | filler は内部完結なので CLI flag 不要 |
| C 案 (沈黙時 idle filler) | 専用 Phase 作らない | Phase 2.3 (発火基盤) + Phase 2.4 (Silero VAD で沈黙検出) の合算で自動的に手に入る。 Phase 2.4 のスコープに「沈黙 trigger 配線」 を組み込む前提 |
| Phase 2.3 の SpeechScheduler 統合 | 統合しない (Option III ハイブリッド採用) | `SpeechScheduler._answer_lock` / `_interrupted` の真価は Phase 2.4 マイク中断で出る。 今 demo に入れると既存テスト破壊リスク + scope 過大 |
| Codex セカンドオピニオン | 取り入れた (drain_task に書き換え) | 私の初期設計は filler 中に LLM 受信を止めるバグあり。 Codex 指摘で answer first chunk の体感 latency 最小化を達成 |
| 既存 OSS 借用 | しない方針 (2026-04-29 確定) | Open-LLM-VTuber 含め、 独自設計のオリジナル AItuber 配信補助を売りにする。 memory `reference_open_llm_vtuber.md` 参照 |
| Growth 戦略 | YouTube 配信 → プレイ動画化 → GitHub スター 1000 達成 | memory `project_growth_strategy.md` に記録。 「配信で映える機能」 を Phase 計画の優先順位に反映 (Phase 2.5 vision を早めに着手したい) |

---

## 開発規律 (継続)

> 各 Phase で **新規実装したコードには必ずテストを追加**し、 `pytest -q` で **既存 + 新規すべてが pass** することを確認するまで、 次の Phase の作業に着手しない。

Phase 2.2 で 12 件、 Phase 2.3 で 11 件追加して 75 passed まで持っていった。 Phase 2.4 でも同じ規律で進める。

レビューサイクル (継続): 実装本体が固まったタイミングで `coderabbit review --type uncommitted --plain` を回す + Codex セカンドオピニオン (難所のみ)。 Phase 2.3 では Codex の drain_task 指摘で重大設計ミスを fix できた = **Codex は async / concurrency 系の難所で特に有効**。

---

## 次セッションでやること

### Step 1: Phase 2.4 (マイク + Silero VAD) を Plan モードで設計

**Phase 2.4 — マイク入力 + VAD** を Plan モードで設計する。

- 既存資産:
  - `pyproject.toml` の `vad` extras に `silero-vad>=5.1.2` + `torch>=2.2.0` あり (まだインストールしてない)
  - `src/aituber/audio/player.py` の `stop_now()` で player 中断は可能
  - `src/aituber/filler/scheduler.py` の `SpeechScheduler` に `_interrupted` Event あり (まだ demo 統合されていない)
  - Phase 2.3 で作った `PrerenderedFillers` + `FillerPolicy` がそのまま idle filler trigger に流用可能
- 実装目標:
  - マイクから音声を取得 (sounddevice の InputStream)
  - Silero VAD でフレーム単位に発話検出
  - ホスト発話 (= 音声 N ms 連続) → `player.stop_now("user_speak")` で AI 発話を中断
  - 沈黙 N 秒 → 既存 `fire_filler` を呼んで idle filler trigger (Phase 2.3 基盤を流用)
- 必要そうな新規モジュール:
  - `src/aituber/audio/mic.py` (新規): InputStream → frame queue
  - `src/aituber/audio/vad.py` (新規): Silero VAD wrapper
  - `src/aituber/demo.py` の修正: `vad_worker` 追加、 stop_now / idle_filler の trigger 配線
- 依存追加: `pip install -e '.[vad]'` を実行する必要がある (silero-vad + torch)
- マイクデバイス選択: `audio.host_mic_device` (config) で BlackHole 経由のフィードバック loop を防ぐ ← 重要
- AItuber 音声を Gemini Input に戻さない原則 (`README.md` Section 9.1) を VAD 経路でも維持

### Step 2: 着手前のヘルスチェック

```bash
# 全サービス到達確認
curl -s -o /dev/null -w "AivisSpeech: %{http_code}\n" http://127.0.0.1:10101/speakers
curl -s -o /dev/null -w "Ollama: %{http_code}\n" http://127.0.0.1:11434/api/tags
lsof -nP -iTCP:8001 -sTCP:LISTEN

# pytest baseline
~/.venv/bin/python3 -m pytest -q   # → 75 passed が現在の基準

# Phase 2.3 demo 動作確認 (オプション)
~/.venv/bin/python3 -m aituber.demo
# 起動時 [INFO] Filler: pre-rendered 5/5 clips ... が出れば OK

# vad extras インストール (Phase 2.4 で必要)
~/.venv/bin/pip install -e '.[vad]'
```

### Step 3: Phase 2.4 設計の重要 open question

- ホストマイク device の選択 UX (config で device id 固定 vs 起動時に list して選ばせる)
- VAD の sensitivity / chunk size のチューニング (Silero default のまま vs config 露出)
- 「ホスト発話で AI 中断」 の cooldown (即中断 vs 200ms 確認窓)
- idle filler trigger の発火条件 (沈黙 N 秒、 何秒が適切か。 5s? 10s?)
- マイクから取った音声を **どこにも送らない** (Gemini や LLM に渡さない、 純粋に VAD 用) ← 強い制約

### Step 4 (オプション): Phase 2.5 を先にやる選択肢

Phase 2.4 (VAD) より **Phase 2.5 (画面キャプチャ + vision LLM)** の方が「配信で映える」 軸では強い。 memory `project_content_ideas.md` の 1 つ目アイデア (ゲーム実況 + AI 相方ツッコミ) は Phase 2.5 で完成する。 ユーザに優先順位を確認する余地あり。

---

## 今日新たに学んだハマりポイント

### 1. `exc or "(no message)"` は Exception object が常に truthy で機能しない

CodeRabbit 指摘で発覚。 `e or fallback` パターンは int / str / None なら有用だが、 Exception object は常に truthy なので fallback 不能。 **`str(exc) or fallback`** が正解。 Phase 2.1 / 2.2 / 2.3 のコードに 6 箇所あった既存バグを Phase 2.3 commit で一掃。

**教訓**: Pythonic な「`x or default`」 イディオムは型ごとに truthy 判定が違う。 Exception / 自作クラスでは `__bool__` を override しない限り常に True。 ログ用途では `str(...)` で文字列化してから or にかけるのが安全。

### 2. Codex セカンドオピニオンで async 設計の重大ミスを発見

私の初期設計は `await fire_filler()` で完了まで待っていた → filler 600ms 中に LLM delta を 1 件も受信していない → answer first chunk が遅れる。 Codex の **drain_task パターン** (背景タスクが queue に投入し続け、 main は queue.get で取り出す) で、 filler 中も LLM 受信 + TTS 合成が並行に進む設計に書き直した。 Phase 2.3 の核心動作はこの設計のおかげで成立した。

**教訓**: async / concurrency 系の設計は **「並行に動くべきタスクを直列化していないか」** が常に問われる。 Codex に投げる前に「fire-and-forget vs await の境界」 を意識する。

### 3. `RealtimeSoundDevicePlayer` には内部 `_play_lock` がある

production player は `play_stream` を `async with self._play_lock` で囲ってる (player.py:207) ので **複数 play_stream 呼び出しは自動直列化**。 一方 `InterruptibleMemoryAudioPlayer` (test 用) は「最後の play_stream が勝つ」 (`stop_now("new_playback")` で前のを止める) 設計。 demo 側で `play_worker` の最初に `await filler_task` を 1 度だけ入れることで両 player 互換になる。

**教訓**: production と test 用 player の **直列化セマンティクス** が違う場合、 demo 側で明示的に gate する方が両方互換 + 設計意図が明文化される。

### 4. qwen3.5:4b は warm 状態だと長 prompt でも first token 200ms 程度

Phase 1 の handoff doc に「first token 174ms」 と記録済みだったが、 Phase 2.3 で `min_expected_latency_ms: 700` (default) では **ほぼ filler が発火しない** ことが実機で確認された。 これは利点だが、 smoke で発火を見るには一時的に `100` に下げる必要があった。 cold start や 35b モデル切替時には自然に発火する想定。

**教訓**: 自プロジェクトの LLM 速度を Phase 計画に反映する。 「default で発火しない機能」 は smoke 用の代替設定 + 統合テストで動作保証する。

### 5. コードベース全体の同パターンバグを CodeRabbit が拾える

CodeRabbit は 1 箇所しか指摘しなかったが、 grep で同パターンを検索したら 6 箇所同じバグがあった。 Phase 2.1 / 2.2 で書いた既存コードまで踏襲してた。 Phase 2.3 の commit で全箇所一括 fix することで「既存バグの掃除」 も同時に完了。

**教訓**: CodeRabbit は重複指摘を抑制するっぽい (1 箇所だけ拾って残りは sample 扱い)。 指摘パターンを `grep -rn` で全検索して同種を一括 fix する習慣を持つ。

---

## 重要なコマンド集

### 起動

```bash
cd aituber-copilot

# Phase 2.3 demo (filler enabled, default min_latency 700ms)
~/.venv/bin/python3 -m aituber.demo

# Phase 1.5 / 2.1 + 2.3 demo (VTS + emotion + filler 全部 ON)
~/.venv/bin/python3 -m aituber.demo --vtube

# filler 強制発火 (smoke 用、 config の min_expected_latency_ms を 100 に下げる)
# config/settings.example.yaml で `min_expected_latency_ms: 100` に変更してから起動
# smoke 後に 700 に戻すこと

# token をリセットしたい時
rm -f data/vtube_studio_token.txt
```

### テスト

```bash
~/.venv/bin/python3 -m pytest -q                                          # → 75 passed
~/.venv/bin/python3 -m pytest -q tests/unit/test_filler_prerender.py      # prerender 7 件
~/.venv/bin/python3 -m pytest -q tests/integration/test_demo_filler.py    # demo 統合 4 件
~/.venv/bin/python3 -m pytest -q tests/unit/test_tts_router.py            # router 9 件
~/.venv/bin/python3 -m pytest -q tests/integration/test_demo_tts_fallback.py  # fallback 3 件
```

### コードレビュー

```bash
coderabbit review --type uncommitted --plain --no-color   # 未 commit の差分をレビュー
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

# macOS 出力
~/.venv/bin/python3 -c "import sounddevice as sd; print(sd.query_devices(kind='output')['name'])"

# マイク入力 (Phase 2.4 で使う)
~/.venv/bin/python3 -c "import sounddevice as sd; print(sd.query_devices(kind='input')['name'])"
```

### Phase 2.4 着手前の準備

```bash
# vad extras インストール
~/.venv/bin/pip install -e '.[vad]'
~/.venv/bin/python3 -c "import torch; import silero_vad; print(torch.__version__)"
```

---

## 残タスク (TaskList)

```
#34 Step 1: prerender.py 実装 + unit テスト 6 件        — completed (今セッション)
#38 Step 2: demo.py 修正 + integration テスト 4 件      — completed (今セッション)
#40 Step 3: Codex セカンドオピニオン                    — completed (今セッション、 drain_task 指摘で書き直し)
#35 Step 4: CodeRabbit review                          — completed (今セッション、 1 件指摘 → 6 箇所一括 fix)
#39 Step 5: config + README 更新                       — completed (今セッション)
#37 Step 6: 手動 smoke (回帰 / 発火 / cooldown / VTS 共存) — completed (今セッション、 「えーっと…」 実機確認)
#36 Step 7: ROADMAP 更新 + commit                      — completed (今セッション)
```

すべてクリア。 Phase 2.4 のサブタスクは次セッションで Plan モードに入った時に作成。

---

## 引き継ぎチェックリスト (次セッション開始時)

- [ ] このファイル (`docs/handoff-2026-04-29-phase2.3.md`) を読む
- [ ] 必要に応じて前 doc (`docs/handoff-2026-04-29-phase2.1.md`) も読む (Phase 2.1 の判断を拾える)
- [ ] memory `MEMORY.md` インデックス確認 (auto-loaded)
- [ ] `ROADMAP.md` の `## ✅ Phase 2.3` 完了セクションと `## 🚧 Phase 2` のサブ Phase 枠を確認
- [ ] サービス起動状態確認 (上記の状態確認コマンド)
- [ ] AivisSpeech / Ollama / VTS が落ちてたら起動依頼
- [ ] vad extras 未インストールなら `~/.venv/bin/pip install -e '.[vad]'`
- [ ] **Phase 2.4 (マイク + Silero VAD) を Plan モードで設計開始** が推奨ルート
- [ ] (オプション) Phase 2.5 (画面キャプチャ + vision LLM) を先にやるかユーザに確認する余地あり (memory `project_growth_strategy.md` の「配信で映える機能優先」 方針)

---

## 個人メモ (今日の特殊事情)

- 1 セッション内で **Phase 2.2 + 2.3 の 2 Phase 完了** という生産性の高い回。 既存資産 (TTSRouter scaffold / FillerPolicy scaffold) の活用比率が高かったのが効いた
- Codex セカンドオピニオン 2 回投入 (Phase 2.2 で TTSRouter.name / CancelledError 等の重要指摘、 Phase 2.3 で drain_task パターンの重大設計修正)。 **async / concurrency 系の難所では Codex は鋭い**
- CodeRabbit 1 件指摘 → 6 箇所一括 fix (Phase 2.1 から残ってた既存バグも掃除) → 「指摘パターンの全検索」 を作業フローに組み込めた
- ユーザの判断確認: 「既存 OSS は使わない方針」 + 「YouTube 配信 → GitHub スター 1000 戦略」 を memory に記録 → 今後の Phase 設計時の優先順位判断に効く
- Phase 2.3 smoke で「えーっと…」 が実機で出た瞬間 = 設計の最終確認。 統合テストが green でも実機で音が出るかは別問題、 という規律を維持できた
- Vercel スキル提案 (UserPromptSubmit hook で自動提案) はこのプロジェクトで全部無視 (memory `project_aituber_overview.md` に明記済) — 今セッションでも何度か出たが全部スルー
- 1 日で `5888712` (Phase 0/1) → `318e786` (Phase 2.3) まで来ているが、 各 Phase の commit 履歴が clean に分かれている (Phase 単位で 1 commit + 必要に応じて handoff doc commit を間に挟む) のが規律として効いている
