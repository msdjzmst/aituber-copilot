**Language / 言語:** [日本語](README.md) | [English](README.en.md)

# AItuber Copilot MVP

配信者が操作する **AItuber副操縦士** の MVP スケルトンです。
デモでは YouTube Live コメントのポーリング、Ollama または xAI の会話、Aivis/VOICEVOX 系 TTS、sounddevice 再生、VTube Studio、Silero VAD、フィラーを動かせます。Gemini Live の本番接続はスタブです。記憶 DB と天丼のコードはありますが、デモの本線では書き込みません。

外部API接続部分はAdapterとして分離しており、会話エンジン・TTS・アバターを設定で差し替えられます。

---

## 1. 現在の到達点

**デモで利用可（実装あり）**

- 非同期 `EventBus`
- 状態機械 `StateMachine`
- 割り込み可能な音声プレイヤー `InterruptibleMemoryAudioPlayer`。デモの再生は `RealtimeSoundDevicePlayer`（sounddevice）
- 日本語ストリーミング TTS 用 `JapaneseResponseChunker`
- TTS 抽象化、ルーター、ローカル Aivis/VOICEVOX クライアント、Dummy TTS、Aivis Cloud クライアント `aivis_cloud.py`
- フィラーエンジン
  - フィラー選択 `FillerPolicy`（デモが使う）
  - フィラーライブラリ
  - フィラーと本応答の非重複再生 `SpeechScheduler`
- SQLite ベースの記憶 DB
  - イベントログ
  - 視聴者プロフィール
  - 配信出席履歴
  - メモリカード
  - 天丼候補 `running_gags`
  - comedy opportunity
- コメント選別 `CommentSelector`
- スクショ用 `ScreenRingBuffer`（クラスはある。デモの画面コメントは単発キャプチャ。§6.11）
- Comedy Engine の最小ロジック
- Ollama ローカル LLM adapter
- xAI（Grok）adapter `xai_llm.py`（`local_llm.provider: xai`。§6.4）
- YouTube Live Chat の本番ポーリング `youtube_stream.py`（`liveChatMessages.list`、`--youtube`）
- VTube Studio の認証と hotkey / パラメータ制御 `vts_client.py`（`--vtube`）
- Silero VAD `SileroVADAdapter`。import できないときは `build_vad` が Energy VAD に落ちる
- ユニット / 統合テスト

`StateMachine`、`InterruptibleMemoryAudioPlayer`、`SpeechScheduler`、`CommentSelector`、`ComedyEngine`、SQLite の repo はコードとテストがある。`python -m aituber.demo` は `RealtimeSoundDevicePlayer` と `FillerPolicy` とセッション内のコメント判定を使い、記憶 DB へは書き込まない（§6.5）。

**スタブ／未実装（コードが本番未完）**

- Gemini Live の本番接続と stream。`gemini_live.py` の `connect` は接続フラグを立てるだけで、`stream_text_response` は `NotImplementedError`
- macOS の OS レベルホットキー取得。`hotkeys.py` の `HotkeyController` はコマンド配送だけのプレースホルダ

**既知の穴・後続（実装途中／製品ギャップ）**

- Super Chat、sticker、membership は特別扱いしない。`message_type` は読むが、フィルタは種類で落とさない
- YouTube の OAuth とプライベートチャットは未対応。デモは API キーで公開ライブチャットを読むだけ
- コメント NG 語 `NG_WORDS` は空。設定から渡す経路はない
- 配信をまたぐ記憶カウンタが未完。`viewer_profiles.total_streams_seen` は初回挿入の 1 のまま。`running_gags.use_count_stream` は配信が変わっても戻さない
- xAI は従来の Chat Completions（`/v1/chat/completions`）のまま

---

## 2. 技術方針

### 2.1 役割分担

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

上の分担は目標です。今のデモの会話は Ollama または xAI です（§6.4、§6.5）。Gemini Live の本番接続はスタブです（§1）。

### 2.2 ローカルLLMの第一候補

例示設定の `local_llm.model` は `qwen3.5:4b` です（§6.5）。軽い候補として `gemma4:e4b` を挙げます。

理由。

- Google公式のGemma 4は、2026年3月31日に E2B / E4B / 26B A4B / 31B サイズでリリースされています。
- Gemma 4はテキスト・画像入力、長いコンテキスト、140以上の言語サポートをうたうオープンモデルです。
- Ollamaの `gemma4:e4b` は軽量で、Mac Studio M4 Max 128GBなら十分余裕のある候補です。
- ローカル LLM には、最高性能より低遅延、軽量、安定を優先します。Gemini Live を会話脳にするのは目標で、今は未接続です（§1）。

セットアップ例。

```bash
brew install ollama
ollama serve
ollama pull gemma4:e4b
```

必要に応じて、品質を上げるなら `gemma4:26b`、軽さをさらに重視するなら `gemma4:e2b` を試してください。

---

## 3. アーキテクチャ

### 3.1 リアルタイム会話パイプライン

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

### 3.2 フィラーによるレイテンシ隠し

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

例。

```text
AItuber: 画面見ますね。
AItuber: 右前方から来たように見えます。
```

この構成により、Gemini + 外部TTS構成でも「AIがすぐ反応した」ように見せられます。

### 3.3 記憶パイプライン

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

毎回全文ログをGeminiへ渡す設計ではありません。  
外部DBで記憶を圧縮し、必要な文脈だけを低遅延で渡します。

### 3.4 YouTubeコメント読み上げ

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

初期優先順位。

1. この配信で初めてコメントした人
2. 過去配信からの再訪・常連・久しぶり
3. 配信者への質問
4. ゲーム進行に関係するコメント
5. 複数人の同話題
6. 面白いツッコミ
7. 通常挨拶

---

## 4. ディレクトリ構成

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

## 5. セットアップ

```bash
cd aituber_copilot
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
```

