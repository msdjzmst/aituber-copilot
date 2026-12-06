# Session Handoff — Phase 2.1 完了 → Phase 2.2 着手前

> 2026-04-29 のセッション末尾、 `/compact` 直前のスナップショット。
> 次セッションでこのファイルを真っ先に読めば、 直前の判断の根拠込みで状態が完全復元できる。
> **前 doc**: `docs/handoff-2026-04-28-phase1.5.md` (Phase 1.5 末) も併読すると Phase 1.5 起源の判断が拾える。

---

## TL;DR (3行)

1. **Phase 2.1 完全に締まった** (`<emotion>` タグ → VTS hotkey trigger / 52 tests passed / commit `2b87696`)
2. 実機 smoke 4 ケース全 pass (happy / surprised / thinking 発火確認、 apology は hotkey 不在で graceful WARN 続行)
3. **次は Phase 2.2** (TTS フォールバック: AivisLocal 失敗時に AivisCloud → VOICEVOX → Dummy へ自動切替) を Plan モードで設計から着手する

---

## リポジトリ状態

### Git

```
branch: main (remote 無し、 ローカルのみ — push 禁止ルール)
commits:
  2b87696 Phase 2.1: <emotion> tag → VTS hotkey trigger                ← NEW
  1e95c3c docs: handoff snapshot — Phase 1.5 done, ready for Phase 2
  46e8501 Phase 1.5: --vtube flag + VTS authenticate / hotkey enumeration
  42c21d0 docs: handoff snapshot before /compact
  7c6a19e Phase 1 polish: Codex review fixes + VTS docs
  5888712 Initial commit: Phase 0/0.5 scaffold + Phase 1 realtime pipeline
```

### pytest

```
52 passed (33 既存 + 14 unit + 5 integration)
コマンド: ~/.venv/bin/python3 -m pytest -q
```

### Phase 2.1 で触った/作ったファイル (10 files)

| ファイル | 種別 | 内容 |
|---|---|---|
| `src/aituber/brain/emotion_parser.py` | 新規 | `EmotionTagExtractor` (delta 越境 + 部分閉じタグ保持) + `EmotionCooldown` (per-emotion debouncer) |
| `src/aituber/brain/local_llm.py` | 修正 | `OllamaClient.stream_response` に `system: str \| None = None` 追加 (backward compat) |
| `src/aituber/demo.py` | 修正 | `_build_system_prompt(emotion_keys)` + `run_turn` / `_main_loop` シグネチャ拡張 + `fire_emotion` ヘルパ (graceful WARN) |
| `config/settings.example.yaml` | 修正 | `vtube.emotion_cooldown_sec: 3` 追加 + `emotion_hotkeys` の Phase 2 注釈削除 |
| `README.md` | 修正 | `## 6.7 表情切替 (Phase 2.1)` セクション追加 |
| `ROADMAP.md` | 修正 | `## 🚧 Phase 2` 進行中マーク + `## ✅ Phase 2.1` 完了セクション + 2.2/2.3/2.4/2.5 サブ Phase 枠 |
| `tests/unit/test_emotion_parser.py` | 新規 | extractor 9 (CodeRabbit 指摘で部分閉じタグ + 不正タグ回帰 +2) + cooldown 3 = 12 件 |
| `tests/unit/test_local_llm_system.py` | 新規 | system 引数 backward compat 2 件 |
| `tests/integration/test_demo_emotion.py` | 新規 | `run_turn` の emotion trigger 5 件 (triggered / no vts / cooldown / unknown / failure) |
| `tests/integration/test_demo_pipeline.py` | 修正 | `_FakeOllama.stream_response` を `*, system=None` に拡張 (回帰維持) |

---

## 完了した Phase 2.1 機能

### コア vertical

LLM 出力 → tag 抽出 → vts.set_expression_by_emotion → ひよりの動き、 という 1 本の経路を最小スコープで通した。

