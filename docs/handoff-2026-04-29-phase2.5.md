# Session Handoff — Phase 2.5 完了 → Phase 2.6 / 2.5.1 着手前

最終更新: 2026-04-29 (Phase 2.5 commit 直後)

> セッション圧縮 / 再開時はこの doc 1 つで状態を復元できる。 ROADMAP.md と memory が補完情報。 旧 Phase の handoff (`docs/handoff-2026-04-29-phase2.4.md` 等) は履歴として残置。

---

## 完了サマリ

- **Phase**: 2.5 (画面キャプチャ + vision LLM)
- **commit**: `33753f2` (Phase 2.5: screen capture + vision LLM (qwen3.5:4b vision capability))
- **pytest**: **108 passed** (Phase 2.4 末は 95、 Phase 2.5 で +13)
  - unit: +5 件 (test_screen_capture.py 5 件 + test_local_llm_vision.py 3 件 = 既存 unit に +8、 ただしユニット側の合計は +8 件、 plan 段階の "5+5=10" のうち unit を 5 → 8 に拡張した)
  - integration: +5 件 (test_demo_vision.py)
  - 既存 integration 5 ファイルの fake `_FakeOllama.stream_response` に `images=None` を追加 (回帰修正)
- **新 deps**: なし (mss + Pillow は core deps 既出、 vision extras 不要)

### 何ができるようになったか

1. **`:vision` (or `/vision`) REPL コマンド**: ホストが手動で「画面見て」 と発火。 demo 起動中いつでも可
2. **長沈黙トリガー**: ホスト沈黙 16 秒 (config `vision.silence_sec`) + 60 秒 cooldown (`vision.cooldown_sec`) で AI が自発的に画面コメント
3. **`--vision` CLI フラグ**: 起動時に config の `vision.enabled` を override (`--vtube` と同パターン)
4. **graceful**: mss / Pillow ImportError、 Ollama vision health check 失敗、 capture 失敗、 すべて WARN log + vision disabled、 keyboard REPL は継続

### 5 機構共存

Phase 2.5 で 5 機構が干渉なく動くようになった:
- emotion (Phase 2.1) + TTS fallback (Phase 2.2) + filler (Phase 2.3) + VAD barge-in / idle filler (Phase 2.4) + vision (Phase 2.5)

`~/.venv/bin/python3 -m aituber.demo --vtube --vision` で全機構起動。

---

## 重要な事実発見 (このセッションで判明)

### qwen3.5:4b は vision capability 対応済

```
$ ollama show qwen3.5:4b | grep -A6 Capabilities
  Capabilities
    completion
    vision
    tools
    thinking
```

旧 ROADMAP / handoff の「qwen3.5:4b は multimodal 非対応、 別モデル要検討」 は **誤情報** (おそらく過去セッションで私が思い込んだもの)。 Phase 2.5 では別モデル pull 不要、 既存 qwen3.5:4b の vision で動く。 旧 memory `project_aituber_overview.md` の関連記述は要更新。

### `src/aituber/screen/` モジュールは Phase 0/0.5 scaffold で既に存在していた

- `screen/capture.py` の `ScreenCapturer.capture_jpeg()` (mss + Pillow) はそのまま流用
- `screen/encoder.py` の `jpeg_to_base64()` (data URL prefix なし、 Ollama 互換) もそのまま流用
- `screen/ring_buffer.py` の `ScreenRingBuffer` は Phase 4+ 用で今回未使用残置

`grep -rn "from aituber.screen" src/` でゼロヒットだったので Phase 2.5 で初めて活用。 `src/aituber/vision/` は新規作らない方針 (Plan agent の指摘で素案から修正)。

### Ollama vision API の payload 仕様

POST `/api/chat`:
```json
{
  "messages": [
    {"role": "system", "content": "..."},
    {"role": "user", "content": "...", "images": ["BASE64_NO_PREFIX"]}
  ]
}
```

- **base64 ASCII 文字列** (data URL prefix なし)
- JPEG / PNG / WebP / GIF (1 frame) 対応、 内部で自動リサイズ
- stream=True 完全互換
- `images=[]` (空) と `images=None` は同等扱い

---

## 実装変更点

### 触ったファイル一覧

