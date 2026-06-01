# Premo Sensor Firmware Copilot Instructions

## Build And Tooling

- nRF54L15 の build 再現は、まず `build/build_info.yml` の `west.command` を確認してから進める。
- Windows PowerShell で CMake の `-D` 引数を渡すときは、`.conf` を含む値を個別にクォートする。
- `west` 単体より、toolchain 付属の `python.exe -m west` を優先する。
- `CMake Tools` が sysbuild を configure できない場合があるので、manual west build が通るかを先に確認する。

## Active Sensor Path

- 現行のイベント出力パスは H3LIS331DL ではなく LSM6DSV ベースの IMU を前提にする。
- H3LIS331DL と MMC5983 のコードは残っているが、現在の BLE イベント出力では主経路ではない。
- センサやイベント仕様を触ったら `README.md` と `docs/SENSOR_ALGORITHM_ASSUMPTIONS.md` を一緒に見直す。

## Runtime Validation

- `sensor_diag_rtt*.txt` は履歴ログが混在しているので、最新実装の根拠に使う前に採取条件を確認する。
- 960 Hz 実装の妥当性確認では、起動ログに `event sampling active: 960Hz` が出ることを優先的に確認する。
- `scripts/flash.ps1` を使う場合は `-FirmwarePath` を必ず明示する。