- system prompt を `vtube.emotion_hotkeys` のキー集合 (`happy/surprised/thinking/apology`) から動的構築 (`_build_system_prompt`)
- LLM stream の delta から `<emotion>label</emotion>` を抽出 (`EmotionTagExtractor.feed`、 token 越境ケース対応 + 部分閉じタグ保持)
- 抽出後の clean text のみを `JapaneseResponseChunker` に流す → TTS にタグ漏洩なし
- `vts.set_expression_by_emotion(label, mapping=emotion_hotkeys)` で trigger
- 同 emotion 連発を `EmotionCooldown` (default 3s) で抑止、 セッション持続 (turn 跨ぎで状態保持)
- vts=None / hotkey 不在 / API エラーは WARN だけで turn は graceful 続行

### CodeRabbit 指摘 + 修正

初版 `EmotionTagExtractor` は `rfind("<")` で **最後の** `<` を検査していたため、 `<emotion>happy</em` の状態 (open 完了 + close 未完成) で **buf 全体が clean として TTS に流れる** バグ。 `find("<")` (**最初の** `<`) + 「先頭の `<` が emotion tag 関連でないなら 1 文字 flush + 残り再検査」 のループに修正。 回帰テスト 2 件追加 (部分閉じタグ + 不正タグ混入)。

### 実機 smoke 結果 (M4 Max + qwen3.5:4b + ひより無料版)

```
> うれしいことをいって
[EMOTION] triggered happy -> hotkey a1a3a491498f4706ab363519b7bde0b2
[CHUNK] "本当におめでとうございます！"

> びっくりするようなこと言って
[EMOTION] triggered surprised -> hotkey 4ce62920aee34abbb361260afbdb2119

> 考え込むようなことを言って
[EMOTION] triggered thinking -> hotkey d9c712979fc846b88525a36ae83fa712

> 謝って
[WARN] emotion trigger failed: RuntimeError: VTube Studio APIError: {'errorID': 202, ...}
[CHUNK] "ごめんなさい。"  ← turn は graceful に完走
```

- qwen3.5:4b は **4 emotion 全部** を自然に出してくれた (想定以上の追従精度、 35b-a3b 切替不要)
- TTS チャンクに `<emotion>` の文字が **1 度も** 混じらなかった
- apology は hotkey 不在 → graceful WARN で turn 完走 (設計通り)

---

## 環境状態 (2026-04-29 末時点)

### ローカルサービス

```
AivisSpeech Local Engine    : http://127.0.0.1:10101  (起動中)
Ollama                       : http://127.0.0.1:11434  (起動中)
VTube Studio Plugin API      : ws://0.0.0.0:8001       (起動中)
```

### Ollama にあるモデル

```
qwen3.5:4b    3.4 GB    (default、 think:false で運用、 emotion タグ追従 OK)
```

memory `project_qwen_model_options.md` に **qwen3.6-35b-a3b** (Mac Studio に常駐済) のトレードオフを記録済。 4b で指示追従が苦しくなったら切り替えを検討。

### macOS 音声出力

```
default output: AItuber Multi  ← セッション中に soundcore Liberty 4 Pro から戻された
```

リップシンク確認は今セッションでは scope 外にしたが、 `AItuber Multi` (BlackHole 2ch + BTイヤホン) になっているので次セッションで実機リップシンク確認可能。

### VTS 設定状態 (Phase 1.5 末から変更なし)

| 項目 | 値 |
|---|---|
| Plugin API | Start API ON / port 8001 |
| Microphone | Use microphone ON / BlackHole 2ch 選択 |
| Lipsync System Type | Advanced Lipsync (uLipSync) |
| Mouth Open Input | `VoiceVolumePlusMouthOpen` (変更済み) |
| Mouth Smile Input | `VoiceFrequencyPlusMouthSmile` (変更済み) |
| Plugin 認証 | AItuber Controller を Allow 済み (token は `./data/vtube_studio_token.txt`) |
| 利用可能 hotkey (3 つ、 全て **TriggerAnimation 型**) | `a1a3a491...` (My Animation 1) / `4ce62920...` (My Animation 2) / `d9c712979...` (My Animation 3) |

**桃瀬ひより無料版モデル** (`hiyori_free_jp/runtime/hiyori_free_t08.model3.json`) は `Expressions: []` で **表情ファイル (`.exp3.json`) が一切無い**。 そのため Phase 2.1 では Animation hotkey で代用して経路バリデーション。 本物の表情切替を VTS 上で見るには表情持ちモデル (Akari / VTS 同梱モデル / nizima などの有料モデル) が必要。

