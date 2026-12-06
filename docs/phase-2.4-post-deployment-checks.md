# Phase 2.4 — 運用後チェックリスト

> Phase 2.4 (マイク + Silero VAD) を実装後、 **実際の配信** を回しながら検証すべき項目を網羅する。 unit / integration テストでは捕まえられない、 環境依存・体感ベースの問題を拾うための doc。

最終更新: 2026-04-29 (Phase 2.4 完了直後)

---

## 1. 配信開始前のセルフチェック (毎回)

| # | 項目 | 期待 | NG 時の対処 |
|---|---|---|---|
| 1.1 | 起動時ログ | `[INFO] mic: <name> (16000Hz, mono)` で **物理マイク** が表示される | `Altuber Output` / `BlackHole` / `Multi-Output` だったら即停止。 `audio.host_mic_device` を物理マイクの device id に変更 |
| 1.2 | 起動時 silero load | `[INFO] silero-vad loaded` 相当のエラーなし。 ImportError 出てたら energy fallback ログを確認 | silero 期待してたなら `pip install -e '.[vad]'` 再実行 |
| 1.3 | filler pre-render | `[INFO] Filler: pre-rendered N/M clips ...` の N が期待値 (= 5) | 0 / N == 0 ならフィラー機能無効化、 AivisSpeech 起動確認 |
| 1.4 | mic queue full 警告なし | `[WARN] mic queue full, dropped X frames` が出ない (起動時 0、 配信中も 0) | 起動順序 (vad build → mic.start) は実装済。 出続けるなら CPU 負荷高すぎ or VAD 推論遅延 |

---

## 2. VAD false positive (誤発火) チェック

### 2.1 環境ノイズで誤発火していないか

無音状態で 5 分間放置して `[VAD] host speaking, interrupting` が **何回出るか** 数える。

| 結果 | 判定 | 対処 |
|---|---|---|
| 0 回 | ◎ 完璧 | そのまま |
| 1〜2 回 / 5 分 | ○ 許容範囲 | 配信実害あれば threshold 0.55→0.6 |
| 3 回以上 / 5 分 | × 過敏 | threshold を 0.7〜0.85 に。 マイク位置を口元から離す |

### 2.2 打鍵音 / マウスクリックで誤発火していないか

Phase 2.4 smoke で「キーボード打鍵中に VAD fire しまくる」 という疑いが出た (実際は発声してた誤認識)。 配信中は打鍵頻度高いので要モニタ。

- **メカニカルキーボード + close-mic**: silero でも transient peak で稀に誤発火
- 対処: `interrupt_min_speech_ms` を 180→240 に伸ばす (打鍵音は短いので確認窓を伸ばすと弾ける)

### 2.3 環境音 (エアコン / 足音 / ペット鳴き声) で誤発火していないか

silero は人声 vs 非人声を分けるが、 ペットの声・笑い声・遠くの会話は人声扱いされる可能性。 配信ログを目視。

---

## 3. self-feedback (AI 自分の声を VAD が拾う) チェック

Phase 2.4 では **物理層** で防ぐ方針 (β = 物理マイク + ヘッドホン)。 実運用で起きてるかチェック:

### 3.1 検出方法

AI が長文を喋ってる最中 (例: `> 自己紹介を 30 秒で長めに話して`) に **ホストは無発声** で:

- `[VAD] host speaking, interrupting` が出る → self-feedback 発生
- 出ない → OK

### 3.2 発生してた時の切り分け

| 症状 | 推定原因 | 対処 |
|---|---|---|
| AI 出力が大音量のスピーカー、 マイクが近く | スピーカー → マイクへの音漏れ | ヘッドホン / イヤホン使用に切替 |
| マイクが `BlackHole` / `Altuber Output` / `Multi-Output` | loopback デバイス選択ミス | `audio.host_mic_device` を物理マイクに |
| ヘッドホン使用なのに発生 | OS の audio routing 異常 (System Audio Capture 等) | macOS の Sound 設定で input device を確認 |
| 上記すべて OK でも稀に発生 | 環境 reflective (壁の反響) / 大音量 AI 出力 | threshold 0.7〜0.85 / Phase 2.4.1 で echo cancel |

### 3.3 配信開始前の事前テスト

毎配信前に `> 自己紹介を 1 分話して` で 1 分間ホスト無発声、 self-interrupt が 0 回なら OK。

---

## 4. idle filler (沈黙時 AI 自発発話) 体感チェック

### 4.1 タイミング感覚

- `idle_silence_sec: 8` のまま試して「8 秒が長い / 短い」 感覚をメモ
- 配信中、 視聴者反応見ながら 5s〜12s で調整候補
- 注意: 短すぎると AI が割り込み気味、 長すぎると死んだ間が伸びる

### 4.2 cooldown が効きすぎていないか

- 5 clip × `cooldown_sec: 60` + `global_cooldown_sec: 20` の二重 cooldown
- 1 時間配信で idle filler が **何回鳴ったか** カウント
  - 0〜5 回: 少なすぎ → `cooldown_sec` を 30 まで下げる検討
  - 6〜15 回: 適正
  - 15 回超: 多すぎ → `global_cooldown_sec` を 30 に上げる

### 4.3 cliché 化していないか

5 clip ローテーション中、 視聴者から「またそれ?」 という反応が出始めたら:
- assets/fillers に新規 clip を追加 (text + valid_actions / valid_modes)
- `max_uses_per_stream: 5` を 3 に下げて 1 配信内バリエーション増やす

---

