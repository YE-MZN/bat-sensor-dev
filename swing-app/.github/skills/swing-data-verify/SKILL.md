---
name: swing-data-verify
description: "スイング解析アルゴリズムの変更を実データで検証するワークフロー。tests/_verify.py や tools/validate_swing_data.py を使って動作確認する。Use when: verifying algorithm changes, checking phase detection output, checking orientation, validating swing metrics, running regression checks, confirming stationary detection against real swing JSON files."
argument-hint: "検証したい変更内容（例：静止判定の閾値変更）"
---

# スイングデータ検証ワークフロー

## いつ使うか

- `analysis/` のコードを変更した後に動作確認するとき
- phase_detection / orientation / swing_metrics の出力を数値で確認するとき
- 実データ（`data/swings/*.json`）で回帰チェックするとき

## データ場所

| 種類 | パス |
|------|------|
| 実スイングデータ（通常） | `data/swings/*.json` |
| ドキュメント用データ | `docs/data/swings/*.json` |

---

## 手順

### 1. 構文チェック

VSCode タスク **"PyCompile quick check"** を実行、またはターミナルで:

```powershell
python -m py_compile app.py components/phase_chart.py
```

### 2. 検証スクリプトを実行する

```powershell
python tests/_verify.py
```

確認される内容:
- `detect_swing_phase` → `stationary_idx` / `impact_idx`
- `compute_orientation` → `euler_delta_deg` / `g_norm`
- 各フェーズ代表点での ΔRoll / ΔPitch / ΔYaw

> **注意**: `tests/_verify.py` は先頭に `ROOT` path bootstrap があるので、プロジェクトルートから直接実行できる。

### 3. データ形式を検証する

```powershell
python tools/validate_swing_data.py
```

### 4. 実データで個別確認（必要な場合）

特定のスイングJSONを調べたいとき:

```python
import sys, json
sys.path.insert(0, ".")
from analysis.phase_detection import detect_swing_phase
from analysis.preprocess import preprocess_dataset

with open("data/swings/TARGET.json", encoding="utf-8") as f:
    ds = json.load(f)

raw  = ds["raw"]
meta = ds["meta"]
hz   = meta["hz_nominal"]

phase = detect_swing_phase(raw, hz)
print(f"stationary_idx: {phase['stationary_idx']}  ({phase['stationary_idx']/hz*1000:.0f} ms)")
print(f"impact_idx    : {phase['impact_idx']}")
```

---

## 期待値の目安

| 指標 | 正常範囲 |
|------|---------|
| `g_norm` | ≈ 1000 mg（重力1G） |
| `stationary_gyro_rms` | < 8.0 dps |
| `accel_dir_stability` | > 0.998 |
| `accel_norm_cv` | < 0.03 |

## 地磁気データの健全性確認

```python
import numpy as np

mx = np.array(raw["mx_ut"])
my = np.array(raw["my_ut"])
mz = np.array(raw["mz_ut"])

mag_norm = np.sqrt(mx**2 + my**2 + mz**2)
print(f"mag_norm range: {mag_norm.min():.1f} – {mag_norm.max():.1f} uT")
print(f"mx range: {mx.min():.1f} – {mx.max():.1f}")
# 全軸が ±800uT 固定 or 全サンプル同値 → 取得失敗とみなす
```

---

## Streamlit アプリで視覚確認する場合

`start_web.bat` を実行（自動再起動・ログ記録あり）:

```bat
start_web.bat
```

または VSCode タスク **"Premo Streamlit"** を使う。
