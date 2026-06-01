---
mode: ask
description: Refresh RTT validation for the current 960Hz firmware and summarize what is still unverified.
---

# Refresh 960Hz RTT validation

現行ファームウェアを書き込み、960 Hz 実装の起動ログとイベント挙動を再確認してください。既存の `sensor_diag_rtt*.txt` は履歴ログが混在しているため、そのまま根拠にしないでください。

手順:

1. 必要なら `build/build_info.yml` を基準に current build を再生成する。
2. `scripts/flash.ps1` を使う場合は `-FirmwarePath` を必ず明示する。
3. J-Link Commander では `si SWD` を使い、`interface SWD` は使わない。
4. `rttstart` が使えない環境では `rttread` だけでログを取れるか確認する。
5. 20 から 30 秒程度の RTT か BLE ログを取得し、起動時に `event sampling active: 960Hz` が出ているか確認する。
6. 取得したログが古い 800 Hz ログと混ざらないように、別ファイル名で保存する。

出力してほしい内容:

- 使用した firmware パス
- 取得したログファイル名
- `event sampling active: 960Hz` の有無
- トリガーや zero-read recovery に異常が見えるか
- ドキュメント更新が必要な点