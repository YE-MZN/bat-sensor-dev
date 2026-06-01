# 地磁気補助型IMUスイング解析アルゴリズム 開発方針

## 0. このドキュメントの目的

このドキュメントは、Premoセンサを用いた野球バットスイング計測ソフトにおいて、加速度・ジャイロ・地磁気を用いた解析アルゴリズムを段階的に開発するための方針を整理したものです。

GitHub Copilot や開発者がこの方針を読んだときに、以下を理解できることを目的とします。

- 既存のIMU-onlyアルゴリズムをなぜ維持するのか
- 地磁気をどのように使うべきか
- 9軸姿勢推定をどの順序で検証すべきか
- 地磁気が取得できない、または品質が悪い場合にどう退避するか
- 一度に変更しすぎず、改善要因を切り分けるための開発順序

本プロジェクトでは、理想としては9軸処理を目指す。ただし、地磁気は環境影響や取得不良の可能性があるため、地磁気に完全依存するのではなく、IMU-onlyでも成立する基盤を維持しながら、地磁気が有効な場合に性能を拡張する。

---

## 1. 基本思想

### 1.1 目指すアルゴリズム像

本プロジェクトの最終的な方向性は、以下である。

```text
適応型9軸フュージョン + IMU fallback
```

または、実装上の名称としては以下のように捉える。

```text
地磁気補助型IMUスイング解析アルゴリズム
```

ここで重要なのは、「地磁気アルゴリズム」ではなく「地磁気補助型」とする点である。

地磁気が良好な場合は、9軸処理により初期姿勢、heading、yawドリフト、方向系指標を強化する。一方で、地磁気が悪い場合でも、既存の速度・タイミング系指標はIMU-onlyで安定して出力できるようにする。

---

## 2. センサ構成と前提

### 2.1 入力データ

想定する入力は以下である。

```text
加速度:
- ax_mg
- ay_mg
- az_mg

ジャイロ:
- gx_dps
- gy_dps
- gz_dps

地磁気:
- mx_ut
- my_ut
- mz_ut
```

### 2.2 サンプリングレート

現在の想定は以下である。

```text
IMU（加速度・ジャイロ）: 約960 Hz
地磁気: 50 Hz
```

このため、960 HzのIMU配列上では、地磁気データは約19〜20サンプルごとに更新される階段状の波形になる。

```text
960 Hz / 50 Hz = 19.2
```

これは仕様上自然な挙動であり、不具合ではない。

---

## 3. 開発上の大原則

### 3.1 一度に複数の大きな変更をしない

以下のような変更を同時に行ってはいけない。

```text
NG:
- 地磁気補正の追加
- インパクト検出の変更
- ヘッドスピード算出式の変更
- 9軸姿勢推定の導入
```

これらを同時に変更すると、何が改善に寄与したのか、何が悪化要因なのか判断できなくなる。

### 3.2 既存指標を壊さない

既存のIMU-onlyで算出できる指標は、地磁気の状態に関係なく常に出力できるようにする。

```text
Core metrics:
- インパクト時刻
- スイング開始時刻
- 最大角速度
- インパクト時角速度
- 相対ヘッドスピード
- スイング時間
```

### 3.3 地磁気由来の指標には品質ステータスを持たせる

地磁気を使った指標は、数値だけでなく状態も出す。

```text
valid       : 信頼してよい
medium      : 参考値として扱う
bad         : 使用しない
unavailable : 算出不可
```

---

## 4. アルゴリズム全体構造

推奨する構造は3層である。

```text
Layer 1: Core Algorithm
    IMU-onlyで必ず成立する基盤

Layer 2: Mag Assist
    地磁気が使えるときだけ補正・安定化に使う層

Layer 3: Mag Derived Metrics
    地磁気が良好なログだけで追加指標を出す層
```

---

## 5. Layer 1: Core Algorithm

### 5.1 目的

地磁気がなくても、野球バットスイングの基本指標を安定して算出する。

### 5.2 入力

```text
- ax_mg, ay_mg, az_mg
- gx_dps, gy_dps, gz_dps
```

