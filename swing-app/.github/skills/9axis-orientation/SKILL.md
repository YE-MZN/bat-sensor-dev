---
name: 9axis-orientation
description: "9軸姿勢フュージョン（SLERP Yaw補正 → Madgwick）の実装・修正・検証ワークフロー。analysis/orientation_9axis.py を変更する際に使う。Use when: implementing 9-axis orientation fusion, modifying yaw correction, adjusting SLERP gain, comparing 6-axis vs 9-axis, debugging heading drift, tuning mag correction gain, extending to Madgwick filter."
argument-hint: "変更内容を説明してください（例：SLERPゲインの調整、Madgwickへの移行）"
---

# 9軸姿勢フュージョン スキル

## いつ使うか

- `analysis/orientation_9axis.py` を作成・変更するとき
- yaw ドリフト補正のゲイン調整
- 6軸 vs 9軸の比較検証
- Madgwick フィルタへの移行
- heading 補正の初期化ロジック変更

## 前提

- **Layer 2** の機能（地磁気が良好な場合のみ動作）
- **既存の `orientation.py`（Layer 1）には手を触れない**
- `mag_quality.py` の判定結果に依存する
- 詳細は [9axis_orientation_fusion.md](../../docs/9axis_orientation_fusion.md) を参照

---

## 設計原則

### 1. 退避動作

```text
mag_quality == "bad"  → 6軸結果をそのまま返す（何もしない）
mag_quality == "medium" → 初期headingのみ使用、スイング中は補正なし
mag_quality == "good" → 初期heading + 低速区間でyaw補正
```

### 2. スイング中は補正しない

```text
gyro_norm > 100 dps → gain = 0（スイング中）
gyro_norm > 30 dps  → gain = 0.02（中速区間）
gyro_norm < 30 dps  → gain = 0.1（低速区間）
```

### 3. 地磁気更新点のみで補正

50Hz（~19サンプルごと）の実更新タイミングでのみyaw補正を適用する。
保持されている（ホールドされた）データで補正してはいけない。

---

## 手順

### 1. 変更する前にベースライン確認

```powershell
python tests/_verify.py --file data/swings/20260526_173951.json
```

既存指標（V_head等）の値を記録する。

### 2. 実装・修正

- `analysis/orientation_9axis.py` を編集
- キーワード引数 + デフォルト値で後方互換を保つ
- `mag_quality` の結果を入力として受け取る

### 3. ビルドチェック

```powershell
python -m py_compile analysis/orientation_9axis.py
python -m py_compile app.py
```

### 4. 既存指標が変わっていないことを確認

```powershell
python tests/_verify.py --file data/swings/20260526_173951.json
```

Layer 1 の出力が変わっていないことを確認する。

### 5. 9軸結果を可視化で確認

- euler_deg_9axis の yaw が heading_raw と近い値を示すか
- スイング中は yaw 補正が効いていないか
- good / bad データで退避が正しいか

---

## ファイル構成

```text
analysis/
  orientation.py          ← Layer 1（触らない）
  orientation_9axis.py    ← Layer 2（本スキルの対象）
  mag_quality.py          ← 品質判定（入力として使う）

docs/
  9axis_orientation_fusion.md  ← アルゴリズム詳細
```

---

## 検証チェックリスト

- [ ] `mag_quality == "bad"` で既存と完全一致する出力
- [ ] `mag_quality == "good"` で yaw ドリフトが抑制される
- [ ] スイング中（gyro_norm > 100 dps）に補正が効いていない
- [ ] 初期 heading が地磁気から設定される
- [ ] 既存指標（V_head, swing_time 等）に影響なし

---

## 将来の拡張

```text
現在:   SLERP Yaw 補正（yaw のみ、最小実装）
次:     Madgwick フィルタ（roll/pitch/yaw 全軸）
その次: tilt-compensated heading + heading_at_impact 指標
```
