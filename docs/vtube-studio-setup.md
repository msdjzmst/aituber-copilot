# VTube Studio セットアップ Memo (Phase 1.5 事前準備)

> Phase 1 の `python -m aituber.demo` は VTS 抜きで動く。Phase 1.5 で `--vtube` フラグの VTS Plugin API 連携を行う際、リップシンクを動かすには以下のセットアップが必要。
> 2026-04-27 のセッションで実機で詰めた手順 + ハマりポイント集。

## 検証済み環境

- macOS, Apple Silicon (M4 Max, 128GB RAM)
- VTube Studio (Steam 版 + 個別 `.app` 配布版)
- 桃瀬ひより Free Live2D モデル (Live2D 公式サンプル)
- AivisSpeech Local Engine (port 10101)
- BlackHole 2ch (Homebrew Cask)

---

## 1. VTube Studio インストール / macOS Gatekeeper 突破

公式配布の `.dmg` 経由でインストールした場合、Apple 公証されてないため Gatekeeper に弾かれる ("`AivisSpeech.app` は開いていません" のような警告。"ゴミ箱に入れる" は **絶対押さない** こと、"完了" を押す)。

quarantine 属性を再帰削除する:

```bash
xattr -dr com.apple.quarantine /Applications/VTube\ Studio.app
# または個別配布版:
xattr -dr com.apple.quarantine ~/Applications/VTube\ Studio.app
```

その後 `open` で起動できる。リバーシブル (`xattr -w com.apple.quarantine ...` で戻せる) なので安全。

---

## 2. Plugin API を有効化

VTS の Settings (歯車アイコン) の右側に **黒い猫アイコンの「Plugins」** がある。それを開く:

| 項目 | 値 |
|---|---|
| **Start API (allow plugins)** | **ON** (トグル左→右) |
| **Port** | **8001** (デフォルト、 demo の `--vtube` も同じ) |
| Status | (green dot) `API started and running. API address: ws://0.0.0.0:8001` |

注意: VTS 本体には複数の WebSocket / API 設定画面があり、ここを間違えやすい:
- **「Connection Settings (WiFi)」 (port 25565)** ← iOS/iPadOS の VTS Mobile 連携用、 別物
- **「Live2D Cubism Editor API」 (port 22033)** ← Live2D Editor 同期用、 別物
- **「Plugins」 → 「Start API」 (port 8001)** ← **これが正解** (Plugin API)

確認:
```bash
lsof -nP -iTCP:8001 -sTCP:LISTEN
# COMMAND  PID  USER  ...  TCP *:8001 (LISTEN)
# (COMMAND 列は "VTube\x20" のように空白がエスケープされて表示される)
```

---

## 3. 音声ルーティング (BlackHole + Multi-Output)

VTS のリップシンクは「マイク入力」 経由なので、 demo の TTS 出力を **仮想ループバック (BlackHole)** で VTS のマイクに流す必要がある。 同時に自分の耳でも音をモニターしたいので、 **Multi-Output Device** で並列出力する。

### BlackHole 2ch インストール

```bash
brew install blackhole-2ch
```

### Multi-Output Device の作成 (おすすめ。Aggregate より柔軟)

Audio MIDI 設定 を起動 → 左下の `+` → 「**マルチ出力装置を作成**」 → 名前を `AItuber Multi` (任意) に変更:

| 項目 | 値 |
|---|---|
| 含めるデバイス | [check] **(普段使ってる出力)**: 例 `soundcore Liberty 4 Pro` (BTイヤホン) |
| | [check] **BlackHole 2ch** (必須) |
| クロックソース (マスター装置) | **BlackHole 2ch** (BT のドリフト補正のため) |
| 音ずれ補正 | BTイヤホン側にチェック |

#### Aggregate Device との違い

- **Aggregate Device (機器セット)**: 物理デバイスの組み合わせ。 **Bluetooth デバイスを含められないことがある**
- **Multi-Output Device (マルチ出力装置)**: 純粋にシステム音声を複数デバイスに分配。 BT も含められる、 制約少ない

最初は「Altuber Output」 という Aggregate を作ったが、 BT イヤホンが組み込めず音が聞こえなかった。 → Multi-Output に切り替えて解決。

### システム出力先を切替

System Settings → Sound → Output で `AItuber Multi` を選ぶ。

確認:
```bash
~/.venv/bin/python3 -c "import sounddevice as sd; print(sd.query_devices(kind='output')['name'])"
# → AItuber Multi
```