macOSでAivisSpeechやVOICEVOXを使う場合は、それぞれのEngineを起動してください。

AivisSpeech Local Engine例。

```bash
# AivisSpeechアプリまたはEngineを起動して 127.0.0.1:10101 を待機させる
curl http://127.0.0.1:10101/speakers
```

VOICEVOX例。

```bash
# VOICEVOX Engineを起動して 127.0.0.1:50021 を待機させる
curl http://127.0.0.1:50021/speakers
```

DB初期化。

```bash
aituber-copilot --config config/settings.example.yaml --init-db
```

テスト。

```bash
pytest -q
```

この実行環境ではpytestプラグインの自動ロードが重かったため、ZIP作成時は以下で確認しました。

```bash
PYTHONPATH=src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
python -S -c "import sys; sys.path.append('/opt/pyvenv/lib/python3.13/site-packages'); import pytest; raise SystemExit(pytest.main(['-q','-p','pytest_asyncio.plugin','tests']))"
```

結果。

```text
16 passed
```

---

## 6. 設定

リポジトリで作業するときは、例の設定をコピーします。

```bash
cp config/settings.example.yaml config/settings.yaml
```

`config/settings.yaml` は git の対象外です。 API キーはここに書かず、環境変数を使います。

wheel だけを入れたディレクトリには `config/` がありません。 `--config` を省略すると、パッケージに入っている既定の設定を読みます。 パスを渡して、そのファイルが無いときはエラーで止まります。

設定を編集するときは、パッケージからコピーしてそのパスを渡します。

```bash
mkdir -p config
python -c 'import importlib.resources; from pathlib import Path; Path("config/settings.yaml").write_text(importlib.resources.files("aituber.resources").joinpath("settings.example.yaml").read_text(encoding="utf-8"), encoding="utf-8")'
aituber-copilot --config config/settings.yaml --init-db
```

フィラーの文面を変えない場合、JSON のコピーは不要です。 設定の `filler.library_path` が既定のままで、そのファイルが無いときは、パッケージ内の JSON を使います。

重要設定。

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

## 6.4 会話エンジンに Grok を使う (xAI API)

会話と画面コメントの担当を、ローカルの Ollama から Grok に切り替えられます。

```bash
export XAI_API_KEY=...   # https://console.x.ai で発行
```

```yaml
local_llm:
  provider: "xai"          # 会話を Grok に
vision:
  provider: "xai"          # 画面コメントも Grok に (省略時は local_llm.provider と同じ)
xai:
  model: "grok-4.20-non-reasoning"
```

- 生配信の掛け合いは最初の一言の速さが大事なので、既定は推論なしのモデルです。画像入力にも対応しているので、画面コメントも同じモデルで動きます。
- xAI の OpenAI 互換 chat completions (`/v1/chat/completions`、SSE) をそのまま叩くので、追加の依存はありません。実装は `src/aituber/brain/xai_llm.py`。
- `provider: "xai"` のときは Ollama の起動確認を飛ばします。キーが無いときは起動時に止まります。

## 6.5 デモの実行 (Phase 1 動作確認)

`python -m aituber.demo` で **stdin → Ollama → Chunker → AivisSpeech → sounddevice** の垂直スライスを起動できる。Phase 1 で本物の音が出るところまで通っている。

### 前提

1. **AivisSpeech Local Engine** を起動して `http://127.0.0.1:10101` で待ち受け状態にする
2. **Ollama** に LLM を pull する (設定の `local_llm.model` に合わせる):
   ```bash
   ollama pull qwen3.5:4b   # 既定。低レイテンシ + 指示追従が強い
   # 代替: ollama pull gemma4:e2b   (vision 対応・自己同定は安定)
   ```
3. **依存をインストール** (audio extra が sounddevice を入れる):
   ```bash
   pip install -e '.[dev,audio]'
   ```

### 起動

```bash
python -m aituber.demo
```

期待される起動ログ:

```
[INFO] Ollama OK (model=qwen3.5:4b)
[INFO] AivisSpeech OK (speakers=N)
[INFO] sounddevice OK (output device=...)
[INFO] Ollama warmup done (...ms, ... tokens discarded)
[INFO] TTS warmup done (...ms, ... chunks discarded)
[INFO] Ready. Type a message and press Enter. Ctrl+C to interrupt, Ctrl+D to quit.
>
```

### 操作

- 1 行入力 → Enter で 1 ターン実行
- 再生中に **Ctrl+C** → 200ms 以内に音停止 + プロンプト復帰
- **Ctrl+D** で終了

### パイプライン

3 段 (LLM / TTS / Player) が `asyncio.Queue` で並列に動くので、2 文目の TTS 合成が 1 文目の再生中に進む。

```
stdin → OllamaClient.stream_response (think=false で即時)
       → JapaneseResponseChunker  (句読点単位)
       → asyncio.Queue [text]
       → AivisLocalClient.synthesize_stream  (WAV stream)
       → asyncio.Queue [bytes[]]
       → RealtimeSoundDevicePlayer  (持続 OutputStream で seamless)
       → 物理スピーカー
```

### 重要な設計判断

| 項目 | 値 / 効果 |
|---|---|
| `local_llm.think: false` | gemma4 / qwen3 系の thinking mode を無効化 → first token を約 4 秒短縮 |
| 起動時の Ollama / TTS warmup | cold start (モデル GPU ロード) の遅延を本番ターン外で吸収 |
| `RealtimeSoundDevicePlayer` の persistent `OutputStream` | チャンク間の open/close gap (50–200ms) を消し、seamless 再生 |
| `tts.voice.speed_scale: 1.3` | AivisSpeech 標準より速い (等倍は冗長) |
| `tts.voice.pre_phoneme_length / post_phoneme_length: 0.0` | チャンク前後の無音を削除 |

### Ctrl+C の振る舞い

`asyncio` の `add_signal_handler` で SIGINT を捕まえて `interrupt_event.set()` を発火する。

