# Session Handoff — Phase 1.5 完了 → Phase 2 着手前

> 2026-04-27 のセッション末尾、 `/compact` 直前のスナップショット。
> 次セッションでこのファイルを真っ先に読めば、 直前の判断の根拠込みで状態が完全復元できる。
> **前 doc**: `docs/handoff-2026-04-28.md` (Phase 1 末) も併読すると Phase 1 起源の判断が拾える。

---

## TL;DR (3行)

1. **Phase 1.5 完全に締まった** (`--vtube` フラグ + VTS 認証 + hotkey 列挙 + graceful degradation + 33 tests passed + commit `46e8501`)
2. 実機 smoke 3 ケース全 pass (websockets 不在時の WARN 続行 / 初回 token 取得 + 永続化 / 2 回目 即 authenticate)
3. **次は Phase 2** (画面キャプチャ + vision LLM、 マイク VAD、 フィラー、 TTS フォールバック、 表情 hotkey trigger) を Plan モードで分割設計する

---

## リポジトリ状態

### Git

```
branch: main (remote 無し、 ローカルのみ — push 禁止ルール)
commits:
  46e8501 Phase 1.5: --vtube flag + VTS authenticate / hotkey enumeration  ← NEW
  42c21d0 docs: handoff snapshot before /compact
  7c6a19e Phase 1 polish: Codex review fixes + VTS docs
  5888712 Initial commit: Phase 0/0.5 scaffold + Phase 1 realtime pipeline
```

### pytest

```
33 passed (26 既存 + 3 unit + 4 integration)
コマンド: ~/.venv/bin/python3 -m pytest -q
```

### Phase 1.5 で触った/作ったファイル

| ファイル | 種別 | 内容 |
|---|---|---|
| `src/aituber/vtube/vts_client.py` | 修正 | `_send_request` の `timeout` 引数化 (default 10s 維持) + `request_token` の default 30s + `connect` の `auth_timeout_sec` 引数 — すべて backward compat |
| `src/aituber/demo.py` | 修正 | `--vtube` フラグ + `_connect_vtube_studio()` ヘルパ + finally 句で `vts.close()` |
| `pyproject.toml` | 修正 | `websockets>=12.0` を core deps へ昇格 (`live` extras から重複削除) |
| `config/settings.example.yaml` | 修正 | `vtube.auth_timeout_sec: 30` 追加 |
| `README.md` | 修正 | `## 6.6 VTube Studio 連携` セクション追加 |
| `tests/unit/test_vts_client_timeout.py` | 新規 | timeout 引数 backward compat 3 件 |
| `tests/integration/test_demo_vtube.py` | 新規 | `_connect_vtube_studio` の 4 件 (success / failure / token save log / existing token) |
| `ROADMAP.md` | 修正 | Phase 1.5 を `✅ 完了` に変更 + 達成事項を集約 |

---

## 完了した Phase 1.5 機能

`python -m aituber.demo --vtube` で:

1. VTS Plugin API (`ws://127.0.0.1:8001`) への connect
2. **初回**: token request → VTS UI で Allow → `./data/vtube_studio_token.txt` に保存 → authenticate → hotkey 列挙
3. **2 回目以降**: token から即 authenticate (UI 承認なし)、 「requesting authentication token」ログ出さず
4. **graceful degradation**: VTS 不通 / websockets 未インストール / Allow タイムアウトのいずれでも `[WARN]` で続行、 demo は落ちない
5. **WARN ログに型名表示**: `[WARN] VTube Studio connection failed: TimeoutError: ... (continuing without VTS)` のように `type(e).__name__` を含めた → タイムアウト / APIError / ModuleNotFound を WARN だけで切り分けられる
6. token request タイムアウトは config の `vtube.auth_timeout_sec` で延長可 (default 30s)

実機 smoke 結果 (M4 Max + VTS 起動状態):
- ① 初回起動で token request → Allow → token save → 3 hotkeys 列挙 ✅
- ② 2 回目起動で `requesting authentication token` 出ず即 authenticate ✅
- ③ websockets 不在状態 (=今日のセッション中に発覚した依存漏れ) でも graceful degradation ✅