### 5.3 出力

```text
- t_start
- t_imp
- gyro_norm
- omega_max
- omega_imp
- V_head
- swing_time
```

### 5.4 方針

バットを剛体に近い回転運動として扱う。

```text
V_head ≒ |omega| * r_eff
```

ここではグローバル座標での絶対軌道再構成や、加速度の長時間積分による位置推定は行わない。

---

## 6. Layer 2: Mag Assist

### 6.1 目的

地磁気が良好な場合に限り、以下を補助する。

```text
- 初期heading推定
- 初期姿勢推定
- yawドリフト抑制
- ログ間の向き合わせ
- センサ取り付け姿勢補正の候補
```

### 6.2 注意点

地磁気は以下の影響を受ける可能性がある。

```text
- バット周辺の金属
- 電池
- 基板
- 配線
- 環境磁場
- センサ取得不良
- パケット異常
```

そのため、地磁気を常時強く信用してはいけない。

### 6.3 使用方針

```text
低速区間:
    地磁気を比較的使いやすい
    初期headingや初期姿勢に使う

スイング中:
    gyro主体
    地磁気補正は弱くする

インパクト近傍:
    地磁気補正は基本的に使わない、または極めて弱くする

フォロー後:
    品質が良ければ終端heading確認に使う
```

---

## 7. Layer 3: Mag Derived Metrics

### 7.1 目的

地磁気品質が良いログに限り、方向系・姿勢系の追加指標を出す。

### 7.2 候補指標

```text
- インパクト時heading
- スイング開始からインパクトまでのheading変化量
- 構え方向に対する相対スイング方向
- heading再現性
- スイング面の傾向
- センサ取り付け姿勢のばらつき指標
```

### 7.3 出力方針

地磁気由来の指標は、必ず品質状態を付ける。

```json
{
  "heading_at_impact": {
    "value_deg": 128.4,
    "status": "valid",
    "source": "mag_assist"
  },
  "swing_direction": {
    "value_deg": null,
    "status": "unavailable",
    "reason": "mag_quality_bad"
  }
}
```

---

## 8. 地磁気品質判定

### 8.1 目的

地磁気を使ってよいかを、ログごと・区間ごとに判定する。

### 8.2 計算する基本量

```python
mag_norm = sqrt(mx_ut**2 + my_ut**2 + mz_ut**2)
heading_raw = atan2(my_ut, mx_ut)
gyro_norm = sqrt(gx_dps**2 + gy_dps**2 + gz_dps**2)
acc_norm = sqrt(ax_mg**2 + ay_mg**2 + az_mg**2)
```

### 8.3 判定項目

```text
1. 更新判定
- mx/my/mz が全サンプル固定でないか
- 50 Hz相当で更新されているか

2. 範囲判定
- 各軸のrangeが小さすぎないか
- 異常に大きすぎないか

3. 磁場ノルム判定
- mag_norm が極端に跳んでいないか
- mag_norm が不自然に大きく変動していないか

4. 連続性判定
- heading_raw が不自然に飛ばないか
- 更新ごとの差分が大きすぎないか

5. 区間別判定
- 低速区間で安定しているか
- インパクト近傍だけ乱れているのか
- 全区間で乱れているのか
```

### 8.4 品質分類

```text
mag_quality = good:
    初期heading + 弱いyaw補正 + 方向系指標に使用可能

mag_quality = medium:
    初期headingのみ使用
    yaw補正は使わない、またはかなり弱くする

mag_quality = bad:
    地磁気は使わない
    IMU-onlyへ退避
```

---

## 9. 退避モード設計

### 9.1 Mode A: 9-axis mode

```text
条件:
- mag_quality が good
- acc_quality も十分
- インパクト近傍ではない

使用:
- gyro
- acc
- mag

目的:
- 初期姿勢
- heading補正
- yawドリフト抑制
- 方向系指標
```

### 9.2 Mode B: 6-axis mode

```text
条件:
- mag_quality が medium または bad
- accはある程度使える

使用:
- gyro
- acc

目的:
- 既存速度系指標
- roll/pitch寄りの姿勢補助
- インパクト検出
```