| ファイル | 種別 | 内容 |
|---|---|---|
| `src/aituber/screen/capture.py` | 拡張 | `capture_jpeg_async()` async wrapper + `build_screen_capture(config)` factory |
| `src/aituber/brain/local_llm.py` | 拡張 | `stream_response` に `images: list[str] \| None = None` 引数 + payload 注入 |
| `src/aituber/brain/base.py` | 拡張 | `BrainClient` Protocol を images 引数対応に拡張 |
| `src/aituber/demo.py` | 拡張 | `DEFAULT_VISION_PROMPT` 定数 + `_fire_vision_comment` + `vad_worker` の vision 経路 + `_main_loop` の `:vision` 分岐 + `vision_holder` + 双方向 cancel + `_run` の vision build + `--vision` CLI flag + `run_turn` の `images` passthrough |
| `config/settings.example.yaml` | 追記 | `vision.*` block 新設 + `screen.*` コメント補強 |
| `README.md` | 追記 | `## 6.11 画面キャプチャ + vision LLM (Phase 2.5)` 追加 + 6.5 末尾の Phase 2 言及を更新 |
| `ROADMAP.md` | 追記 | Phase 2.5 を ✅ 完了セクション化 + Future work 追記 |
| `tests/unit/test_screen_capture.py` | 新規 | 5 件 |
| `tests/unit/test_local_llm_vision.py` | 新規 | 3 件 |
| `tests/integration/test_demo_vision.py` | 新規 | 5 件 |
| `tests/integration/test_demo_*.py` (5 件) | 修正 | fake `_FakeOllama.stream_response` の signature に `images=None` を追加 (回帰修正) |
| `docs/phase-2.5-post-deployment-checks.md` | 新規 | 実配信での運用後チェックリスト 10 セクション |

### 設計の核 (Plan agent + Codex review で固まったもの)

1. **vision_in_flight Event は撤去** → `vision_holder["task"]` 単一状態源 (Phase 2.4 turn_holder と対称、 dead state ガード)
2. **silence_ms と vision_silence_ms は別カウンタ** (filler 発火で reset しない、 host/AI 発話のみで reset、 16 秒で vision がそのまま発火)
3. **OllamaClient は `images: list[str]`** (base64 ASCII を期待、 caller が `asyncio.to_thread(jpeg_to_base64, ...)` で encode、 client 内では encode しない)
4. **vision は run_turn 経由** (`_fire_vision_comment` は run_turn の薄い wrapper、 emotion / filler / vts は None で渡す)
5. **vision_worker 別 task は立てない** (vad_worker 拡張で十分、 EventBus subscribe 二重化のコスト > silence_ms 二重カウンタの複雑度)
6. **vision_llm = OllamaClient(think=False)** ハードコード default (vision は thinking 不要、 4 秒削減)
7. **prompt は config inline** (`vision.prompt: |`、 1 つしかないので assets file 化しない)
8. **Codex 追加の `clear_if_current` callback**: vision task 完了時に `vision_holder["task"]` を identity check で None に戻す (stale ref 防止)

---

## Codex セカンドオピニオン結果 (Step 9)

Phase 2.4 でも 2 件 race を救ってもらった経緯。 今回は 6 観点を投げて以下が返った:

| # | 観点 | 判定 | 修正 |
|---|---|---|---|
| 1 | vision_holder cancel cascade | 要修正 → 修正済 | run_turn の `except Exception` で workers 全 cancel + gather (line 738-743) |
| 2 | vad_worker vtask 二重管理 | 要修正 → 修正済 | `clear_if_current` callback で identity check (line 462-466) |
| 3 | Ollama vision timeout | 要修正 → 修正済 | run_turn の cancel cascade で tts_worker / play_worker orphan 防止 |
| 4 | capture permission denial | 要議論 (smoke 必須) | raise なら WARN swallow で OK、 黒 JPEG は検出不能、 実機確認 |
| 5 | vision_silence_ms / silence_ms race | OK | 同一 vad_worker task 内で更新、 data race ではない |
| 6 | run_turn(images=...) 互換 | OK | images は末尾引数、 既存呼び出し互換 |

**Codex が直接 demo.py に入れた fix**:
1. `run_turn` の `except Exception` で workers 全 cancel + gather (return_exceptions=True) (既存の `except asyncio.CancelledError` と同じ pattern を非 cancel 例外にも適用)
2. vad_worker 内で `clear_if_current` callback を vtask に追加 (vision_holder["task"] が done_task と同一なら None に戻す)
3. `_main_loop` 内の `remember_vision_task` ヘルパ (vision_holder["task"] = task + clear_if_current done_callback の両方を一箇所で)
4. `:vision` の turn preempt 後 (await player.stop_now の後) の vision_holder 再チェック (await 中の race 防止)

これに合わせて `tests/integration/test_demo_vision.py:test_vision_silence_triggers_after_long_silence` の assertion を `vision_holder.get("task") is not None` から `screen.calls >= 1` に変更 (= production の clear_if_current callback で task が即 None に戻る race を assertion から避ける)。

### 残された懸念 (Codex 指摘)