## 5. barge-in (ホスト発話で AI 中断) 効きチェック

### 5.1 反応速度

- AI 発話中に「ストップ」 と発話 → AI が止まるまでの体感 latency
- ログで `[VAD] host speaking, interrupting` → `[INTERRUPT] stopped in <Nms>` を計測
  - 〜250ms: 良好
  - 250〜500ms: 許容
  - 500ms 超: ボトルネック調査 (VAD 推論時間 / player.stop_now)

### 5.2 失敗ケース

- ホスト「ストップ」 と言ったのに AI が止まらない → log で `[VAD] host speaking` 出たか確認
  - 出てない: VAD が拾ってない (threshold 高い / マイクが遠い / `interrupt_min_speech_ms` 長すぎ)
  - 出てる: 既存 interrupt_event 経路の問題、 ログ全文を confirm

### 5.3 過剰反応

- ホストが軽く咳をしたら AI が止まる → confirmation 窓が短い
  - `interrupt_min_speech_ms: 180` → 240 まで伸ばす

---

## 6. マイク機材変更時のチェック

USB マイク差し替え / Bluetooth ヘッドホン接続 / 再起動などで **device id が変わる**:

- 起動時に `[INFO] mic: <name>` で確認
- 期待と違ったら `audio.host_mic_device` を更新
- device id 一覧は `~/.venv/bin/python3 -c "import sounddevice as sd; print(sd.query_devices())"` で取得

device 名で固定したい場合は文字列指定可能 (`audio.host_mic_device: "nuroum V11"`)。 ただし完全一致なので OS の表示名と一致させる必要あり。

---

## 6.5. 既知の軽微 issue (commit 時点)

### `||PaMacCore (AUHAL)|| Error on line 2796: err='-50'`

VAD interrupt 直後の stream teardown タイミングで稀に Core Audio が paramErr (`-50`) を吐く。 **demo は正常継続**、 turn 完走、 次 turn も問題なし。 SIGTRAP のような fatal ではない。

- 観測条件: `[INTERRUPT] stopping within 200ms` の直後、 `[INTERRUPT] stopped in <N>ms` の前
- 推定原因: `stream.abort()` + `stream.close()` の thread と play_stream 側の post-loop teardown が時間差で動く時の Core Audio 内部状態
- 影響: なし (warning のみ)
- Phase 2.4.1 で扱う候補 (= echo cancel と同じく運用観察してから判断)

実配信で 1 時間あたり何回出たか記録、 5 回超えたら原因深掘りする。

---

## 7. 異変があった時の即時対処フロー

| 症状 | 即時対処 (配信中でも) | 後で調査 |
|---|---|---|
| AI が無限ループで止まる | Ctrl+C で turn cancel、 `audio.vad.enabled: false` で即時 VAD 切り | self-feedback 経路の特定 |
| 起動失敗 (silero crash 等) | `audio.vad.provider: energy` に切替で graceful | torch / silero-vad のバージョン確認 |
| マイク not found | `audio.host_mic_device: null` で default 入力 | 物理接続 / OS Sound 設定 |
| filler 鳴りすぎ | `audio.vad.enabled: true` のまま `filler.enabled: false` で idle filler 停止 (turn 内 filler は残る) | Phase 2.3 の filler tuning |
| filler 鳴らない | `filler.idle_silence_sec` を短く / `filler.global_cooldown_sec` を短く | 5 clip 全部 max_uses_per_stream に達したか確認 |

---

## 8. ログから集めるメトリクス (週次レビュー用)

配信ログを保存して以下を週次集計:

| メトリクス | 計算方法 | 目安 |
|---|---|---|
| VAD interrupt 回数 / 1 時間 | `[VAD] host speaking` の count | 配信スタイル次第 (10〜60) |
| idle filler 発火回数 / 1 時間 | `[FILLER] idle decision=selected` の count | 5〜15 |
| idle filler skip 内訳 | `decision=global_cooldown / no_available_clip / latency_too_low` の比率 | global_cooldown 過多なら閾値見直し |
| barge-in 平均反応時間 | `[VAD] host speaking` 〜 `[INTERRUPT] stopped` の差分平均 | 〜250ms |
| mic queue full 回数 | `[WARN] mic queue full` の count | 0 が望ましい |

---

## 9. Phase 2.4.1 検討トリガー (= 真の echo cancel 実装に進む条件)

以下のどれかに該当したら Phase 2.4.1 (echo cancel) を別 commit で検討する:

- 物理層対策 (物理マイク + ヘッドホン) を全部やっても self-feedback が残る
- threshold を 0.85 まで上げないと self-feedback が止まらない (= ホスト声まで弾く)
- 視聴者から「AI が勝手に止まる」 という指摘が複数件
- BlackHole 経由でしかルーティングできない構成 (= 物理マイクが使えない)

実装方針候補:
- `webrtc-audio-processing` (AEC モジュール、 Python binding あり)
- `speex-dsp` の AEC
- 自前で adaptive filter (NLMS) — 学習コスト高

---

## 10. 検証履歴 (運用後追記用)

| 日付 | 配信時間 | 異変 / 気付き | 対処 |
|---|---|---|---|
| YYYY-MM-DD | (例) 2 時間 | (例) 打鍵音で 5 回 false interrupt | threshold 0.55 → 0.65 で再配信 OK |
| | | | |
| | | | |

> 配信後に毎回ここに 1 行ずつ書いていく。 数行たまったら Phase 2.4.1 / Phase 2.5 の優先度判断に使う。