### Python 環境

```
~/.venv/bin/python3 (Python 3.12.8, uv 管理)
新規依存: なし (re / time / dataclasses で完結)
```

---

## ユーザーが下した判断と理由 (Phase 2.1)

| 判断 | 選んだ選択肢 | 理由 |
|---|---|---|
| LLM タグの言語 | 英語ラベル (`happy`/`surprised`/...) | config キーと完全一致でロジックがシンプル、 qwen3.5:4b の英語タグ追従精度も高い (smoke で 4/4 正確) |
| system prompt の emotion 指示 | Phase 2.1 で組み込む | 指示が無いと LLM がタグを出さず Phase 2.1 が空回りする。 vertical を 1 本通すには必須 |
| クールダウン | Phase 2.1 に含める | turn 跨ぎでの状態保持 + 1 turn 内の連発抑止 がセットで意味がある。 セッション全体で持続させる設計 |
| qwen3.6-35b-a3b 検討 | 今回は使わない | 4b で十分 emotion タグを出してくれた。 切替判断は memory `project_qwen_model_options.md` に基準を残してあるので将来必要になったら参照 |
| Open-LLM-VTuber 参考 | reference memory に記録、 直接借用しない | スコープ違い (個人 companion vs 配信補助) だが Phase 2.2 / 2.5 / 4+ で具体的に参考にする計画 |
| smoke の表情モデル | Animation hotkey で代用 | ひより無料版に Expression 無し。 経路バリデーションは A 案 (UUID 仮割当) で 5 分で済ませた。 表情持ちモデルへの差し替えは Phase 2.1 の DoD 外 |
| CodeRabbit 指摘の対応 | 即修正 + 回帰テスト追加 | 「不完全な閉じタグでタグ漏洩」 は配信時に致命的なので fix 必須。 同セッション内で対応した方が context 失わない |

---

## 開発規律 (継続)

> 各 Phase で **新規実装したコードには必ずテストを追加**し、 `pytest -q` で **既存 + 新規すべてが pass** することを確認するまで、 次の Phase の作業に着手しない。

Phase 2.1 では unit 14 + integration 5 を追加して 52 passed まで持って行った。 Phase 2.2 でも同じ規律で進める。 `tests/integration/test_demo_emotion.py` の `_FakeOllama` + `_SpyTTSClient` + `MagicMock` パターンが TTS 系統合テストの直接参考になる。

レビューサイクル: 実装本体 (config / README は除く) が固まったタイミングで `coderabbit review --type uncommitted --plain` を回す運用を確立した。 Phase 2.2 でも同じタイミングで挟む。

---

## 次セッションでやること

### Step 1: Phase 2.2 を Plan モードで設計

**Phase 2.2 — TTS フォールバック** を Plan モードで設計する。

- 既存資産: `src/aituber/tts/factory.py` の `build_tts_client` / `TTSClient` Protocol / `TTSRequest` / 各 client (`AivisLocalClient` / `AivisCloudClient` / `VoicevoxClient` / `CoeiroinkClient` / `DummyTTSClient`) は scaffold として揃っている。 でも demo.py は `aivis_local` を直接 build しているだけで **fallback 構造が無い**
- 実装目標: 最初に primary (default `aivis_local`) → 失敗時に config の `tts.fallback_order` に従って順次試行 → 全部失敗で `DummyTTSClient` で発話だけは続行
- 必要そうな新規モジュール: `TTSRouter` (`src/aituber/tts/router.py` か `factory.py` 拡張)
- 失敗判定: `synthesize_stream` の例外 / 0 byte / タイムアウト
- chunk 内 fallback (途中で primary が落ちた時) と turn 内 fallback (1 chunk 成功 → 2 chunk 失敗) の境界を決める
- Open-LLM-VTuber の TTS adapter 多様性を参考に (memory `reference_open_llm_vtuber.md`)

### Step 2: 着手前のヘルスチェック