- **ターン中**: `player.stop_now("user_interrupt")` で OutputStream を abort → ターン task を cancel → プロンプトに戻る
- **入力プロンプト中** (`> ` 表示で stdin を待っている時): `interrupt_event.set()` だけ発火するが `asyncio.to_thread(input, ...)` 自体は中断されないため、 そのまま入力待ちが続く。 入力中の即時終了は **Ctrl+D** で行う (Phase 1 のスコープでは「ターン中の Ctrl+C」 のみが要件、 Phase 2 で改善余地あり)

### 既知の制限事項

Phase 1 当時のスコープ外です。配線済みの項目は、各バレットが指す節を見てください。

- **画像認識**: `qwen3.5:4b` の vision capability を Phase 2.5 で配線済 (画面キャプチャ → vision LLM → コメント発話)。 詳細は 6.11 参照
- **マイク入力 / VAD / ホスト発話の割り込み**: Phase 2.4 で配線済 (silero-vad + barge-in + idle filler)。 詳細は 6.10 参照
- **VTube Studio 連携**: BlackHole 経由のリップシンク + plugin API は Phase 1.5
- **記憶 DB**: スキーマは存在するが demo フローでは書き込まない (Phase 3)
- **フィラー**: `SpeechScheduler` は demo から呼ばない。再生は `FillerPolicy` と事前合成した bytes（§6.9）
- **Qwen3.5:4b の自己同定**: ハルシネーション気味で「自己紹介して」だと Gemma を自称することがある。配信ではキャラ設定の system prompt で上書きする前提
- **初回 Ollama warmup**: モデルの cold load 時に 3–15 秒かかる (2 回目以降は < 1 秒)。配信開始前のセットアップで吸収する想定

---

## 6.6 VTube Studio 連携 (Phase 1.5)

`--vtube` フラグで VTube Studio Plugin API に接続して、plugin として認証 + hotkey 一覧を取得する。リップシンクは **BlackHole 2ch 経由で VTS が処理する**ため、コードからは口を駆動しない (`set_mouth_open()` / `inject_parameters()` は呼ばない方針)。

### 前提

- BlackHole 2ch インストール + Multi-Output Device 設定 (詳細手順は `docs/vtube-studio-setup.md`)
- VTS で **Allow Plugin API access** を ON、デフォルトポート 8001 で listen
- 使用するモデル (例: 桃瀬ひより) で AUTO SETUP 実行済み、かつ **`Mouth Open` Input を `VoiceVolumePlusMouthOpen` に変更済み** (これが最大のハマりどころ)

### 起動

```bash
~/.venv/bin/python3 -m aituber.demo --vtube
```

`--vtube` 無しで起動した場合は Phase 1 と同じ動作 (VTS 接続スキップ)。`vtube.enabled: true` を config に書いておけばフラグ無しでも有効 (CLI フラグは config 値と OR 結合)。

### 初回起動の流れ

```
[INFO] VTube Studio connecting to ws://127.0.0.1:8001 ...
[INFO] VTube Studio: requesting authentication token (approve in VTS UI within 30s)
```

→ VTS の画面に **Allow Plugin** ダイアログが出るので 30 秒以内に承認する。

```
[INFO] VTube Studio: token saved to ./data/vtube_studio_token.txt
[INFO] VTube Studio: authenticated as plugin "AItuber Controller"
[INFO] VTube Studio: 4 hotkeys available
        - hk_smile (ToggleExpression: smile.exp3.json)
        - ...
```

### 2 回目以降

`data/vtube_studio_token.txt` に保存された token を使って即時認証。`requesting authentication token` のログは出ない。

### token をリセットしたいとき

```bash
rm data/vtube_studio_token.txt
```

VTS 側でも `Settings → API Settings → Plugins` から該当 plugin の認証を解除しておくと安全。

### graceful degradation

VTS が起動していない / Plugin API が OFF / 承認タイムアウトのいずれでも、demo は **落ちずに続行**する:

```
[WARN] VTube Studio connection failed: ... (continuing without VTS)
```

`--vtube` を指定したのに接続できなかっただけで、stdin → Ollama → AivisSpeech → 音声出力のメインフローは動き続ける (BlackHole 経由で音は鳴り続ける)。

### 既知の制限

- **リップシンクは BlackHole 経由のみ** — VTS の Live2D Parameter で `Mouth Open` Input が `VoiceVolumePlusMouthOpen` に変更されてないと口は動かない (`docs/vtube-studio-setup.md` の「最大のハマりどころ」セクション参照)
- **token request タイムアウトは 30 秒** — config の `vtube.auth_timeout_sec` で延長可

---

## 6.7 表情切替 (Phase 2.1)

`--vtube` で VTS に接続している状態のとき、LLM 出力に `<emotion>happy</emotion>` のようなタグを含めると、 抽出した emotion を hotkey ID にマッピングして VTS の hotkey を trigger する。 タグは TTS には流れないので読み上げには含まれない。

### 仕組み

1. demo は起動時に `vtube.emotion_hotkeys` のキー集合 (デフォルト: `happy / surprised / thinking / apology`) を system prompt に埋め込み、 LLM にタグの使い方を指示する
2. LLM の stream を delta 単位で `EmotionTagExtractor` が監視し、 `<emotion>label</emotion>` を抜き取る (token 越境のケースもバッファして処理)
3. label が `emotion_hotkeys` に存在すれば `vts.set_expression_by_emotion(label, mapping=emotion_hotkeys)` を呼ぶ
4. タグを除いた本文だけが `JapaneseResponseChunker → TTS → 音声出力` に流れる

### 設定

```yaml
vtube:
  emotion_hotkeys:        # キーは LLM が出すラベル、値は VTS の hotkey ID
    happy: "happy"
    surprised: "surprised"
    thinking: "thinking"
    apology: "apology"
  emotion_cooldown_sec: 3 # 同じ emotion を連発した時のクールダウン (秒)
```