- **smoke 必須**: capture_jpeg_async の `asyncio.to_thread` は task cancel 後も mss/Pillow thread が止まらない (結果は捨てられるが CPU / 権限ダイアログの遅延が一瞬残る可能性)
- **ログノイズ**: `last_vision_at` は成功時だけ更新、 timeout / 黒画面 / permission failure が連続すると 16 秒ごとに再試行 (auto-disable は scope 外、 Phase 2.5.1 候補)
- **テスト不足** (Codex 指摘): 非 cancel 例外時の run_turn worker orphan、 :vision preempt await 中の vad vision 割込、 mss permission denial、 黒 JPEG 系は実機 smoke で確認

---

## CodeRabbit review 結果 (Step 10)

**1 件 finding (potential_issue) → 修正済**:

- `src/aituber/screen/capture.py:8` の module-level `from PIL import Image` が `build_screen_capture` の ImportError graceful fallback を到達不能にしていた (PIL 未インストール時は import 自体が落ちて factory に到達しない) → `capture_jpeg` 内に lazy import を移した

これで CodeRabbit clean。 mss も `mss.mss` (deprecated) → `mss.MSS` に変更 (smoke で出た DeprecationWarning 対応)。 test mock も `MSS` に揃え、 全件 108 passed 維持。

---

## 実機 smoke (Step 10) — 結果

**結果: コア smoke クリア** (M4 Max + soundcore Liberty 4 Pro + qwen3.5:4b vision、 2026-05-01)

```
> :vision
[VISION] capture 721KB jpeg, calling vision LLM
[VAD] idle silence 8.0s, firing filler              ← vision 推論 5s 中に Phase 2.4 idle filler が並走 (設計通り)
[FILLER] idle decision=selected
[FILLER] idle playing normal_thinking_001 (620ms)
[LLM] first token in 4976ms                          ← vision LLM の first token (3-5s 想定通り)
[LLM] first chunk in 5251ms
[CHUNK] "画面右側のチャットが賑わっていて、"
[CHUNK] "左側の VTuber のアバターも可愛らしいですね。"  ← 画面の内容を正確に観察
[TTS] aivis_local synth 481ms, 187KB
[AUDIO] playback_start chunk_id=1
```

確認できたこと:
- `[INFO] Ollama OK (model=qwen3.5:4b)` が text/vision の **2 回**
- `[INFO] mss monitors: [...]` で 4 モニタ環境 (primary 3440x1440 / 縦長 secondary 等) を正しく取得
- `:vision` REPL コマンドで capture + vision LLM + TTS パイプラインが完走
- vision コメント内容が画面と一致 (= vision capability が機能している証拠)
- DeprecationWarning が出ていた `mss.mss` を `mss.MSS` に修正 (warning も消えた)

未 smoke (integration test でカバー済 + Phase 2.4 で類似経路 smoke 済 → 後日実配信で確認):
- vision 中の barge-in (「ストップ」 発話)
- vision 中の通常 turn pre-empt
- `:vision` 連打の skip
- 16 秒沈黙の自動発火

### 補足: 元の (実機 smoke 前) チェックリスト

これから手動で:

```bash
# Step 1: vision capability 確認
ollama show qwen3.5:4b | grep -A6 Capabilities

# Step 2: vision OFF 起動 (Phase 2.4 完全互換)
~/.venv/bin/python3 -m aituber.demo
# 期待: [VISION] / [INFO] mss monitors ログ一切なし、 Phase 2.4 と同じ起動

# Step 3: --vision 起動
~/.venv/bin/python3 -m aituber.demo --vision
# 期待: [INFO] mss monitors: [...] + [INFO] Ollama OK が text/vision の 2 回 + 通常の VAD / Filler ログ

# Step 4: :vision 手動コマンド
> :vision
# 期待: [VISION] capture XKB jpeg, calling vision LLM → 3-5 秒後に画面コメント発話 → [VISION] comment done

# Step 5: 16 秒沈黙で自動発火
# (ホスト無発話で 16 秒待つ)
# 期待: 8 秒で idle filler 「えーっと…」、 さらに 8 秒沈黙で [VAD] idle silence 16.0s, firing vision comment

# Step 6: cooldown 確認
# 60 秒以内にもう一度 16 秒沈黙 → 発火しない (cooldown)

# Step 7: barge-in (vision 中にホスト発話)
# vision 推論中に「ストップ」 → [VAD] host speaking + [INTERRUPT] stopped in <Nms> 200ms 以内

# Step 8: 通常 turn が vision を中断
# vision 中にホストが REPL に文字列入力 → [VISION] user turn starts, cancelling vision → 通常 turn 走る

# Step 9: :vision 連打
> :vision
> :vision
# 期待: 2 回目は [VISION] already in flight, ignoring command

# Step 10: graceful fail
# - macOS Screen Recording permission を System Settings で revoke → mss capture が黒画面 (= [VISION] capture <1KB)
# - vision.model に存在しないモデル名 → 起動時 [WARN] vision LLM not reachable で disabled

# Step 11: 5 機構共存
~/.venv/bin/python3 -m aituber.demo --vtube --vision
> 嬉しいことを言って       # emotion + TTS
> :vision                  # vision
# (16 秒沈黙)              # idle filler + vision
# (ホスト「ストップ」)      # barge-in
# 期待: 全機構が干渉なく動作、 turn 完走
```