```bash
# 全サービス到達確認
curl -s -o /dev/null -w "AivisSpeech: %{http_code}\n" http://127.0.0.1:10101/speakers
curl -s -o /dev/null -w "Ollama: %{http_code}\n" http://127.0.0.1:11434/api/tags
lsof -nP -iTCP:8001 -sTCP:LISTEN

# pytest baseline
~/.venv/bin/python3 -m pytest -q   # → 52 passed が現在の基準

# Phase 2.1 demo 動作確認 (オプション)
~/.venv/bin/python3 -m aituber.demo --vtube
```

`<emotion>` タグの実機確認をするなら macOS 出力デバイスは `AItuber Multi` のままで OK。

### Step 3 (オプション): 表情持ちモデル導入

Phase 2.1 の経路は通っているが **本物の表情切替** を見たいなら、 Akari (VTS 同梱) や nizima などの表情ファイル付きモデルを VTS にロードする。 すると config の `emotion_hotkeys` 値を実 expression hotkey ID に置き換えるだけで配信レベルの表情切替が動く。 これは Phase 2.1 のコード変更ではなく **配信側のセットアップ** タスク (ROADMAP には載せず、 ユーザの配信準備タスクとして扱う)。

---

## 今日新たに学んだハマりポイント

### 1. `EmotionTagExtractor` の `rfind("<")` バグ (CodeRabbit 指摘)

初版は **最後の** `<` を検査していたため、 `<emotion>happy</em` の状態 (open 完了 + close 部分到着) で「最後の `<` (= `</em` の `<`) は emotion tag prefix じゃない → buf 全体を flush」 と誤判断、 タグ付きテキストが TTS に漏れる。

修正: `find("<")` (= **最初の** `<`) + 「先頭の `<` が emotion tag 関連でなければ 1 文字 flush して残りで再検査」 のループ化。

**教訓**: stream parsing で「最後 / 先頭」 の選択は意味論を慎重に詰める。 partial state を保持する buffer は **最も古い未確定箇所** を起点にすべき。

### 2. 桃瀬ひより無料版モデルは表情ファイル (.exp3.json) を持たない

`hiyori_free_jp/runtime/hiyori_free_t08.model3.json` の `FileReferences.Expressions` が `[]`。 Motions (Idle / Flick / FlickDown / Tap 等 6 種) は持っているので `TriggerAnimation` hotkey は作れるが、 `ToggleExpression` hotkey は **構造的に作成不可**。

VTS の hotkey 作成 UI で「Toggle Expression」 を選んでも選択肢に出ない (= モデル側に無いから当然)。

**教訓**: 「表情切替」 を本物のモデルで動かすには Live2D モデル側に表情ファイルが要る。 ローダブルなモデル (Akari / VTS 同梱 / nizima 配布) を smoke 用に持っておくと開発が楽。

### 3. `OllamaClient.stream_response` のシグネチャ変更でテスト stub も追従が必要

`stream_response(prompt)` → `stream_response(prompt, *, system=None)` に拡張したら、 既存の `_FakeOllama` stub (test_demo_pipeline.py) は kwarg を受け取れないので **TypeError** で全 integration テストが落ちる。

修正: stub 側も `*, system: str | None = None` に拡張。

**教訓**: API のシグネチャを backward compat に拡張する場合でも、 **test stub の docstring 通りの duck typing** に依存しているテストは追従修正が要る。 「production 側は backward compat だが test 側は壊れる」 ケースを意識する。

### 4. `coderabbit review --type uncommitted` は本実装が固まったタイミングが効率的

config / README / docs を更新する **前に** review に出した方が良い (review は本物の実装ロジックに集中できる、 出力ノイズが少ない)。 今回 Step 3 (demo 配線) 完了直後に挟んで 1 件ロジックバグを fix → その後で config / README / ROADMAP に進む流れが綺麗だった。

**教訓**: レビューは「実装本体が固まった瞬間」 「ドキュメント更新の前」 が最適タイミング。

### 5. Phase ごとの new test 数を ROADMAP に書く時、 細部の数え方に注意

「emotion_parser.py で 10 件」 と plan に書いたが、 CodeRabbit 修正で +2 して 12 件、 `_FakeOllama` stub の修正は test 増加には数えない、 等の細かい数え方の違いで「19 件? 17 件?」 が発生する。 ROADMAP 記載は **commit に含まれた最終的な新規 test ファイル合計** で揃える (今回は unit 14 + integration 5 = 19 件)。