---

## 環境状態 (2026-04-27 末時点)

### ローカルサービス

```
AivisSpeech Local Engine    : http://127.0.0.1:10101  (起動中)
Ollama                       : http://127.0.0.1:11434  (起動中)
VTube Studio Plugin API      : ws://0.0.0.0:8001       (起動中)
```

### Ollama にあるモデル

```
qwen3.5:4b    3.4 GB    (default、 think:false で運用)
```

### macOS 音声出力

```
default output: 外部ヘッドフォン  ← 今日途中で `AItuber Multi` から切り替わってた
```

**注意**: 次セッションでリップシンク実機確認するなら、 macOS の出力デバイスを再度 `AItuber Multi` (Multi-Output Device: BTイヤホン + BlackHole 2ch) に戻す必要がある。 `外部ヘッドフォン` だと BlackHole に音が行かないので VTS マイクが反応しない。

### VTS 設定状態 (Phase 1 末から変更なし)

| 項目 | 値 |
|---|---|
| Plugin API | Start API ON / port 8001 |
| Microphone | Use microphone ON / BlackHole 2ch 選択 |
| Lipsync System Type | Advanced Lipsync (uLipSync) |
| **Mouth Open Input** | **`VoiceVolumePlusMouthOpen`** に変更済み |
| **Mouth Smile Input** | **`VoiceFrequencyPlusMouthSmile`** に変更済み |
| Plugin 認証 | AItuber Controller を Allow 済み (token は `./data/vtube_studio_token.txt`) |

### Python 環境

```
~/.venv/bin/python3 (Python 3.12.8, uv 管理)
新規依存: websockets 16.0 (core deps へ移動済)
```

---

## ユーザーが下した判断と理由 (Phase 1.5)

| 判断 | 選んだ選択肢 | 理由 |
|---|---|---|
| websockets の置き場所 | core dependencies | VTS は MVP 機能。 `live` extras 経由を強制すると `pip install -e .` だけのユーザが `--vtube` を使えない。 `live` 側からは重複削除して 1 本化 |
| WARN ログの型名表示 | 入れる | 実機 smoke で「`connection failed:  ` (本文空)」 が出てしまい、 TimeoutError か APIError か判別不能だった。 graceful degradation の質を上げる小修正 |
| Plan に無かった pyproject 修正 | 進める前にユーザに 1 言確認してから進めた | 「Plan に漏れがあったら確認してから直す」 の知的誠実性ルール。 黙って広げない |
| auth_timeout デフォルト | 30 秒 | VTS UI で Allow を押すまでのリアルな所要時間。 ユーザが 1 回タイムアウトしたが、 30s で十分と判断 (短縮しない) |
| リップシンクのコード駆動 | しない (継続) | BlackHole 経由で VTS の Voice Input が処理する設計を Phase 1.5 でも維持。 `set_mouth_open()` / `inject_parameters()` は呼ばない |

---

## 開発規律 (継続)

> 各 Phase で **新規実装したコードには必ずテストを追加**し、 `pytest -q` で **既存 + 新規すべてが pass** することを確認するまで、 次の Phase の作業に着手しない。

Phase 1.5 では unit 3 + integration 4 を追加して 33 passed まで持って行った。 Phase 2 でも同じ規律で進める。 `tests/integration/test_demo_pipeline.py` の EventBus 待ちパターンや、 `tests/integration/test_demo_vtube.py` の `unittest.mock.patch` パターンが参考になる。

---

## 次セッションでやること

### Step 1: Phase 2 を Plan モードで分割設計

Phase 2 はスコープが大きい (5 つの独立した機能):

1. **画面キャプチャ → vision LLM** (`mss` で取得 → qwen3.5:4b multimodal prompt → 解説出力)
2. **マイク入力 + VAD** (`silero-vad` でホスト発話検出 → `player.stop_now()` で AI 即停止)
3. **フィラー実行** (`SpeechScheduler` を demo パイプラインに組み込み — LLM 待ち中に「えーと」等)
4. **TTS フォールバック** (AivisLocal 失敗時に AivisCloud → VOICEVOX → Dummy へ自動切替)
5. **表情切替 hotkey trigger** (LLM 出力の `<emotion>嬉しい</emotion>` タグ → `vts.trigger_hotkey(emotion_hotkeys[emotion])`)