### 9.3 Mode C: gyro-dominant mode

```text
条件:
- 高速スイング中
- インパクト近傍
- acc外乱が大きい
- magが信用できない

使用:
- 主にgyro

目的:
- 角速度ピーク
- インパクト付近の角速度指標
- 回転モデルによる相対ヘッドスピード
```

---

## 10. 開発順序

### Step 0: 現状基盤の整理

#### 目的

現在できていることと、未実装のことを明確に分ける。

#### 現在できていること

```text
- BLE経由でスイングログを取得
- 加速度・ジャイロの時系列保存
- 地磁気3軸の保存
- 地磁気50 Hz、IMU 960 Hz相当の混在データ取得
- 基本的なスイング波形の確認
```

#### まだ整理すべきこと

```text
- 既存アルゴリズムの処理順序
- インパクト検出方法
- スイング開始検出方法
- ヘッドスピード算出式
- 各指標の単位・定義
- 9軸処理をどこに差し込むか
```

---

### Step 1: IMU-only baselineを固定する

#### 目的

9軸処理の比較対象を作る。

#### やること

```text
- 地磁気を一切使わない
- 加速度・ジャイロだけで既存指標を出す
- ログごとに結果を保存する
```

#### 完了条件

```text
- 同じログを何度処理しても同じ結果が出る
- 地磁気なしでも主要指標が出る
- 結果をCSVやJSONで比較できる
```

---

### Step 2: 地磁気品質判定を実装する

#### 目的

地磁気を使ってよいログかどうかを自動判定する。

#### やること

```text
- mag_normを計算
- heading_rawを計算
- fixed / update / norm / jump / range を判定
- mag_qualityを good / medium / bad に分類
```

#### 完了条件

```text
- 地磁気が使えるログをgood判定できる
- 固定値・異常値・更新不良をbad判定できる
- 判定結果がログに残る
```

---

### Step 3: 地磁気を可視化する

#### 目的

地磁気を計算結果にはまだ使わず、既存イベントとの関係を見る。

#### 可視化する値

```text
- gyro_norm
- acc_norm
- mx, my, mz
- mag_norm
- heading_raw
- t_start
- t_imp
```

#### 完了条件

```text
- 地磁気波形とスイングイベントを同時に確認できる
- 使えそうな区間・使わない方がよい区間を判断できる
```

---

### Step 4: 9軸姿勢推定を並列計算する

#### 目的

9軸姿勢推定を試すが、まだ既存指標には反映しない。

#### やること

```text
入力:
- gyro 960 Hz
- acc 960 Hz
- mag 50 Hz

出力:
- quaternion
- roll
- pitch
- yaw
```

#### 実装方針

```text
gyro:
    毎サンプル姿勢予測

acc:
    品質に応じて補正

mag:
    50 Hz更新タイミングのみ補正
    高速区間ではゲインを下げる
    インパクト近傍では使わない、または非常に弱くする
```

#### 完了条件

```text
- 9軸姿勢が計算できる
- 姿勢波形を可視化できる
- 既存指標には影響しない
```

---

### Step 5: 9軸 / 6軸 / gyro主体を比較する

#### 目的

9軸が本当に有効か確認する。

#### 比較パターン

```text
1. gyro-only
2. gyro + acc
3. gyro + acc + mag
4. gyro + acc + mag_quality_control
```

#### 見る項目

```text
- yawが滑らかか
- roll/pitchが破綻しないか
- インパクト近傍で姿勢が暴れないか
- 同じスイングで再現性があるか
- mag補正ONでドリフトが減るか
```

#### 完了条件

```text
- 9軸が有効な条件が分かる
- 9軸が悪化する条件も分かる
- fallback条件を決められる
```

---

### Step 6: 初期姿勢・初期heading補正に限定して使う

#### 目的

9軸情報を最もリスクの低い用途から正式利用する。

#### やること

```text
- 低速区間を検出
- その区間のaccから重力方向を見る
- その区間のmagから初期headingを見る
- 初期姿勢だけ9軸由来にする
```

