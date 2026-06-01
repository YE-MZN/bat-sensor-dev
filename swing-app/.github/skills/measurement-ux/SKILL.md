---
name: measurement-ux
description: "Premoの計測UX仕様を参照するスキル。計測フロー、データフロー、UX原則、アルゴリズムへの暗黙の制約を確認する。Use when: designing UI features, understanding data acquisition flow, checking UX constraints on algorithm design, understanding what triggers data recording, understanding user expectations for feedback."
argument-hint: "確認したいUX要件を指定（例：計測フロー、データトリガー条件、フィードバックの要件）"
---

# 計測UX参照スキル

## いつ使うか

- UIやアプリ機能を設計するとき
- アルゴリズムの入出力仕様を決めるとき（処理時間制約、入力データ前提等）
- データフローや通信仕様を確認したいとき
- 「ユーザーは何をするのか」を前提として確認したいとき

## UX仕様ドキュメント

**詳細**: [docs/measurement_ux.md](../../docs/measurement_ux.md)

## 計測フローの要約

```text
1. BLE接続 + バット装着（準備）
2. スイング → インパクト → FWが自動送信（操作不要）
3. 端末で結果確認
4. 2→3 を繰り返す
```

## 核心原則

- **計測操作ゼロ**: スイングするだけ。録画ボタン等は存在しない
- **フィードバック**: 打撃後に結果表示（速度はできる範囲で追求）
- **繰り返し可能**: セッション中に何度でもスイング→確認のサイクルを回せる

## アルゴリズムへの暗黙の制約

1. インパクトは必ずデータ内に存在する（FWトリガー）
2. データ先頭付近に静止区間がある（構えの姿勢）
3. 1回の送信 = 1スイング
4. フィードバック速度はできる範囲で追求（厳密な時間制約はない）
5. ユーザーはスイング間の比較を期待する

## データ記録仕様

- トリガー: インパクト（FW自動検出）
- 記録長: ~2,000ms（インパクト前1,800ms + 後200ms）
- IMU: 960Hz / 地磁気: 50Hz
- 送信: BLE、自動