**`emotion_hotkeys` の値の合わせ方**: `python -m aituber.demo --vtube` を起動した時のログに `4 hotkeys available` と一覧が出るので、 そこに表示される `hotkeyID` を config の値に貼る。 ID が一致していないと `[WARN] emotion trigger failed: APIError ...` が出るだけで切替は動かない (turn は graceful に続行)。

### ログ例

```
[INFO] system prompt: 152 chars (emotions=['happy', 'surprised', 'thinking', 'apology'])
...
[EMOTION] triggered happy -> hotkey hk_smile
[EMOTION] happy skipped (cooldown)        # 連発を 3 秒以内に出した時
[EMOTION] angry ignored (not in emotion_hotkeys)  # config に無いラベルを LLM が出した時
```

### graceful degradation

- `--vtube` 無し / VTS 未接続: `<emotion>` タグが LLM 出力に含まれていても無視 (TTS にも流れない)
- hotkey ID が VTS 側に存在しない: WARN ログだけで turn は続行
- LLM がタグを 1 度も出さない turn: 通常の発話パイプラインだけ動く (qwen3.5:4b は出してくれる傾向にあるが保証なし)

### 既知の制限

- 1 turn で **同じラベルを連発** すると 1 回目だけ trigger する (`emotion_cooldown_sec` で間隔を制御)
- `<pace>` など他種のタグは現状非対応 (Phase 2 内の別タスクで検討)
- LLM の挙動はモデル依存。 タグが安定して出ないようなら `local_llm.model` をより指示追従の強いモデルに切り替えると改善する

---

## 6.8 TTS フォールバック (Phase 2.2)

`tts.primary` で指定した engine (デフォルト `aivis_local`) が落ちている / 例外を返した時に、 `tts.fallback_order` に従って次の engine を順次試す。 配信中に AivisSpeech が突然止まっても発話プロセスが死なないことを保証する。

### 動作

1. primary の `synthesize_stream` を呼ぶ
2. 例外 / 0 byte 応答で失敗判定
3. 次の fallback を試す (`tts.fallback_order` の順)
4. 全部失敗で `RuntimeError`
5. `fallback_order` の最後に `dummy` を入れておけば発話プロセスは絶対に止まらない (無音 bytes だが turn は完走する)

### 設定

```yaml
tts:
  primary: "aivis_local"
  fallback_order:
    - "voicevox"
    - "coeiroink"
    - "dummy"
```

### ログ例

```
[INFO] TTS router: primary=aivis_local, fallbacks=[voicevox, coeiroink, dummy]
[INFO] TTS router warmup OK: clients=['aivis_local', 'dummy']
[INFO] TTS warmup done (180ms, 12 chunks discarded, used=aivis_local)
...
[WARN] TTS aivis_local failed: Cannot connect to host 127.0.0.1:10101, falling back to voicevox
[TTS] voicevox synth 320ms, 48KB
```

### 設計上のトレードオフ

- router は **1 文単位で全 chunk を集めてから yield** する atomic synth 方式。 これにより「primary が途中で落ちて fallback に切り替わる時に同じ文が 2 回再生される」 問題を構造的に排除する
- AivisCloud の HTTP byte streaming (最初の数十 ms で初音を出す機構) のメリットは犠牲になる。 ただし demo は元々 `tts_worker` で 1 文の bytes を全部集めてから player に渡しているので **再生開始 latency への影響はゼロ**
- 1 文 50-200 KB 程度のメモリを使うが現実的に問題なし
- `CancelledError` (ユーザ Ctrl+C 等) は fallback せずに即伝播する (中断は中断のまま)

### 起動時の health check

`router.warmup()` は **全 client を順番に試行** する。 1 つでも生きていれば起動継続。 全部失敗時のみ `[ERROR] TTS router health check failed` で exit code 2 で落ちる。 dummy が `fallback_order` にあれば事実上落ちない設計。

---

## 6.9 フィラー (Phase 2.3)

LLM first token が `filler.min_expected_latency_ms` (デフォルト 700ms) 来なければ、 起動時に pre-render したフィラー音声 (例: 「えーっと…」 「画面見ますね」) を流して「死んだ間」 を消す。

### 仕組み

1. demo 起動時に `assets/fillers/fillers.example.json` から FillerClip 群をロード
2. 各 clip の `text` を TTS router で合成 → bytes をメモリに常駐 (~200 KB)
3. turn 開始: LLM stream を呼び first delta を 700ms 待つ (`drain_task` で背景受信)
4. 700ms 経過しても来なければ FillerPolicy.decide() で再生可否を判定 (cooldown / state チェック)
5. 再生可なら pre-render bytes を player に流す + 同時に LLM の続きは drain_task が queue に貯める
6. play_worker は filler の完了を 1 度だけ待ってから本応答 chunk を再生 (= filler と answer がきれいに直列化)

### 設定

```yaml
filler:
  enabled: true                       # false で完全 OFF (Phase 2.2 互換)
  library_path: "assets/fillers/fillers.example.json"
  min_expected_latency_ms: 700        # この時間 first token が来なければ filler 発火
  global_cooldown_sec: 20             # 全フィラー共通のクールダウン
```

### ログ例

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

### 設計上のトレードオフ

- フィラー音声は **起動時に TTS で動的生成** (元設計の wav 再生方式から変更)。 wav 運用負荷ゼロ + 配信中の filler latency ゼロ
- 起動時の pre-render に N 秒かかる (clip 数 × TTS 合成時間。 5 clip で 1-2 秒程度)
- TTS 全死亡時は WARN ログだけで filler は静かに無効化、 demo 本体は起動継続
- フィラー再生中も **LLM stream は背景で受信し続ける** (drain_task) ので filler 完了直後に本応答 first chunk が出せる
- フィラー音声は本応答と同じ TTS / voice。 differentiation したいなら Phase 4+ で別 voice 経路追加
- 沈黙時の idle filler（配信者が黙ったら AI が話す）は Phase 2.4 で同じ `FillerPolicy` を使って実装済み（§6.10）