**進め方の推奨** (handoff 著者の意見):

- Phase 2 を 2.1 / 2.2 / 2.3 のように細分化して 1 つずつ vertical に通す
- まず **2.1: 表情 hotkey trigger** が最小スコープ (LLM 出力 → タグパース → `vts.trigger_hotkey()`)。 これは `_connect_vtube_studio` が返した `vts` を `run_turn` に渡す配線で済む
- 次に **2.2: TTS フォールバック** (`TTSRouter` の既存 scaffold を demo に組み込む)
- 続けて **2.3: フィラー実行** (`SpeechScheduler` の組み込み)
- そして **2.4: マイク + VAD** (新規依存 `silero-vad`、 別 task として大きい)
- 最後に **2.5: 画面キャプチャ + vision** (qwen3.5:4b の vision prompt 設計が要確認)

各 Phase 2.x で「機能要件 + テスト + ROADMAP 更新 + commit」 サイクルを 1 周ずつ回す。 大きく一気に書こうとしない。

### Step 2: 着手前のヘルスチェック

```bash
# 全サービス到達確認
curl -s -o /dev/null -w "AivisSpeech: %{http_code}\n" http://127.0.0.1:10101/speakers
curl -s -o /dev/null -w "Ollama: %{http_code}\n" http://127.0.0.1:11434/api/tags
lsof -nP -iTCP:8001 -sTCP:LISTEN

# pytest baseline
~/.venv/bin/python3 -m pytest -q   # → 33 passed が現在の基準

# Phase 1.5 demo 動作確認 (オプション)
~/.venv/bin/python3 -m aituber.demo --vtube
```

リップシンク実機確認するなら、 macOS の出力デバイスを `AItuber Multi` に戻す。

---

## 今日新たに学んだハマりポイント

### 1. `websockets` パッケージが `live` extras にしかなかった

`vts_client.py` は `import websockets` を `connect()` 内で **遅延 import** してて (line 38)、 graceful degradation で受け止めてくれた → demo は落ちない。 でも本来 `--vtube` を使うなら必須なので、 core deps へ昇格させた。

**教訓**: scaffold の依存関係は機能区分で切られているので、 「機能 X を MVP に組み込む」 ときは pyproject の `[project.optional-dependencies]` も見直すこと。

### 2. `[WARN] VTube Studio connection failed:  (continuing without VTS)` のように本文が空になる

`asyncio.TimeoutError` は `str()` が空文字列。 単に `e` を `%s` で渡すと空表示になる。 改善:

```python
log.warning(
    "[WARN] VTube Studio connection failed: %s: %s (continuing without VTS)",
    type(e).__name__,
    e or "(no message)",
)
```

→ `TimeoutError: (no message)` か `RuntimeError: connection refused` のように常に型名で識別可能になる。

**教訓**: 例外を WARN ログに流すときは型名を必ず含める。 標準ライブラリの例外には message を持たないものが普通にある。

### 3. uv 管理 venv で `pip install` が動かない

`~/.venv/bin/pip` が無く、 `~/.venv/bin/python3 -m pip` も `No module named pip`。 uv は pip を venv に同梱しない設計。

```bash
# 正解
uv pip install --python ~/.venv/bin/python3 -e .
```

**教訓**: 依存追加するとき、 `~/.venv/bin/pip` ではなく `uv pip install --python ~/.venv/bin/python3` を使う。

### 4. VTS Allow ダイアログで Deny / タイムアウトすると次回 popup が出ない

VTS は plugin の Deny を覚える。 再 Allow するには:

```
VTS → Settings → Plugins (スパナアイコン) → 該当 plugin entry を削除 → demo 再起動
```

または demo 側の token を `rm` してから再試行。

**教訓**: Allow ダイアログが出ない時は、 まず VTS の Settings → Plugins で旧エントリを削除する。

### 5. 出力デバイスが切り替わっていることがある

