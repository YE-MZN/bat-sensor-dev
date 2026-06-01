---
name: legacy-algorithm-reference
description: "レガシー6軸IMUスイング解析アルゴリズム（swing.c）の参照・比較用スキル。新アルゴリズムの設計・検証時にレガシー実装の処理手順や工夫を確認する。Use when: comparing with legacy algorithm, understanding swing.c behavior, checking how legacy handles saturation, gravity alignment, drift mitigation, referencing 6-axis baseline for 9-axis development."
argument-hint: "確認したい処理ステップや比較対象を指定（例：重力整合の方法、速度積分の手順）"
---

# レガシー6軸アルゴリズム参照スキル

## いつ使うか

- 新しいアルゴリズム（6軸改善 or 9軸フュージョン）を設計・実装する際に、既存実装の手法を確認したいとき
- swing.c の処理手順を参照し、Python実装との差異を確認したいとき
- サチュレーション対応、重力整合、ドリフト軽減等の具体手法を確認したいとき
- 9軸化の際に「6軸でどこまでできるか」のベースラインを把握したいとき

## レガシーアルゴリズムのドキュメント

**詳細仕様**: [docs/legacy_6axis_algorithm.md](../../docs/legacy_6axis_algorithm.md)

このドキュメントには以下が含まれる：
- 全処理ステップ（1〜21）の詳細な数式・疑似コード
- フェーズ検出ロジック
- サチュレーション対応（2次近似補間）
- Rodrigues公式による姿勢積分（左乗・グローバル軸）
- 方向余弦行列 L による重力整合
- M行列による飛球方向整合→再積分
- 各指標の算出式
- 素振り解析
- Python移植との対応表

## レガシーソースファイル

元のC実装: `swing.c`（SwingTracer製品版）

> **注意**: swing.c 自体は本リポジトリには含まれない。ドキュメントに詳細が記載されている。

## 6軸レガシーの主要な工夫

新アルゴリズム開発時に参考にすべき点：

| 手法 | 効果 | 9軸でも有効か |
|---|---|---|
| L行列による事後重力整合 | 重力漏れ最小化 | 有効（初期姿勢精度で改善可能） |
| 実測ノルムでの重力除去 | 校正誤差に頑健 | 有効 |
| M行列→再積分 | yaw不定を事後解消 | 9軸では不要になる可能性あり |
| Z軸サチュレーション2次補間 | 高速スイング対応 | そのまま有効 |
| 素振り: ω×r 直接計算 | 並進不要で精度良好 | そのまま有効 |
| 変位微分でヘッド速度 | DC成分除去効果 | そのまま有効 |

## 利用手順

### 1. レガシー処理を確認する

```text
docs/legacy_6axis_algorithm.md の該当セクションを読む
```

### 2. 対応するPython実装を確認する

| レガシー処理 | Python版 |
|---|---|
| フェーズ検出 | `analysis/phase_detection.py` |
| 姿勢積分 (Rodrigues + L) | `analysis/orientation.py` (mode="swing_c") |
| 速度・変位積分 | `analysis/velocity.py` |
| 指標算出 | `analysis/swing_metrics.py` |

### 3. 差異・改善点を整理する

新しい実装がレガシーに対して：
- 同等の精度を維持しているか
- どの部分を改善しているか
- レガシーの工夫で取り入れるべきものはないか

を確認する。

## 注意事項

- レガシーは **6軸限定** のアルゴリズムである。9軸データがある場合の挙動は定義されていない
- サンプリングレートは **1000 Hz**（現在のPremoは960 Hz）。レート依存の定数に注意
- レガシーのインパクト検出は高G + 角速度の急変に基づく。現在のPremoはファームウェアトリガーに依存
- 素振り解析（`baa_analysis_practiceswing`）は未移植。回転支配の近似 `V ≈ ω×r` は有用な参考実装