### graceful degradation

- `filler.enabled: false` → 機構ごと OFF、 Phase 2.2 と完全互換
- pre-render が全 clip 失敗 → WARN ログ + filler 機能は無効化、 demo 本体は起動継続
- pre-render 中に Ctrl+C → CancelledError 即伝播 (起動中断)
- 配信中に filler 再生が失敗 → WARN ログ + answer は通常通り再生

---

## 6.10 マイク入力 + VAD (Phase 2.4)

ホストのマイクから音声を取り、 Silero VAD でホストが喋り始めたら AI を即中断、 沈黙が続いたら AI が自発的にフィラーを挟む。 `audio.vad.*` config と `filler.idle_silence_sec` で制御。

### 仕組み

1. demo 起動時に `sounddevice.InputStream` (16 kHz / mono / float32 / 512 sample blocksize) を開き、 PortAudio realtime callback から `loop.call_soon_threadsafe` で `asyncio.Queue` に float32 frame を投入
2. 32 ms ごと (= 1 frame) に `vad.is_speech(frame, chunk_ms=32)` で発話判定。 silero=確率 0.55 閾値、 energy=RMS 0.018 閾値
3. `vad_worker` は EventBus の `PLAYBACK_START / END / STOP` を subscribe して **AI 発話状態** を track。 これは **`silence_ms` を累積しない** ためだけに使う (= AI が長く話した直後に idle filler が鳴る副作用を防ぐ)。 PLAYBACK_END から 200 ms (`interrupt_hangover_ms`) は AI 発話扱い
4. **発話 180 ms 連続** → AI が発話中でも有効に `interrupt_event.set()` 経路に乗せて 200 ms 以内に `player.stop_now` + `turn_task.cancel` (= barge-in)。 同時に `policy.note_interrupt()` で `global_cooldown_sec` (20 秒) 分 idle filler を抑止
5. **沈黙 8 秒** (`filler.idle_silence_sec`) + turn idle → Phase 2.3 の pre-render bytes をそのまま再生 (`idle_filler:<clip_id>` ラベル)

### 設定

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

### self-feedback ガード (重要)

barge-in (= ホストが「ストップ」 と言って AI を止める) を成立させるには、 VAD interrupt を AI 発話中も active にしておく必要がある。 そのため Phase 2.4 では **VAD は常に active**、 self-feedback は **物理層で防ぐ** 方針:

- **β. マイクは BlackHole 以外の物理デバイスを使う** (必須): Multi-Output Device は出力専用、 マイク入力は内蔵 / 外部マイクから。 `audio.host_mic_device` で起動時のログから device 番号を確認して設定する
- **物理スピーカー直近にマイクを置かない**: ヘッドホン / イヤホン使用が無難
- AI 発話中の VAD は **silence_ms を累積しない** (= AI が長く話した直後に idle filler が鳴る副作用は防ぐ)。 ただし interrupt 自体は active

万一 self-interrupt が頻発する場合の選択肢:
- `audio.vad.threshold` を上げる (silero=0.55 → 0.7〜0.85)
- `audio.vad.interrupt_min_speech_ms` を伸ばす (180 → 240)
- 真の echo cancel を Phase 2.4.1 で別 commit 検討

### ログ例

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

### graceful degradation

- `audio.vad.enabled: false` → 機構ごと OFF、 Phase 2.3 と完全互換
- silero-vad / torch が未インストール → WARN ログ + Energy VAD に自動 fallback
- マイク open 失敗 (デバイス未検出 / 権限なし) → WARN ログ + キーボード REPL のみで動作継続
- vad_worker 内部例外 → WARN ログ、 demo 本体は起動継続

### 既知の制限

- silero-vad は torch (~500 MB) を引きずるので vad extras インストールに時間がかかる
- 16 kHz 固定で sounddevice / PortAudio に SRC を任せる方針。 一部 USB I/F が 16 kHz 非対応なら Phase 2.4.1 で 48 kHz native + decimation を検討
- マイク音声は **VAD 用にのみ使い、 LLM / Gemini / TTS には流さない** (Phase 4+ Gemini Live で別経路で扱う予定)
- 中断後の AI 発話は **完全停止** (= 途中再開しない)。 再開の必要があれば Phase 4+ で扱う

---

## 6.11 画面キャプチャ + vision LLM (Phase 2.5)

ホスト PC の画面を mss + Pillow でキャプチャして Ollama vision LLM に流し、 「画面に映っているもの」 のコメントを生成して TTS で発話する。 沈黙が長く続いた時に AI が自発的に画面の話題を振る、 または開発時に `:vision` REPL コマンドで即発火できる。

### 仕組み

1. demo 起動時に `mss + Pillow` を import (失敗で graceful disable + WARN)、 `vision_llm = OllamaClient(model=qwen3.5:4b, think=False, timeout=30)` を text 用とは別 instance で build
2. **手動コマンド**: REPL に `:vision` (or `/vision`) → 通常 turn が live なら cancel + `player.stop_now` + `player.reset` → `_fire_vision_comment` を `asyncio.create_task` で発火
3. **idle 沈黙トリガー**: `vad_worker` が `vision_silence_ms` (silence_ms とは独立カウンタ、 host/AI 発話のみで reset) を累積、 16 秒 + 60 秒 cooldown 通過 + turn idle で `_fire_vision_comment` を発火
4. `_fire_vision_comment`: `screen.capture_jpeg_async()` (mss + Pillow JPEG encode を `asyncio.to_thread` で off-load) → `jpeg_to_base64` → `run_turn(prompt=vision_prompt, images=[b64], filler_policy=None, vts=None, ...)` で既存パイプ (chunker → TTS → player) に流す
5. **排他制御**: vision 中に通常 turn が来たら vision を cancel + `player.stop_now("user_turn_starts")` + `player.reset` (Phase 2.4 turn_holder と対称)、 vision 中に `:vision` 連打は skip + `[VISION] already in flight` ログ

