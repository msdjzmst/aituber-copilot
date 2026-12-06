# Phase 2.5 — 運用後チェックリスト

> Phase 2.5 (画面キャプチャ + vision LLM) を実装後、 **実際の配信** を回しながら検証すべき項目を網羅する。 unit / integration テストでは捕まえられない、 環境依存・体感ベースの問題を拾うための doc。

最終更新: 2026-04-29 (Phase 2.5 完了直後)

---

## 1. 配信開始前のセルフチェック (毎回)

| # | 項目 | 期待 | NG 時の対処 |
|---|---|---|---|
| 1.1 | 起動時 ollama vision check | `[INFO] Ollama OK (model=qwen3.5:4b)` が **2 回** 出る (text 用 + vision 用) | vision 側だけ NG なら `[WARN] vision LLM not reachable` で disabled、 ollama の model pull 確認 |
| 1.2 | mss monitors ログ | `[INFO] mss monitors: [...]` で配信中のゲーム / OBS が映ってる monitor の index を確認 | primary 以外なら `screen.monitor_index` を更新 |
| 1.3 | macOS Screen Recording permission | 初回 `:vision` で OS popup → Allow を押す。 既に許可済なら無音で通る | reject すると黒画面 JPEG が返る → System Settings → Privacy → Screen Recording で再付与 |
| 1.4 | 起動時 vision capability log | (今回 Phase 2.5 では best-effort skip。 capability 不足は実コール時に判明) | 失敗時 `[WARN] vision comment failed: ... model does not support images` 等が出るので model を確認 |

---

## 2. vision 推論時間の体感

### 2.1 first token / total latency 測定

`:vision` を 5 回打って各回の `[VISION] capture` → `[VISION] comment done` の差を計測:

| 結果 | 判定 | 対処 |
|---|---|---|
| 〜3 秒 | ◎ 配信向き | そのまま |
| 3〜6 秒 | ○ 許容範囲 | 配信中の体感に許容できれば OK |
| 6 秒超 | × 重い | `vision.timeout_sec` を確認、 軽量モデル (3b 系) 検討、 `jpeg_quality` を 50 まで下げる |

### 2.2 capture サイズと推論時間の相関

`[VISION] capture <KB>` のサイズで推論時間が線形に増える傾向:

- 4K Retina (~300KB): 4-6 秒
- 1080p (~150KB): 2-3 秒
- 720p (~80KB): 1-2 秒

`screen.jpeg_quality` を 70 → 50 にすると ~30% 軽くなる。 ただし画質劣化で vision LLM の解像度が落ちるので smoke で確認。

---

## 3. ホスト沈黙 → vision 自動発火の体感

### 3.1 タイミング感覚

`vision.silence_sec: 16` のまま試して「16 秒が長い / 短い」 感覚をメモ:

- 配信中、 視聴者反応見ながら 12〜20s で調整候補
- 注意: 短すぎると AI が割り込み気味、 長すぎると死んだ間が伸びる

### 3.2 idle filler との重なり

8s で filler 発火、 さらに 8s 沈黙で vision 発火、 という cascading が体感で自然か:

| 結果 | 判定 |
|---|---|
| filler → 8s 沈黙 → vision: 自然 | ○ そのまま |
| filler → vision がほぼ連続: せわしない | `vision.silence_sec` を 24 まで伸ばす |
| vision が先で filler が遅れる: 違和感 | `filler.idle_silence_sec` と `vision.silence_sec` の差を保つ |

### 3.3 cooldown の効き

`vision.cooldown_sec: 60` で 1 時間配信中に **何回 vision 発火するか** カウント:

| 回数 / 1 時間 | 判定 |
|---|---|
| 0〜5 回 | ○ 適正 (沈黙が少ない配信) |
| 6〜15 回 | ○ 適正 |
| 16 回超 | cooldown を 90s に伸ばす検討 (うざい印象) |

---

## 4. vision コメント中の barge-in 効き

### 4.1 ホスト発話で中断

vision 推論中にホスト「ストップ」 と発話 → AI が止まるまでの体感 latency:

- `[VAD] host speaking, interrupting` → `[INTERRUPT] stopped in <Nms>` を計測
  - 〜250ms: 良好
  - 250〜500ms: 許容
  - 500ms 超: 推論中の cancel カスケードがボトルネック (調査必要)

vision LLM の stream_response 自体が cancel されるかも要観察。 `_fire_vision_comment` の `except asyncio.CancelledError: raise` が機能しているか。

### 4.2 通常 turn 入力での pre-empt

vision 推論中にホストが REPL で文字列入力:

- `[VISION] user turn starts, cancelling vision`
- `[INTERRUPT] stopped in <Nms>` (= `player.stop_now`)
- 通常 turn が走る

このフローが 200ms 内に完了するか確認。

### 4.3 `:vision` 連打

vision 中に `:vision` を 2 回打つ → 2 回目が `[VISION] already in flight, ignoring command` で skip。 capture が二重に走らないこと (= screen.calls = 1 のみ)。

---

## 5. monitor_index 切替時の挙動

### 5.1 USB / HDMI 抜き差し

外部モニタを途中で抜く / 差すと mss の monitors リストが変わる:

- 抜く: 期待していた monitor_index が無効になり、 mss が IndexError を raise → `_fire_vision_comment` の except で WARN swallow
- 差す: 起動後に新 monitor は反映されない (mss は起動時の構成を見る)。 demo 再起動で新構成を取得

運用上は **配信開始前にモニタ構成を確定させる** のが安全。

### 5.2 解像度変更

配信中に画面解像度を変える (Retina 倍率変更等) と、 mss の capture size が変わる → JPEG サイズ変動 → vision 推論時間が変わる。 通常配信では起きないが念のため。

---

## 6. vision コメント内容の品質

qwen3.5:4b の日本語観察精度は環境依存。 期待する内容にならない時の chunk:

| 症状 | 対処 |
|---|---|
| コメントが画面と無関係 | vision capability が機能してない可能性 → `ollama show` で再確認 |
| コードや UI 細部に固執 | `vision.prompt` で「コードや UI の細部は無視」 を強調 |
| 冷たい / ロボット口調 | `vision.prompt` の「カジュアルな日本語」 を「VTuber っぽい口調 + 親しみやすい」 等に強化 |
| 1 コメントが長すぎる | `vision.prompt` の文字数指定を「30 文字以内」 に厳格化 |
| 同じネタ連発 | 履歴を持たない設計、 cooldown 長め + ヒントとして時刻 / コメント数を入れる |

---

## 7. 既知の軽微 issue (commit 時点)

### 7.1 `[VISION] capture XKB` が 0KB / 黒画面

mss の Screen Recording permission が無いと真っ黒な画像 (RGB 全 0) が返り、 JPEG サイズも極小:

- 確認: `[VISION] capture <1KB jpeg, calling vision LLM` 等
- 対処: macOS の System Settings → Privacy & Security → Screen Recording で permission 付与
- vision LLM 側は黒画面でも何か返すが内容は意味不明 → 配信中だと一発でバレる

### 7.2 vision 中の TTS chunk 連打中に通常 turn が始まると、 stop_now が遅延

vision の TTS chunk が複数 in flight 中に「ストップ」 / 通常 turn が来ると、 RealtimeSoundDevicePlayer の `_play_lock` が現 chunk の write 完了まで待つ可能性。 Phase 2.4 sticky stop 経路と同じ。 通常 200ms 内に止まるが、 大きい chunk (1MB 超) で延びる可能性あり。

実配信で計測 → 500ms 超えるなら Phase 2.5.1 で `_safe_write` の cancel responsiveness 改善を検討。

---

## 8. ログから集めるメトリクス (週次レビュー用)

配信ログを保存して以下を週次集計:

| メトリクス | 計算方法 | 目安 |
|---|---|---|
| vision 発火回数 / 1 時間 | `[VISION] capture` の count | 5〜15 (idle 配信スタイル次第) |
| vision 平均推論時間 | `[VISION] capture` 〜 `[VISION] comment done` の差分平均 | 〜5 秒 |
| `[VISION] already in flight` 連打回数 / 1 時間 | スキップされた `:vision` の count | 0 が望ましい (連打は body language 不足のサイン) |
| capture 失敗回数 / 1 時間 | `[WARN] vision comment failed` の count | 0 が望ましい (>3 なら mss permission / model 確認) |
| vision 中断 (barge-in) 回数 | `[VISION] user turn starts, cancelling vision` + `[VAD] host speaking, interrupting` の count | 配信スタイル次第 |
| capture JPEG 平均サイズ | `[VISION] capture <KB>` の平均 | 環境固定なら一定、 急変は何か起きてる |

---

## 9. Phase 2.5.1 検討トリガー (= 機能拡張に進む条件)

以下のどれかに該当したら Phase 2.5.1 を別 commit で検討する:

- vision 推論が遅すぎて (>6s) 配信に乗せられない → 軽量モデル / quantization 検討
- mss permission denial が頻発 → 起動時 health check で permission 確認 + 早期 fail-fast
- 「画面と無関係なコメント」 が頻発 → `/api/show` で vision capability 事前 health check
- 同じネタ連発で視聴者から指摘 → 短期記憶 (直近 3 コメントを system prompt に入れる)
- emotion をそのまま流したい → `_fire_vision_comment` の `vts=None` を撤去して emotion 経路を vision にも有効化
- 連続 capture 失敗で auto-disable したい → 連続 N 回失敗カウンタを screen に持つ

実装方針候補:
- `screen.capability_check`: 起動時に 1 回 capture 試して permission / size を確認
- `vision.history_size`: 直近 N コメントを vision_prompt に append
- `vision.emotion_enabled`: vision コメントから `<emotion>` を抽出 (Phase 2.1 と同じ extractor 流用)

---

## 10. 検証履歴 (運用後追記用)

| 日付 | 配信時間 | 異変 / 気付き | 対処 |
|---|---|---|---|
| YYYY-MM-DD | (例) 2 時間 | (例) vision で「ターミナル」 と毎回言う、 多様性不足 | 短期記憶を vision_prompt に入れる検討 |
| | | | |
| | | | |

> 配信後に毎回ここに 1 行ずつ書いていく。 数行たまったら Phase 2.5.1 / Phase 2.6 の優先度判断に使う。
