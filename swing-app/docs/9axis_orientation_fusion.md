# 9軸姿勢フュージョン — SLERP Yaw 補正方式

## 1. 概要

既存の6軸（gyro + acc）姿勢推定に、地磁気を用いた yaw ドリフト補正を追加する。
これは開発方針 Step 4「9軸姿勢推定を並列計算する」に対応する実装である。

**重要**: 既存指標（V_head, swing_time 等）には一切影響しない。並列で計算し比較するためのもの。

---

## 2. 設計思想

### 2.1 なぜ SLERP 補正を最初に選ぶか

| 方式 | 長所 | 短所 |
|---|---|---|
| Madgwick | 実績多い、βひとつで調整 | 加速度外乱に弱い、ブラックボックス感 |
| SLERP Yaw補正 | 明確、最小コード、既存への追加が小さい | yawしか直せない |
| Mahony | バイアス推定あり | やや複雑 |

「地磁気がyawにどう効くか」を最小コードで確認してからMadgwickに進むのが安全。

### 2.2 処理フロー

```text
入力:
  - gyro (960 Hz): gx_dps, gy_dps, gz_dps
  - acc  (960 Hz): ax_mg, ay_mg, az_mg
  - mag  ( 50 Hz): mx_ut, my_ut, mz_ut
  - mag_quality: "good" | "medium" | "bad"

処理:
  1. 既存 orientation.py と同じ: 静止区間で重力→初期 R0 (roll/pitch)
  2. 地磁気から初期 heading を計算 → R0 の yaw を設定
  3. ジャイロ積分で姿勢を更新（毎サンプル）
  4. 地磁気更新タイミング（~50Hz）のみ:
     - gyro_norm < threshold なら yaw を heading_raw に向けて SLERP 補正
     - gyro_norm が大きい（スイング中）なら補正ゲインを 0 にする

出力:
  - quaternion 時系列 (n, 4)
  - euler_deg_9axis (n, 3): roll/pitch/yaw
  - yaw_correction_applied: bool[]  (どのサンプルで補正が効いたか)
```

### 2.3 ゲイン制御

```python
# 地磁気更新点のみ補正を適用
if is_mag_update_point(t):
    gyro_norm_dps = sqrt(gx² + gy² + gz²)
    
    if mag_quality == "bad":
        gain = 0.0          # 地磁気不使用
    elif gyro_norm_dps > 100:
        gain = 0.0          # スイング中は補正しない
    elif gyro_norm_dps > 30:
        gain = 0.02         # 中速区間: 弱い補正
    else:
        gain = 0.1          # 低速区間: 通常の補正

    yaw_corrected = slerp(yaw_current, yaw_mag, gain)
```

---

## 3. 初期 heading の計算

静止区間の地磁気から heading を求める。

```python
# 静止区間（init_window）の地磁気平均
mx_mean = mean(mx[init_s0:init_s1])
my_mean = mean(my[init_s0:init_s1])

heading_init = atan2(my_mean, mx_mean)  # rad
```

注意: これは「センサ座標系での heading」であり、tilt compensation はまだ行わない。
将来的には加速度による傾き補正（tilt-compensated heading）に拡張する。

---

## 4. SLERP 補正の詳細

quaternion の yaw 成分のみを修正する方法:

```python
def apply_yaw_correction(q_current, heading_mag, gain):
    """
    q_current: 現在の姿勢 quaternion [w, x, y, z]
    heading_mag: 地磁気から求めた heading (rad)
    gain: 補正ゲイン (0.0 ~ 1.0)
    """
    # 現在のyawを抽出
    _, _, yaw_current = euler_from_quat(q_current)
    
    # yaw差分
    yaw_error = wrap_angle(heading_mag - yaw_current)
    
    # 補正量
    yaw_correction = gain * yaw_error
    
    # yaw軸まわりの微小回転 quaternion
    q_correction = quat_from_axis_angle([0, 0, 1], yaw_correction)
    
    # 補正適用（左乗: グローバル座標系での回転）
    q_corrected = quat_mul(q_correction, q_current)
    
    return quat_normalize(q_corrected)
```

---

## 5. 層の位置づけ

```text
Layer 1: orientation.py（既存）
    → 変更なし。常に動作する。

Layer 2: orientation_9axis.py（新規）
    → 地磁気品質が good/medium のとき並列で計算
    → mag_quality == "bad" のときは Layer 1 の結果をそのまま返す
```

---

## 6. 検証項目

- [ ] good データで yaw ドリフトが抑制されるか
- [ ] bad データで既存と同一結果が出るか（退避動作）
- [ ] スイング中（gyro_norm 高い区間）で補正が効かないか
- [ ] 静止区間の初期 heading が安定するか
- [ ] 既存指標（V_head等）に影響がないか

---

## 7. 将来の拡張パス

```text
Step 4 (現在): SLERP Yaw 補正で効果確認
Step 5:        Madgwick フィルタへ移行（roll/pitch も含む完全な9軸）
Step 6:        初期 heading 補正を正式利用
Step 7:        方向系指標（heading_at_impact 等）を出力
```
