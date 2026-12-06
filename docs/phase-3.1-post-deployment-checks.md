# Phase 3.1 — 運用後チェックリスト

> Phase 3.1 (YouTube Live Chat ingest + AI 応答) を実装後、 **実際の配信** を回しながら検証すべき項目を網羅する。 unit / integration テストでは捕まえられない、 環境依存・体感ベースの問題を拾うための doc。

最終更新: 2026-05-05 (Phase 3.1 完了直後)

---

## 1. 配信開始前のセルフチェック (毎回)

| # | 項目 | 期待 | NG 時の対処 |
|---|---|---|---|
| 1.1 | `--youtube` フラグ起動でログ確認 | `[YOUTUBE] resolved live_chat_id=...` (attempt 1/10) が出る | resolve リトライログが続く場合は YouTube Studio 側で「Go Live」 ボタン押下確認 |
| 1.2 | `[INFO] YouTube comments: ...` ログ | `poll_min=5.0s, max_queue=5, excluded=N, max_chars=200` 等が出る | excluded=0 の時は `excluded_channel_ids` 未設定 → 自分とホストの channel ID を入れる |
| 1.3 | api_key の権限 | YouTube Data API v3 が有効化されている | Google Cloud Console で API を enable + key 制限 (referrer / IP) を見直し |
| 1.4 | quota 残量の事前確認 | Google Cloud Console の Quota ページで daily quota が 8,000 units 以上残ってる | 配信前日に他の API 消費があれば配信中盤で 403 に当たる |
| 1.5 | excluded_channel_ids に **自分とホスト両方** | リスト型に複数 ID 入っている | 抜けるとホストのテストコメに AI が反応する事故 |

---

## 2. polling 間隔と quota 消費の体感

### 2.1 配信時間別の安全な poll_interval_min_sec

| 配信時間 | 推奨 poll_interval_min_sec | 1 日あたりの quota 消費 | 備考 |
|---|---|---|---|
| 〜1h | 3.0 | 6,000 / 10,000 | コメ拾いが速い体感 |
| 〜2h | 5.0 (default) | 7,200 / 10,000 | バランス推奨 |
| 〜4h | 10.0 | 7,200 / 10,000 | コメ拾いが遅い感あるが quota 持つ |
| 8h+ | quota 増額申請 | 10,000+ | Google Cloud で apply |

### 2.2 API レスポンスの `pollingIntervalMillis` 観察

`liveChatMessages.list` のレスポンスに含まれる `pollingIntervalMillis` は混雑時に長くなる:
- 通常: 5,000-7,000ms
- 視聴者多数 / 投稿頻度高: 7,000-15,000ms
- API 側が「これより速くは来るな」 と返す hint なので **必ず尊重**

実装は `max(api_pollingIntervalMillis / 1000, config_min)` で確実に守っている。

---

## 3. 初回コメ「〇〇さん」 の体感

### 3.1 視聴者反応

初回コメに対して名前を呼ぶ vs 呼ばない、 視聴者の反応を観察:

| 結果 | 対処 |
|---|---|
| 「自分の名前呼んでくれた」 と喜ばれる | そのまま (= default) |
| 名前の発音が変 / 読めない (英数字のみ) | `comment_prompt_first_seen` template で「名前を呼ばずに」 と書き換え |
| 同 channel が連投すると 2 回目以降は本文だけで違和感 | template の `comment_prompt_returning` で「短く 'あ、 また来てくれた' 等の継続感」 を入れる |

### 3.2 session-local seen_users の限界

- demo 再起動で `seen_users` がリセット → 同じ常連でも初回判定になる
- Phase 3.2 の `viewer_profiles` 永続化で解決予定
- 短期 (1 配信内) なら問題なし

---

## 4. comment reply の latency 体感

### 4.1 turn 完了 → reply 開始までの待ち時間

`comment_silence_sec=0.5` (default) で:
- AI 発話完了 → 0.5s 沈黙待機 → reply 開始
- ホスト一瞬無言 → 0.5s で AI が割り込み = 「息継ぎを認識しない」 ように見える

体感調整:
| 結果 | 対処 |
|---|---|
| reply 速すぎてホストの発話を遮る | `comment_silence_sec` を 1.0-1.5 に伸ばす |
| reply 遅すぎてコメが流れる | `comment_silence_sec` を 0.3 に縮める |

### 4.2 LLM first_token 計測

