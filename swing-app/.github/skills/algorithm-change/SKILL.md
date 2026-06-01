---
name: algorithm-change
description: "スイング解析アルゴリズムを変更・追加するワークフロー。analysis/ 以下のファイルを変更する際に使う。地磁気補助型IMU解析の3層アーキテクチャに従い既存指標を壊さないための手順。Use when: adding analysis features, modifying swing detection, changing orientation computation, implementing magnetometer quality judgment, modifying phase detection, velocity estimation."
argument-hint: "変更内容を説明してください（例：地磁気品質判定の追加）"
---

# アルゴリズム変更ワークフロー

## いつ使うか

- `analysis/` 以下のファイルを新規作成・変更するとき
- スイングフェーズ検出、姿勢推定、速度算出、地磁気処理を修正するとき
- 新しい解析指標を追加するとき

## 前提：3層アーキテクチャ

```text
Layer 1: Core Algorithm    (IMU-only、常に成立)
Layer 2: Mag Assist        (地磁気が良好な場合のみ補正)
Layer 3: Mag Derived       (地磁気品質 good のみ追加指標)
```

詳細は [開発方針ドキュメント](../../docs/mag_assisted_imu_swing_algorithm_development_policy.md) を参照。

---

## 手順

### 1. 変更レイヤーを特定する

| 対象ファイル・内容 | レイヤー |
|---|---|
| `phase_detection.py`, `orientation.py`, `velocity.py`, `swing_metrics.py` | Layer 1 |
| 地磁気補正・初期heading・yawドリフト抑制 | Layer 2 |
| heading_at_impact, swing_direction など方向系指標 | Layer 3 |

### 2. 大原則を守る

- **一度に1つの変更のみ**（phase + velocity + orientation を同時に変えない）
- **Layer 1 の既存指標は常に出力**（t_start, t_imp, V_head, omega_max, swing_time など）
- **Layer 3 の指標には品質ステータスを付ける**：

```python
{
    "heading_at_impact": {
        "value_deg": float | None,
        "status": "valid" | "medium" | "bad" | "unavailable",
        "source": "mag_assist" | "imu_only",
    }
}
```

### 3. 既存インターフェースを維持する

`app.py` が呼び出す関数シグネチャを変えない。新しい引数を追加する場合はキーワード引数＋デフォルト値で後方互換を保つ。

### 4. 地磁気データの扱い注意事項

- `mx_ut / my_ut / mz_ut` が全サンプル固定、または全軸が ±800uT 固定の場合 → 取得失敗として扱う
- 960 Hz / 50 Hz ≈ 19サンプルごとに地磁気が更新される（階段状の波形は正常仕様）
- スイング中・インパクト近傍では地磁気補正を使わないか極めて弱くする

### 5. ビルドチェックを実行する

VSCode タスク **"PyCompile quick check"** を実行、またはターミナルで:

```powershell
python -m py_compile app.py components/phase_chart.py
```

エラーがゼロであることを確認する。

### 6. 実データで検証する

`swing-data-verify` スキルを使って実スイングデータで動作確認する。

---

## レガシー6軸アルゴリズムの参照

新しいアルゴリズムを設計・実装する際は、レガシー実装（swing.c）の処理手順を確認すること。
6軸IMUの限界内で実用精度を達成した工夫（L行列重力整合、M行列再積分、サチュレーション補間等）は、9軸化後も参考になる。

- 詳細仕様: [docs/legacy_6axis_algorithm.md](../../docs/legacy_6axis_algorithm.md)
- スキル: `legacy-algorithm-reference`

---

## アーキテクチャ参考

```text
analysis/
  phase_detection.py   ← スイングフェーズ検出（Layer 1）
  orientation.py       ← 姿勢推定・重力除去（Layer 1）
  velocity.py          ← 速度・変位積分（Layer 1）
  swing_metrics.py     ← 各種指標算出（Layer 1）
  hpf_velocity.py      ← HPF速度推定（Layer 1）
  preprocess.py        ← データ前処理
  basic_metrics.py     ← 基本指標
  accel_source.py      ← 加速度ソース切替
```