#### 完了条件

```text
- 同じ構え方向で初期headingが揃う
- 構え方向を変えるとheadingも変わる
- 地磁気bad時はIMU-onlyへ退避できる
```

---

### Step 7: 方向系指標に展開する

#### 目的

9軸を速度ではなく、まず方向評価に使う。

#### 候補指標

```text
- impact時heading
- startからimpactまでのheading変化量
- swing direction index
- swing plane tendency
- heading再現性
```

#### 完了条件

```text
- 同じ動作で方向指標が近い
- 意図的に向きを変えると指標も変わる
- mag_qualityに応じて valid / degraded / unavailable を出せる
```

---

### Step 8: 速度系・姿勢補正への反映を検討する

#### 目的

9軸姿勢を速度推定や角速度成分分解に使うか検討する。

#### やること

```text
- センサ座標からバット座標への変換
- 角速度ベクトルの成分分解
- スイング面に対する角速度成分の抽出
- r_effモデルとの整合確認
```

#### 完了条件

```text
- 9軸利用で速度指標の再現性が上がる
- 外部基準がある場合、そちらに近づく
- 地磁気bad時も既存指標へ退避できる
```

---

### Step 9: 適応型9軸フュージョンとして統合する

#### 目的

9軸・6軸・gyro主体を自動切替する。

#### 最終構造

```text
mag_quality = good:
    9-axis mode

mag_quality = medium:
    6-axis + initial heading only

mag_quality = bad:
    IMU-only / gyro-dominant mode
```

#### 出力

```text
core_metrics:
    常に出す

direction_metrics:
    mag品質に応じて出す

fusion_status:
    9-axis / 6-axis / gyro-dominant

quality_flags:
    acc_quality
    gyro_quality
    mag_quality
```

#### 完了条件

```text
- 地磁気が良いときは9軸で処理
- 地磁気が悪いときは自動退避
- 既存の主要指標は常に出る
- 方向系指標は品質付きで出る
```

---

## 11. 実装フラグ案

開発中は必ずON/OFFできるようにする。

```python
USE_IMU_BASELINE = True
USE_MAG_QUALITY_CHECK = True
USE_MAG_VISUALIZATION = True

USE_9AXIS_PARALLEL = False
USE_INITIAL_HEADING_FROM_MAG = False
USE_MAG_YAW_CORRECTION = False
USE_DIRECTION_METRICS = False
USE_9AXIS_FOR_SPEED = False

ALLOW_IMU_ONLY_FALLBACK = True
```

初期状態では以下を推奨する。

```text
ON:
- USE_IMU_BASELINE
- USE_MAG_QUALITY_CHECK
- USE_MAG_VISUALIZATION
- ALLOW_IMU_ONLY_FALLBACK

OFF:
- USE_9AXIS_PARALLEL
- USE_INITIAL_HEADING_FROM_MAG
- USE_MAG_YAW_CORRECTION
- USE_DIRECTION_METRICS
- USE_9AXIS_FOR_SPEED
```

その後、1つずつONにして効果を確認する。

---

## 12. 出力データ構造案

```json
{
  "core_metrics": {
    "t_start": 0.321,
    "t_imp": 0.842,
    "omega_max": 1234.5,
    "omega_imp": 1102.3,
    "V_head": 32.1,
    "swing_time": 0.521,
    "status": "valid",
    "source": "imu_only_rotation_model"
  },
  "quality_flags": {
    "acc_quality": "valid",
    "gyro_quality": "valid",
    "mag_quality": "good"
  },
  "fusion_status": {
    "mode": "9-axis",
    "fallback_used": false
  },
  "direction_metrics": {
    "heading_at_impact": {
      "value_deg": 128.4,
      "status": "valid",
      "source": "mag_assist"
    },
    "heading_change_start_to_impact": {
      "value_deg": 42.7,
      "status": "valid",
      "source": "mag_assist"
    }
  }
}
```

---

## 13. すぐに着手する範囲

まず実装すべき範囲は、Step 1〜3である。