### 前提

- **vision capability 対応モデル**: `ollama show <model>` の Capabilities に `vision` が含まれること。 既存 `qwen3.5:4b` は対応済 (確認済 2026-04-29)
- **mss + Pillow**: core deps に既存、 vision extras 不要
- **macOS Screen Recording permission**: 初回 grab 時に OS が permission popup を出す。 reject すると黒画面 JPEG が返るので必ず Allow

### 起動

```bash
# CLI フラグで起動時 ON (config の vision.enabled: false を上書き)
~/.venv/bin/python3 -m aituber.demo --vision

# または config を vision.enabled: true にして起動
~/.venv/bin/python3 -m aituber.demo
```

### 設定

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

### トリガーの 2 系統

| トリガー | 条件 | 用途 |
|---|---|---|
| `:vision` REPL コマンド | 入力に `:vision` (or `/vision`) を 1 行打つ | 開発 / smoke / 配信中の手動発火 |
| ホスト沈黙 | `vision.silence_sec` (16 s) 連続沈黙 + `vision.cooldown_sec` (60 s) 経過 | 配信中の自発発話 |

idle filler (8 s 沈黙で「えーっと…」) と vision (16 s で画面コメント) は **別カウンタで独立**。 8 s で filler が鳴っても vision_silence_ms は accumulate を続け、 16 s で vision が発火する。 host/AI 発話のみで両カウンタ reset。

### モニタ index の確認

起動時に `[INFO] mss monitors: ...` を出すので、 そこで実際の index を確認できる:

```
[INFO] mss monitors: [
  {'left': 0, 'top': 0, 'width': 5760, 'height': 1800},  # [0] 全合成
  {'left': 0, 'top': 0, 'width': 2880, 'height': 1800},  # [1] primary (Retina 論理解像度)
  {'left': 2880, 'top': 0, 'width': 2880, 'height': 1800}  # [2] secondary
]
```

デュアルモニタで OBS / VTS / ゲームが secondary 表示なら `monitor_index: 2` に変更。 USB / HDMI 抜き差しで index が動くので、 起動ログの確認は毎回必要。

### ログ例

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

### graceful degradation

- `vision.enabled: false` (default) → 機構ごと OFF、 Phase 2.4 と完全互換
- mss / Pillow が未インストール → WARN ログ + vision disabled、 keyboard REPL は継続
- Ollama vision health check 失敗 → WARN ログ + vision disabled
- `:vision` 入力時 vision 経路が未配線 → WARN ログ + 入力読み捨て、 次の通常入力は動く
- `_fire_vision_comment` 内で例外 → WARN ログで swallow、 demo 本体は起動継続 (個別 turn skip、 次トリガーで再試行)

### 既知の制限

- vision 推論は text の 4-5 倍時間がかかる (qwen3.5:4b で 3-5 秒、 first token も text の 174ms に対して 1-2 秒)。 vision 発話中は 3-5 秒の無音区間が発生
- 1 ショット capture のみ。 連続フレームの差分検出 / シーン認識は Phase 2.5.1+
- vision コメント中は emotion タグを処理しない (filler_policy=None / vts=None で run_turn を呼ぶ、 Phase 2.5.1 候補)
- ローカル LLM の日本語観察精度は環境依存。 期待する語彙・口調にならない時は `vision.prompt` を tuning
- macOS の Screen Recording permission を一度 reject すると System Settings から手動再付与が必要

---

## 6.12 YouTube Live Chat 連携 (Phase 3.1)

配信中に YouTube ライブチャットからコメントを取得して、 視聴者にカジュアルに応答する経路。 ホスト発話 + 通常 turn + vision コメ + idle filler と並列で動作し、 「現 turn 完走後にコメ pop」 「ホスト声で comment reply 中断」 など 3 系統の優先度関係を持つ。

### 前提