---

## 4. VTS Microphone Settings

VTS の Settings → Microphone Settings (黒猫がマイクを持ってるアイコン):

| 項目 | 値 |
|---|---|
| **Use microphone** | **ON** ← これを忘れると一切動かない |
| **Microphone** ボタン | クリック → 入力デバイスから **BlackHole 2ch** を選択 |
| Preview microphone audio | デバッグ時のみ ON (BlackHole 経由の音が自分の耳にエコーで返るので、経路確認に有効) |
| Volume gain | 40 (デフォルト) で OK。反応が鈍ければ 70-90 へ |
| Volume cutoff | 10 (デフォルト) で OK |

---

## 5. Lipsync System Type の罠

VTS の最新版では **「Simple Lipsync」 (旧 Default Lipsync) が廃止**され、 **Advanced Lipsync (uLipSync by hecomi)** に統合された。

- 「Lipsync Type」 ボタンを押すと System Type 選択画面が出るが **「Advanced Lipsync (uLipSync)」 一択**
- 「Default Lipsync を選びたい」 と思っても選択肢に存在しない
- 「Cancel」 で閉じても (= System Type 未選択でも)、 Lipsync 自体は **モデル個別の AUTO SETUP** で動かせる

つまり Lipsync System Type の選択は本質的にあまり関係ない。次の AUTO SETUP の方が重要。

---

## 6. モデル個別 AUTO SETUP (ロケットアイコン)

桃瀬ひよりのモデルアイコンをクリック → **モデル個別設定画面** が開く。 一番下に大きな青いボタン:

> **AUTO SETUP** (大きな青ボタン、ロケット型のアイコン付き)

これを押すと、 モデル全体のパラメータが Live2D 標準名 (MouthOpen, MouthSmile, EyeLOpen, etc) に自動マッピングされる。

桃瀬ひより Free の場合の結果:
```
Created:
  MouthSmile → ParamMouthForm
  MouthOpen  → ParamMouthOpenY

Not found in Live2D model:
  ParamA, ParamI, ParamU, ParamE, ParamO, ParamSilence
```

→ Free モデルには **母音別パラメータ (ParamA/I/U/E/O) が無い** ため、 AUTO SETUP では mouth 系 (open / smile) のみ設定される。

### Microphone Settings の中の「Set up in model」 ボタンとの違い

これと別に、 **Advanced Lipsync (uLipSync) の設定画面** にも 「Set up in model」 という人型アイコンのボタンがある:

```
Set up in model:
  Deleted:
    MouthSmile → ParamMouthForm
    MouthOpen  → ParamMouthOpenY
  Created:
    (同じマッピングを再構築)
  Not found in Live2D model:
    ParamA, ParamI, ParamU, ParamE, ParamO, ParamSilence
```

機能的には似ているが、 **モデル個別設定画面の「AUTO SETUP」 が本命**。 こちらは Lipsync 以外も含めた全パラメータの自動マッピング。

---

## 7. 真の根本原因: `Mouth Open` の Input source

**AUTO SETUP しても口が動かない場合の核心**:

VTS の Live2D Parameters 画面 (Settings の中。 モデル設定とは別) で `Mouth Open` のマッピング行を見ると、 デフォルトで:

```
Mouth Open
  Input:  → MouthOpen           ← 顔トラッキング (Webcam) からの入力
  Output: → ParamMouthOpenY     ← Live2D の口開閉
  IN/OUT range: 0..1 → 0..2.1
```

**Webcam が OFF または顔が映ってない場合、 `MouthOpen` 入力は常に 0** で固定される → ParamMouthOpenY も 0 → 口が閉じたまま。 voice 入力は内部で計算されているが、 このマッピングに繋がっていない。

### 解決: Input source を `VoiceVolumePlusMouthOpen` に変更

`Mouth Open` 行の **Input ボタン** をクリックしてリストから `VoiceVolumePlusMouthOpen` を選ぶ:

```
Mouth Open
  Input:  → VoiceVolumePlusMouthOpen   ← OK: 顔 + 音声 の合成値
  Output: → ParamMouthOpenY
```

これで:
- Webcam OFF: voice volume だけで口が動く (= 配信時、 顔出ししない場合の挙動)
- Webcam ON: voice + 顔の口開度の合成 (= 顔出し配信、 自然)

### おまけ: `Mouth Smile` も同様に

