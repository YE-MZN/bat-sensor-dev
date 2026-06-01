# HPF（ハイパスフィルタ）＋台形積分によるスイング強度指標 — 仕様書

## 概要

本仕様は、IMU 加速度データから「物理的に厳密な速度」ではなく、
イベント間で一貫して比較できる「スイング強度指標」を算出するための手順を定義する。
低周波（重力・オフセット）をハイパスフィルタで除去し、高周波（運動）成分を台形積分で速度指標に写像する。

> 注: 本指標はバット先端速度や完全な剛体並進速度を保証しない。強さ・加速の鋭さの比較指標として設計している。

---

## 1 入力仕様（前提）

| 項目 | 値 |
|---|---:|
| サンプリング周波数 | 960 Hz |
| イベント長 | 1.2 s |
| フレーム数 | 1152 |
| インパクト位置 | index = 960 (t = 1.0 s) |
| 加速度 | `ax_mg`, `ay_mg`, `az_mg` [mg] |

---

## 2 全体フロー

1. mg → m/s² に単位変換
2. 各軸にハイパスフィルタを適用（低周波除去）
3. 台形積分で速度ベクトルを生成
4. 速度ノルム |v(t)| を計算
5. インパクト前の評価区間で指標を抽出（`V_peak`, `V_mean`）

---

## 3 詳細仕様（数式）

### 3.1 単位変換

$$
a_x(i) = a_x^{mg}(i) \times \frac{9.81}{1000}
$$

同様に $a_y, a_z$。

### 3.2 ハイパスフィルタ（HPF）

- 適用: 各軸独立
- 推奨: 2次 Butterworth、カットオフ $f_c = 2\,\mathrm{Hz}$（許容 1–3 Hz）
- オフライン: `filtfilt`（ゼロ位相）を推奨。リアルタイムは因果 IIR を使用。

記号的には

$$
a^{hp}(i) = \mathrm{HPF}(a(i))
$$

### 3.3 台形積分（速度算出）

時間刻み: $\Delta t = 1/960$。

初期条件: $v(0) = (0,0,0)$。

更新式 (台形):

$$
v_x(i) = v_x(i-1) + \frac{a_x^{hp}(i-1) + a_x^{hp}(i)}{2} \Delta t
$$

同様に $v_y, v_z$。

### 3.4 速度スカラー

$$
|v(i)| = \sqrt{ v_x(i)^2 + v_y(i)^2 + v_z(i)^2 }
$$

---

## 4 評価区間と指標

### 4.1 評価区間

デフォルト: インパクト前 30–60 ms。

960 Hz, impact index 960 の場合、評価区間は概ね $i = 902\sim931$（丸め方式に依存）

### 4.2 指標

- 最大値指標（V_peak）:

$$
V_{\mathrm{peak}} = \max_{i \in \mathrm{評価区間}} |v(i)|
$$

- 平均指標（V_mean）:

$$
V_{\mathrm{mean}} = \frac{1}{N} \sum_{i \in \mathrm{評価区間}} |v(i)|
$$

単位は m/s（UI 表示では km/h に変換可: $\times 3.6$）。

---

## 5 出力仕様（関数戻り値）

`compute_hpf_velocity(raw, sample_rate_hz=960, hp_cutoff_hz=2.0, eval_start_ms_before_impact=60, eval_end_ms_before_impact=30, impact_idx=960)` は辞書を返す。

- `t`: 時刻配列（s）
- `dt`: 時間刻み（s）
- `v`: 速度ベクトル配列（N×3, m/s）
- `speed`: |v| の時系列（m/s）
- `V_peak_m_s`: 評価区間での最大値（m/s）
- `V_mean_m_s`: 評価区間での平均（m/s）
- `eval_range`: 使用した評価区間 (start, end)
- `eval_ms_before_impact`: 使用した時間窓 (start_ms, end_ms)
- `impact_idx`: 評価に使ったインパクトインデックス
- `hp_cutoff_hz`, `hp_order`: フィルタパラメータ
- `auto_rescaled`: 入力の自動スケール補正が行われたか（bool）
- `rescale_factor`: 適用された補正式（例 0.001）
- `raw_max_mg`: 本処理に使用した入力配列の最大絶対値（mg 相当）

---

## 6 実装ノート

- 実装ファイル: [analysis/hpf_velocity.py](analysis/hpf_velocity.py)
- 自動補正: 一部データで単位が µg 等になっているケースに対し、
  入力平均の重力推定が大きければ 1000 で割って再処理するヒューリスティックを実装。
- フィルタ: 環境に `scipy` がある場合は `butter` + `filtfilt` を使う。なければ簡易１次再帰 HPF を用いるフォールバックを搭載。

### 使い方例

```python
from analysis.hpf_velocity import compute_hpf_velocity

# raw は JSON から読み込んだ dict で ax_mg, ay_mg, az_mg を含む
res = compute_hpf_velocity(raw, sample_rate_hz=960,
                           hp_cutoff_hz=2.0,
                           eval_start_ms_before_impact=60,
                           eval_end_ms_before_impact=30,
                           impact_idx=960)

print('V_peak (m/s):', res['V_peak_m_s'])
print('V_peak (km/h):', res['V_peak_m_s'] * 3.6)
```

---

## 7 解釈上の注意

- この指標は「スイング強度」「加速の鋭さ」を比較するためのものであり、
  バット先端速度や厳密な並進速度を意味するものではない。
- パラメータ（$f_c$）を変えると値は変動するため、運用上は固定パラメータで統一運用すること。

---

## 8 パラメータ調整案

- 推奨初期値: $f_c = 2\,\mathrm{Hz}$, order=2, `filtfilt=True`（オフライン）
- 比較実験: $f_c = 1, 2, 3$ Hz を比較して安定な区間指標の再現性を確認する。

---

作成日時: 2026-04-08