1. **YouTube Data API v3 キー** を取得 (https://console.cloud.google.com/apis/library/youtube.googleapis.com)。 Public Live Chat の read-only なので OAuth は不要、 API key だけで OK。
2. **video_id**: 配信動画の URL `https://www.youtube.com/watch?v=XXXXX` の `XXXXX` 部分。 起動時に `videos.list` で `liveStreamingDetails.activeLiveChatId` を resolve する (= 30s × 10 回リトライ、 配信開始 5 分前から起動可能)。
3. 配信を OFF にしないと `activeLiveChatId` が取れない。 配信前起動 → "live_chat_id not yet active" のリトライログが出続け、 配信開始ボタン押した瞬間に解決して comment_worker が起動する。

### 起動

```bash
~/.venv/bin/python3 -m aituber.demo --youtube
# config.youtube.enabled: true でも同じ
```

### Quota 表 (= 配信時間別の安全な poll 間隔)

YouTube Data API v3 の daily quota は default 10,000 units。 `liveChatMessages.list` = 5 units/req。 8 時間配信は標準 quota では収まらないので、 poll 間隔を伸ばすか quota 増額申請が要る:

| 配信時間 | 推奨 `poll_interval_min_sec` | 1 日あたりの quota 消費 |
|---|---|---|
| 〜1h | 3.0 | 6,000 / 10,000 |
| 〜2h | 5.0 | 7,200 / 10,000 |
| 〜4h | 10.0 | 7,200 / 10,000 |
| 8h+ | quota 増額申請が必要 | 10,000+ |

API レスポンスの `pollingIntervalMillis` (= 通常 5,000-7,000ms、 混雑時に長くなる) を **必ず尊重** する設計。 実際の poll 間隔は `max(api_pollingIntervalMillis / 1000, config_min)`。

### トリガー (3 系統)

- **自動**: comment_dispatcher が 100ms tick で turn_idle + 沈黙 (`comment_silence_sec`、 default 0.5s) + cooldown (`comment_cooldown_sec`、 default 5s) をチェック。 全部通過したら queue 先頭を pop して reply 発火。
- **`:reply` 手動コマンド**: REPL に `:reply` で queue 先頭を即発火 (smoke 用)。 queue 空なら WARN。
- **`:queue` debug コマンド**: 現 queue 内容を一覧表示。 状態は破壊しない。

### 初回コメ「〇〇さん」 + 以降は本文のみ

session-local の `seen_users: set[str]` で初回判定。 初回コメは `comment_prompt_first_seen` template で発火 (= 名前を呼ぶ)、 同 channel の 2 回目以降は `comment_prompt_returning` で本文のみ応答。 永続化は Phase 3.2 で `viewer_profiles` 連携。

### フィルタ仕様 (Phase 3.1 minimum)

`comments/filter.py` の `CommentFilter` で:
- `excluded_channel_ids` にマッチ → reject (= 自分とホストの channel ID をここに入れる)
- 空文字 / 全角空白のみ → reject
- `max_chars` 超え → reject (default 200 字)
- `is_safe_display_name` (= 40 字 + URL なし)
- `is_safe_comment_text` (= 500 字 + NG 語)

priority logic / running_gags cooldown は Phase 3.3 で拡張。

### 設定 (`config/settings.example.yaml` の `youtube.*`)

API キーと live chat id は環境変数が YAML より優先されます。 `YOUTUBE_API_KEY` と `YOUTUBE_LIVE_CHAT_ID` を export し、鍵は `config/settings.yaml` に書かないでください。 そのファイルは git の対象外です。

```yaml
youtube:
  enabled: false
  api_key: ""                      # 空のまま。 YOUTUBE_API_KEY を使う
  video_id: ""                     # URL の ?v=XXX 部分
  live_chat_id: ""                 # 通常空 (video_id から自動 resolve。 手動時は YOUTUBE_LIVE_CHAT_ID)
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

### ログ例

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

### graceful degradation (4 段)

- `--youtube` ON + api_key 未設定 → ERROR + youtube 経路 disable、 demo 起動継続
- `video_id` 不正 / 配信前 → 30s × 10 回 (5 分間) リトライ、 全失敗で WARN + youtube 経路 disable
- 配信終了 (410 Gone or `offlineAt` 受信) → INFO + comment_worker exit、 demo 継続
- API quota 枯渇 (403 reason=`quotaExceeded`) → ERROR + comment_worker exit + 再試行しない

### 既知の限界

- poll は incremental だが realtime には ~5s の遅延がある (= polling interval 由来、 streaming 機能ではない)
- Super Chat、sticker、membership は種類では落とさない。`message_type` を読むだけで、フィルタは本文と名前だけを見る
- OAuth が必要なシナリオ (private chat / moderate 権限) は未対応 (Phase 3.4+)
- `pageToken` は起動毎リセット。 再起動すると過去コメは取得しない (= 通常運用では問題なし)
- `excluded_channel_ids` を入れ忘れると、 自分のテストコメに AI が応答してしまう (= 配信開始前に必ず設定)

---

## 7. フェーズ別の次タスク

### Phase 0 完了扱い

- EventBus
- StateMachine
- Interruptible player
- Chunker
- TTS queue cancel
- DB schema

### Phase 0.5 完了扱い

- viewer_profiles
- viewer_stream_attendance
- memory_cards
- running_gags
- retriever

### Phase 1 完了扱い

デモは `python -m aituber.demo` で AivisSpeech ローカル TTS と `RealtimeSoundDevicePlayer` まで通る（§6.5）。OBS と VTube Studio への音声は BlackHole（§6.6）。

### Phase 2 未完

1. Gemini Liveの `google-genai` 本番Adapterを実装
2. `direct_text` と `output_audio_transcription` をprobe
3. 取れたテキストを `JapaneseResponseChunker` へ渡す
4. Gemini応答中断イベントで `SpeechScheduler.interrupt()` を呼ぶ

### Phase 3

ポーリングは完了扱い。`python -m aituber.demo --youtube` が `liveChatMessages.list` を回す（§6.12）。`streamList` のストリーミング接続はない。

未接続。

1. `authorDetails.channelId` を viewer_id として保存する（`ViewersRepo` はある。デモはセッション内の `seen_users` だけ）
2. 初回、再訪、常連、お久しぶりの判定をデモに接続する
3. `active_comment` をキーB会話へ接続する

### Phase 4

単発キャプチャと vision コメントは `python -m aituber.demo --vision`（§6.11）。以下は未接続。

1. `ScreenCapturer` を定期実行する
2. `ScreenRingBuffer` に 3 秒ごと 5 枚保存する
3. キーAの短押しで 1 枚、長押しで 5 枚を Gemini へ送る

### Phase 5

認証と emotion から hotkey への対応は完了扱い。`python -m aituber.demo --vtube`（§6.6、§6.7）。

未接続。

1. `playback_start` で表情を変える
2. `playback_stop` で neutral に戻す

---

## 8. Codexへの次プロンプト例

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

---

## 9. 運用上の重要ルール

### AItuber音声をGemini入力に戻さない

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

OBSミックス音をGeminiに渡すと、AItuberが自分の声に反応するループが起きます。

### 天丼は短く、少なく、配信者主導

```text
- 配信者が拾ったネタだけ保存
- 10分以内に同じネタを再利用しない
- 1配信最大3回
- 視聴者をいじらない
- 荒らし由来の言葉は保存しない
```

### フィラーは毎回出さない

```text
- 予測レイテンシ700ms以上のみ
- 本応答が先に来たら出さない
- 同じフィラーは60秒以上空ける
- フィラー全体も20秒以上空ける
```

---

## 10. 参考リンク

- Gemini 3.1 Flash Live Preview model page: https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-live-preview
- Gemini Live API: https://ai.google.dev/gemini-api/docs/live-api
- Gemma 4 releases: https://ai.google.dev/gemma/docs/releases
- Gemma 4 model card: https://ai.google.dev/gemma/docs/core/model_card_4
- Ollama Gemma 4 E4B: https://ollama.com/library/gemma4:e4b
- AivisSpeech Engine API: https://aivis-project.github.io/AivisSpeech-Engine/api/
- YouTube Live Chat streamList: https://developers.google.com/youtube/v3/live/docs/liveChatMessages/streamList
- VTube Studio API: https://github.com/DenchiSoft/VTubeStudio

---

## 11. ライセンス

MIT License（[LICENSE](LICENSE)）。Live2D のサンプルモデル（`hiyori_free_jp/`）は同梱していません。Live2D 社の配布元から規約に同意のうえ入手してください。  
ただし、TTS音声モデル、Live2Dモデル、YouTube API、Gemini API、Aivis Cloud API、VOICEVOX/AivisSpeechの利用条件は各サービス・各音声モデル・各素材の規約に従ってください。

---

## 16. 無料・低コストで始める推奨スタック

### 16.1 結論

最初は以下の構成を推奨します。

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

AivisSpeechローカルは、無料開始・Mac対応・VOICEVOX互換API・モデル追加がしやすいので、最初の本命です。VOICEVOXとCOEIROINKは無料系の予備として同じTTSRouterに入れています。Aivis Cloud APIは、低遅延を詰める段階でprimaryに切り替えます。

### 16.2 TTS API 実装済みアダプター

この更新版では、以下の公式/準公式API形状をコードに組み込んでいます。

| Provider | 実装ファイル | 既定URL | 主なAPI |
|---|---|---|---|
| AivisSpeech Local | `src/aituber/tts/aivis_local.py` | `http://127.0.0.1:10101` | `GET /speakers`, `POST /audio_query`, `POST /synthesis` |
| VOICEVOX | `src/aituber/tts/voicevox.py` | `http://127.0.0.1:50021` | `GET /speakers`, `POST /audio_query`, `POST /synthesis` |
| COEIROINK | `src/aituber/tts/coeiroink.py` | `http://127.0.0.1:50032` | `POST /v1/synthesis`, optional `GET /v1/speakers` |
| Aivis Cloud API | `src/aituber/tts/aivis_cloud.py` | `https://api.aivis-project.com/v1` | `POST /v1/tts/synthesize` |

AivisSpeech Local と VOICEVOX は `/audio_query` でクエリを作り、`/synthesis` で音声生成します。COEIROINKは `/v1/synthesis` に `speakerUuid`, `styleId`, `text` などを含むJSONを送る形です。Aivis Cloud APIは `model_uuid` と `text` を最小ペイロードにし、Bearer認証で呼び出します。

### 16.3 APIキー・モデル設定

Aivis Cloud APIを使う場合は、環境変数を設定します。

```bash
export AIVIS_CLOUD_API_KEY="your_api_key"
export AIVIS_MODEL_UUID="your_model_uuid"
```

ローカルAivisSpeechの場合は、AivisSpeechアプリまたはEngineを起動してから確認します。

```bash
curl http://127.0.0.1:10101/speakers
```

VOICEVOXの場合。

```bash
curl http://127.0.0.1:50021/speakers
```

COEIROINKの場合。

```bash
curl http://127.0.0.1:50032/v1/speakers
```

### 16.4 TTS動作確認スクリプト

TTS APIを直接叩いて音声ファイルを保存できます。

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

### 16.5 クレジット・利用規約の実務メモ

- AivisSpeech本体は商用・非商用利用可能ですが、音声モデルごとのライセンス確認が必要です。ACML 1.0 / CC0モデルを優先します。
- VOICEVOXはクレジット表記が必要です。例: `VOICEVOX:ずんだもん`。各キャラクター規約も確認します。
- COEIROINKもクレジット表記が必要です。例: `COEIROINK:つくよみちゃん`。各キャラクター/MYCOEIROINKの規約も確認します。
- 汎用Live2Dモデルは、通常のVTuber活動・収益化可でも「AI利用」「AIキャラ利用」を禁止している場合があります。必ずモデルごとの規約を確認してください。

---

## 17. VTube Studio公式API統合

`src/aituber/vtube/vts_client.py` は以下を実装しています。

```text
- AuthenticationTokenRequest
- AuthenticationRequest
- HotkeysInCurrentModelRequest
- HotkeyTriggerRequest
- InjectParameterDataRequest
```

VTube Studio側で「プラグインAPIアクセスを許可」を有効にし、モデルを読み込んでから使います。初回接続時にVTube Studio側の許可ポップアップが出ます。許可後のtokenは `./data/vtube_studio_token.txt` に保存します。

動作確認例。

```bash
# ホットキー一覧
PYTHONPATH=src python scripts/vts_probe.py --list-hotkeys

# hotkeyIDまたは名前で実行
PYTHONPATH=src python scripts/vts_probe.py --trigger-hotkey happy

# 口開きパラメータを注入。モデル側のパラメータ名に合わせて調整が必要です。
PYTHONPATH=src python scripts/vts_probe.py --mouth 0.8
```

口パクは最初はVTube Studioの音声入力リップシンクに任せ、必要に応じて `InjectParameterDataRequest` で `ParamMouthOpenY` を制御します。

---

## 18. 今回追加したファイル

```text
src/aituber/tts/coeiroink.py
scripts/tts_probe.py
scripts/vts_probe.py
tests/unit/test_tts_provider_payloads.py
tests/unit/test_vts_client_payloads.py
```

既存ファイルのうち、以下を公式API寄りに更新しました。

```text
src/aituber/tts/base.py
src/aituber/tts/aivis_local.py
src/aituber/tts/aivis_cloud.py
src/aituber/tts/voicevox.py
src/aituber/tts/__init__.py
src/aituber/vtube/vts_client.py
config/settings.example.yaml
```