**教訓**: Phase 完了の数値報告は実装の途中でブレないよう、 commit 直前の `pytest -q --collect-only` で確定数値を取って書く。

---

## 重要なコマンド集

### 起動

```bash
cd aituber-copilot

# Phase 1 demo (VTS / emotion 一切なし)
~/.venv/bin/python3 -m aituber.demo

# Phase 1.5 / 2.1 demo (VTS + emotion 連動)
~/.venv/bin/python3 -m aituber.demo --vtube

# token をリセットしたい時
rm -f data/vtube_studio_token.txt
```

### テスト

```bash
~/.venv/bin/python3 -m pytest -q                                    # → 52 passed
~/.venv/bin/python3 -m pytest -q tests/integration/test_demo_emotion.py   # 個別
~/.venv/bin/python3 -m pytest -q tests/unit/test_emotion_parser.py        # extractor / cooldown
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
lsof -nP -iTCP:8001 -sTCP:LISTEN

# Ollama モデル
ollama list

# Ollama load 状態
ollama ps

# macOS 出力
~/.venv/bin/python3 -c "import sounddevice as sd; print(sd.query_devices(kind='output')['name'])"

# VTS の hotkey 一覧 (demo 起動時のログから取得済、 再取得は demo 起動)
~/.venv/bin/python3 -m aituber.demo --vtube  # 起動時に出る `N hotkeys available` を見る
```

---

## 残タスク (TaskList)

```
#22 local_llm.py に system 引数追加 + unit テスト 2 件        — completed (今セッション)
#23 demo.py に emotion 配線 + integration テスト 5 件          — completed (今セッション)
#24 config + README 更新                                       — completed (今セッション)
#25 ROADMAP 更新 + commit                                      — completed (今セッション)
#26 emotion_parser.py 実装 + unit テスト 10 件                 — completed (今セッション、 CodeRabbit fix で +2 → 12 件に)
#27 手動 smoke test (回帰 / emotion / cooldown / 失敗系)       — completed (今セッション)
```

すべてクリア。 Phase 2.2 のサブタスクは次セッションで Plan モードに入った時に作成。

---

## 引き継ぎチェックリスト (次セッション開始時)

- [ ] このファイル (`docs/handoff-2026-04-29-phase2.1.md`) を読む
- [ ] 必要に応じて前 doc (`docs/handoff-2026-04-28-phase1.5.md`) も読む (Phase 1.5 起源の判断が拾える)
- [ ] memory `MEMORY.md` インデックス確認 (auto-loaded)
- [ ] `ROADMAP.md` の `## ✅ Phase 2.1` セクションと `## 🚧 Phase 2` のサブ Phase 枠を確認
- [ ] サービス起動状態確認 (上記の状態確認コマンド)
- [ ] AivisSpeech / Ollama / VTS が落ちてたら起動依頼
- [ ] **Phase 2.2 (TTS フォールバック) を Plan モードで設計開始** が推奨ルート

---

## 個人メモ (今日の特殊事情)

- ひよりモデル無料版に表情ファイルが無い問題が発覚 → Animation hotkey 仮割当で経路バリデーションし、 本物の表情切替は配信側のモデル選定 (Akari / VTS 同梱 / nizima 等) に委ねる方針で決着
- qwen3.5:4b の emotion タグ追従精度が想定以上に高かった (4/4 正確発火) → 35b-a3b 切替検討は当面後ろ倒し
- CodeRabbit が初実装の `rfind` バグを 1 発で見抜いた → レビュー入れる運用は今後も継続
- Open-LLM-VTuber の調査で「同ドメインの 7k stars OSS」 を発見 → memory に reference 化、 Phase 2.2 / 2.5 / 4+ で参考にする
- Vercel スキル提案 (ai-gateway / shadcn / vercel-storage / next-forge) が UserPromptSubmit hook で何度も自動提案されたが、 このプロジェクトはローカル Python のみで全部無視 (memory `project_aituber_overview.md` に明記済)
- セッション中の `/compact` 後の状態復元 + 「ハンドオフ doc + memory」 2 系統が今回も完璧に機能した
- commit メッセージ長を「タイトル 1 行 + 空行 + 説明」 形式で統一できている (Phase 1.5 / 2.1 とも)