---

## 残された軽微 issue (commit 時点)

### Phase 2.4 から継続

- **`||PaMacCore (AUHAL)|| Error on line 2796: err='-50'`** (Phase 2.4): stream teardown 時の Core Audio 警告。 demo 正常継続。 Phase 2.4.1 候補

### Phase 2.5 で新たに認識

- **mss の OS permission 失敗時の挙動**: macOS Screen Recording permission reject 時、 mss は黒画面 JPEG を返す (raise しない可能性)。 vision LLM はそれでも何か返す → 配信で意味不明コメントが出る。 検出方法は別 commit で考える (Phase 2.5.1 候補)
- **`asyncio.to_thread(mss/Pillow)` cancel 不能**: vision task cancel しても thread 自体は完走 (CPU を一瞬占有)。 通常配信では問題ないが、 連続 cancel で thread leak の懸念ゼロではない (運用観察)
- **vision LLM の thinking 経路**: text 用 OllamaClient は config の `local_llm.think: false` を使うが、 vision_llm は **ハードコード `think=False`**。 `vision.think` を config 露出するのは Phase 2.5.1 候補

---

## 次セッションでやること

### 選択肢 A: Phase 2.5.1 (vision の運用観察 → improvements)

Phase 2.5 を実配信で 1〜2 回回してから判断。 候補:
- mss permission 事前 health check
- 連続 capture 失敗で auto-disable
- vision 履歴を vision_prompt に append (= 同じネタ連発防止)
- vision での emotion 判定 (`<emotion>` タグを vision_prompt に instruction で出させる)
- `vision.think` の config 露出
- Ollama vision capability の事前確認 (`/api/show`)

### 選択肢 B: Phase 2.6 (= Phase 3 配信運用へ進む)

ROADMAP `## 📋 Phase 3 — 配信運用 (コメント・記憶)` に進む:
- YouTube Live Chat connector
- CommentSelector
- memory_cards への書き込み
- viewer_profiles
- running_gags cooldown

これは Phase 3 のフルスコープ。 Phase 2 系がほぼ揃ったので、 配信運用を 1 本回せる状態に近づく。

### 選択肢 C: 実配信を 1〜2 本やってから判断

Phase 2.4.1 / 2.5.1 の優先度判断材料を集める。 `docs/phase-2.4-post-deployment-checks.md` + `docs/phase-2.5-post-deployment-checks.md` の項目を実配信で集計。 これが情報量最多。

### 推奨: A (Phase 2.5.1) ではなく **C で実配信** → memo を踏まえて B (Phase 3) に着手

memory `project_growth_strategy.md` の YouTube → スター 1000 戦略では「機能拡張より実配信ループ」 を優先。 Phase 2 系は Phase 2.5 で完成と見て、 配信側に進む方が筋。

---

## 引き継ぎチェックリスト (次セッション開始時)

- [ ] このファイル (`docs/handoff-2026-04-29-phase2.5.md`) を読む
- [ ] 必要に応じて前 doc (`docs/handoff-2026-04-29-phase2.4.md`) も読む
- [ ] memory `MEMORY.md` インデックス確認 (auto-loaded)
- [ ] `ROADMAP.md` の `## ✅ Phase 2.5` 完了セクションを確認
- [ ] サービス起動状態確認:
  ```bash
  curl -s -o /dev/null -w "AivisSpeech: %{http_code}\n" http://127.0.0.1:10101/speakers
  curl -s -o /dev/null -w "Ollama: %{http_code}\n" http://127.0.0.1:11434/api/tags
  lsof -nP -iTCP:8001 -sTCP:LISTEN
  ollama show qwen3.5:4b | grep -A6 Capabilities    # vision 対応確認
  ~/.venv/bin/python3 -c "import mss, PIL; print('OK')"
  ```
- [ ] AivisSpeech / Ollama / VTS が落ちてたら起動依頼
- [ ] `~/.venv/bin/python3 -m pytest -q` で 108 passed 確認
- [ ] 起動時 `[INFO] mss monitors: ...` で実モニタ index 確認 (USB / HDMI 抜き差しで動くため)
- [ ] 配信開始前に `:vision` で 1 回試して capture / vision LLM が両方動くこと確認