`Mouth Smile` 行の Input を **`VoiceFrequencyPlusMouthSmile`** に変更すると、 母音識別 (高周波寄り = 「い」、低周波寄り = 「う」など) で口の形 (`ParamMouthForm`) が voice に応じて変化し、 表現力が上がる。

---

## 8. 動作確認

### 経路 1 (BlackHole → VTS マイク)

```bash
say -v "Kyoko" "あいうえお"
```

- Microphone Settings の **「Preview microphone audio」 ON** で流すと、 BTイヤホンに **2回エコー** で聞こえる (元の say + VTS 経由)
- これが聞こえれば BlackHole→VTS の経路は OK

### 経路 2 (Voice → モデルの口)

`Mouth Open` の Input を変更後に同じ say を流すと、 **桃瀬ひよりの口が音量に合わせて開閉**する。

### 本番 (AivisSpeech 経由)

```bash
cd /path/to/aituber_copilot && ~/.venv/bin/python3 -m aituber.demo
> こんにちは、自己紹介して。
# → AivisSpeech (まお声) で再生
# → BlackHole → VTS → 桃瀬ひよりの口が連動
```

---

## トラブルシューティング表

| 症状 | 原因 / 対処 |
|---|---|
| VTS API が listen してない (`lsof -nP -iTCP:8001` 空) | Plugins 画面で「Start API」 が OFF。 ON にする |
| say の音が自分に聞こえない | システム出力が BTイヤホンを含む Multi-Output (`AItuber Multi`) になってない |
| **マイクメーター反応なし** | Microphone が BlackHole 2ch になってない、 or システム出力に BlackHole が含まれてない |
| **マイクメーター反応するが口動かない** | **`Mouth Open` の Input が `MouthOpen` (顔) のまま**。 `VoiceVolumePlusMouthOpen` に変更 (本ガイドの section 7) |
| Lipsync System Type で「Default」 が無い | 仕様。 Advanced Lipsync (uLipSync) しか実装されてない |
| AUTO SETUP しても動かない | section 7 の Input source 変更が別途必要 |
| 桃瀬ひよりの絵が静止 (瞬きすらしない) | `.png` 静止画として読み込んでる可能性。 `.model3.json` を含む Live2D モデルフォルダを正しくロードする |
| Bluetooth デバイスが Aggregate に含められない | macOS の制約。 Multi-Output Device に切り替える |

---

## 参考: 桃瀬ひより Free モデル パラメータ一覧

`hiyori_free_t08.cdi3.json` から抽出 (Live2D 公式サンプル)。

### 持っているパラメータ

| グループ | パラメータ ID | 名前 |
|---|---|---|
| 顔 | ParamAngleX / Y / Z | 角度 X / Y / Z |
| 顔 | ParamCheek | 照れ |
| 目 | ParamEyeLOpen / ROpen | 左右目 開閉 |
| 目 | ParamEyeLSmile / RSmile | 左右目 笑顔 |
| 目玉 | ParamEyeBallX / Y | 目玉 X / Y |
| 眉 | ParamBrowLForm / RForm | 左右眉 変形 |
| **口** | **ParamMouthForm** | **口 変形** ← MouthSmile の出力先 |
| **口** | **ParamMouthOpenY** | **口 開閉** ← MouthOpen の出力先 |
| 体 | ParamBodyAngleX / Y / Z, ParamBreath | 体の回転、 呼吸 |
| 腕 | ParamArmLA / RA | 左右腕 A |
| 揺れ | ParamHairAhoge / Front / Side / Back / SideUp | 髪揺れ各種 |
| 揺れ | ParamRibbon, ParamSkirt, ParamSideUpRibbon | リボン / スカート / 髪飾り |

### 持っていないパラメータ (Advanced Lipsync で要求される)

- ParamA, ParamI, ParamU, ParamE, ParamO (母音別開度)
- ParamSilence (無音時の口形)

→ Advanced Lipsync の **音素別マッピング** は使えない。 が、 `VoiceVolumePlusMouthOpen` 経由で `ParamMouthOpenY` を駆動する方式なら問題なく動く (本ガイドで解決済み)。

---

## 参考リンク

- [VTube Studio 公式 Wiki: Lipsync](https://github.com/DenchiSoft/VTubeStudio/wiki/Lipsync)
- [BlackHole 公式](https://existential.audio/blackhole/)
- [Live2D Sample Data (桃瀬ひより)](https://www.live2d.com/download/sample-data/)
- [VTube Studio Plugin API Docs](https://github.com/DenchiSoft/VTubeStudio/wiki/Plugin-API)