実機 smoke 中に `output device=外部ヘッドフォン` (BlackHole 含まない) になっていた → リップシンクには `AItuber Multi` (Multi-Output Device) 必須。 demo の `[INFO] sounddevice OK (output device=...)` ログは確認すべき情報。

**教訓**: VTS リップシンク実機確認の前に「出力デバイスが BlackHole 含むか」 を確認する。

---

## 重要なコマンド集

### 起動

```bash
cd aituber-copilot

# Phase 1 demo (VTS 連携なし)
~/.venv/bin/python3 -m aituber.demo

# Phase 1.5 demo (VTS 連携あり)
~/.venv/bin/python3 -m aituber.demo --vtube

# token をリセットしたい時
rm -f data/vtube_studio_token.txt
```

### テスト

```bash
~/.venv/bin/python3 -m pytest -q          # → 33 passed
~/.venv/bin/python3 -m pytest -q tests/integration/test_demo_vtube.py  # 個別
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

# websockets バージョン
~/.venv/bin/python3 -c "import websockets; print(websockets.__version__)"
```

### 依存追加

```bash
# uv で venv に追加
uv pip install --python ~/.venv/bin/python3 -e .
# pyproject.toml の dependencies / optional-dependencies を編集してから上記
```

---

## 残タスク (TaskList)

```
#10 Codex Spark で Phase 1 をコードレビュー       — completed
#12 Phase 1.5 計画 (Plan モード)                   — completed (今セッション)
#13 demo (まお声) で Lipsync 動作確認              — completed
#14 Codex Important 3件 fix + commit               — completed
#15 vts_client.py の timeout 引数化                — completed (今セッション)
#16 config と README を更新                        — completed (今セッション)
#17 demo VTS 統合テスト追加                        — completed (今セッション)
#18 demo.py に --vtube フラグと _connect_vtube_studio 追加  — completed (今セッション)
#19 手動 smoke test (--vtube あり/なし/失敗時)     — completed (今セッション)
#20 ROADMAP 更新 + commit                          — completed (今セッション)
#21 vts_client timeout の単体テスト追加            — completed (今セッション)
```

すべてクリア。 Phase 2 のサブタスクは次セッションで Plan モードに入った時に作成。

---

## 引き継ぎチェックリスト (次セッション開始時)

- [ ] このファイル (`docs/handoff-2026-04-28-phase1.5.md`) を読む
- [ ] 必要に応じて前 doc (`docs/handoff-2026-04-28.md`) も読む (Phase 1 起源の判断が拾える)
- [ ] memory `MEMORY.md` インデックス確認 (auto-loaded)
- [ ] `ROADMAP.md` の `## 📋 Phase 2` 見出しを確認 (5 個の機能候補が載ってる)
- [ ] サービス起動状態確認 (上記の状態確認コマンド)
- [ ] AivisSpeech / Ollama / VTS が落ちてたら起動依頼
- [ ] **Phase 2 を 2.1 / 2.2 ... に細分化する戦略** をユーザに提案 → 合意取れたら Plan モードで 2.1 から設計開始

---

## 個人メモ (今日の特殊事情)

- 出力デバイス問題: 今日途中で macOS の default output が `AItuber Multi` から `外部ヘッドフォン` に切り替わってた。 リップシンク実機確認は今日はパスにした (Phase 1 末で既に確認済みなので)
- Allow ダイアログを 1 回タイムアウトさせた → WARN ログが空文字なのが UX 問題として浮上 → その場で型名出すよう修正 + テスト調整 + 33 passed 維持
- Plan に pyproject.toml の修正が漏れていた点を素直に申告してからユーザに確認 → 「進める前に 1 言確認してから直す」 の運用を確立
- Vercel スキル (ai-sdk / chat-sdk / next-cache-components / auth) が UserPromptSubmit hook で何度も自動提案されたが、 このプロジェクトはローカル Python のみで Vercel / Next.js / AI SDK 全部無関係 → すべて無視
- セッション中に `/compact` 後の状態復元が完璧に機能した (前 handoff doc + memory の組み合わせで Phase 1.5 設計に即座に入れた) → handoff doc 運用の有効性が再確認された