comment reply の `[LLM] first token in Nms` を観察:
- qwen3.5:4b で 〜500ms が普通
- 1500ms 超えなら filler 検討 (`comment_filler_enabled: true`)
- 3000ms 超えなら model warmup / VRAM 圧迫を疑う

---

## 5. queue 満杯時の drop 挙動

`max_queue_size=5` (default) で:

```
[YOUTUBE] queue full (size=5), dropped head: 'oldest comment...' from oldfan
```

このログが頻発する場合:
- `max_queue_size` を増やす (= 10-20、 ただしメモリ + reply 完走時間に注意)
- `comment_silence_sec` / `comment_cooldown_sec` を縮めて消化速度↑
- 大規模配信なら filtering を強化 (Phase 3.3 の priority logic)

---

## 6. ホスト発話で comment 中断 (Q3β)

### 6.1 barge-in 効き

comment reply 中にホスト「ストップ」 と発話 → 期待:
```
[VAD] host speaking, interrupting
[COMMENT] cancelling for vad interrupt
```

止まるまでの latency:
- 〜250ms: 良好
- 250-500ms: 許容
- 500ms 超: `_safe_write` の cancel responsiveness 改善検討 (Phase 2.4 sticky stop と同じ)

### 6.2 通常 turn 入力で comment 中断

REPL に通常文字列入力で comment が止まるか:
```
[COMMENT] user turn starts, cancelling comment
[INTERRUPT] stopped in <Nms>
```

### 6.3 `:reply` 連打

`:reply` を 2 回連続で打つ → 2 回目は `[COMMENT] already in flight, ignoring command` で skip。 連打しても comment_holder 二重作成しない。

---

## 7. 通常 turn 入力で comment 中断

vision とは別経路だが同様に確認:
- `[TURN] user turn starts, cancelling turn` ではなく `[COMMENT] user turn starts, cancelling comment` (= `_preempt_other_speech_tasks` 経由)
- `[INTERRUPT] stopped in 200ms 内` を観察

---

## 8. excluded_channel_ids の運用

### 8.1 自分の channel_id を入れ忘れる事故

最も多い事故:
- 配信開始前に `excluded_channel_ids: []` のまま起動
- 自分が「テストコメ」 として打ったコメに AI が初回プロンプトで反応
- 「あなた、 ホスト本人さん？」 のような不自然な応答が配信に乗る

対処:
- 自分の channel_id (= URL `https://www.youtube.com/channel/UCxxx` の `UCxxx` 部分) を取得
- 共演ホストいる場合はホスト分も追加
- 配信前 smoke で `:reply` を打って自分のテストコメが queue に入らないこと確認

### 8.2 channel_id の取得方法

YouTube Studio → 設定 → チャンネル → 詳細設定 → 高度な設定 → ユーザー ID。 または公開ページで「Share channel」 → URL の `UCxxx`。

---

## 9. live chat 終了時の demo 継続

### 9.1 配信終了 (= YouTube Studio で「End Stream」)

期待ログ:
```
[YOUTUBE] live chat ended, comment_worker exiting
```

demo 全体は継続する (= 通常 turn / vision / VAD は動く)。 youtube 経路だけ静かに stop。

### 9.2 quota 枯渇 (配信中盤に突然来る)

```
[YOUTUBE] quota exceeded, comment_worker exiting (will not retry)
```

ERROR log + comment_worker exit。 demo 継続。 ホストは「コメが急に拾われなくなった」 と気付くので、 quota 表で事前に長時間配信用 poll 間隔を選んでおく。

### 9.3 network 一時切断

5xx / `aiohttp.ClientError` / `TimeoutError` は WARN ログで retry 継続:
```
[YOUTUBE] poll network error: ClientError, retrying in 5.0s
```

短時間 (数分以内) の切断なら自動回復。 長時間切断 → 4xx に当たれば 5 回連続で fatal exit。

---

## 10. 検証履歴 (運用後追記用)

| 日付 | 配信時間 | 異変 / 気付き | 対処 |
|---|---|---|---|
| YYYY-MM-DD | (例) 1.5 時間 | (例) 6h 配信予定だったが quota が 4h で枯渇 | poll_interval_min_sec を 5 → 10 に延長 |
| | | | |
| | | | |

> 配信後に毎回ここに 1 行ずつ書いていく。 数行たまったら Phase 3.1.1 / 3.2 / 3.3 の優先度判断に使う。