```text
今回の初期実装範囲:

1. IMU-onlyの既存指標を固定
2. mag_quality_scoreを追加
3. mx/my/mz, mag_norm, heading_rawを可視化
4. 既存指標にはまだ地磁気を使わない
```

この段階では、既存のスイング指標を変えない。

目的は、9軸処理を入れる前に、比較対象と診断基盤を整えることである。

---

## 14. やってはいけないこと

```text
NG 1:
9軸導入と同時にヘッドスピード算出を変更する

NG 2:
mag補正、acc補正、インパクト検出を同時に変更する

NG 3:
地磁気bad時の退避なしで9軸を本番化する

NG 4:
方向指標と速度指標を一気に増やす

NG 5:
地磁気由来の値に品質ステータスを付けずに出力する
```

---

## 15. 最終ゴール

最終的には以下を満たすことを目指す。

```text
基本機能:
    IMU-onlyで必ず成立する

理想機能:
    地磁気が良いときは9軸で姿勢・方向を高精度化する

安全機能:
    地磁気が悪いときは自動退避する

評価方針:
    既存指標を壊さず、9軸の効果を段階的に確認する
```

最終的なアルゴリズムの考え方は以下である。

```text
地磁気が良いとき:
    9軸でしっかり処理する

地磁気が微妙なとき:
    初期heading程度に限定して使う

地磁気が悪いとき:
    IMU-only / gyro-dominant に退避する

常に守ること:
    速度・タイミング系の基本指標は安定して出す
```

---

## 16. GitHub Copilotへの開発指示メモ

GitHub Copilotに実装支援させる場合は、以下の方針を守ること。

```text
1. 既存のIMU-only処理を壊さない
2. 地磁気はまず品質判定と可視化だけに使う
3. 9軸姿勢推定は並列計算として追加し、既存指標へ直接反映しない
4. 機能は必ずフラグでON/OFFできるようにする
5. 地磁気由来の指標には必ずstatusを付ける
6. 地磁気が悪い場合はIMU-onlyへfallbackする
7. 一度に複数の大きな処理を変更しない
8. 変更前後で同じログを使った比較ができるようにする
```

---

## 17. 推奨ファイル構成案

```text
swing_analysis/
    core/
        imu_baseline.py
        impact_detection.py
        swing_events.py
        head_speed.py

    mag/
        mag_quality.py
        mag_visualization.py
        heading.py

    fusion/
        fusion_6axis.py
        fusion_9axis.py
        adaptive_fusion.py

    metrics/
        core_metrics.py
        direction_metrics.py
        quality_flags.py

    tests/
        test_imu_baseline.py
        test_mag_quality.py
        test_fallback.py
        test_9axis_parallel.py
```

---

## 18. 直近の開発タスク案

### Task 1: mag_quality.py の作成

```text
入力:
- mx_ut
- my_ut
- mz_ut
- gyro_norm
- sampling info

出力:
- mag_norm
- heading_raw
- update_interval_samples
- mag_quality
- warning flags
```

### Task 2: 既存ログへの診断結果追加

```text
各ログに以下を付与:
- mag_quality
- mag_norm_mean
- mag_norm_std
- mag_update_interval
- mag_warning_flags
```

### Task 3: 可視化

```text
1つの図に以下を表示:
- gyro_norm
- acc_norm
- mag_norm
- heading_raw
- t_start
- t_imp
```

### Task 4: IMU-only baseline結果の固定保存

```text
保存する値:
- t_start
- t_imp
- omega_max
- omega_imp
- V_head
- swing_time
```

---

## 19. まとめ

この開発では、9軸処理を理想として検証する。ただし、地磁気に完全依存するのではなく、IMU-onlyで成立する基盤を維持する。

最初にやるべきことは、地磁気を使って結果を変えることではなく、以下である。

```text
1. IMU-only baselineを固定する
2. 地磁気品質判定を作る
3. 地磁気と既存イベントを重ね描きする
```

その後、9軸姿勢推定を並列に追加し、効果が確認できた部分から初期姿勢、方向系指標、最終的には適応型9軸フュージョンへ展開する。
