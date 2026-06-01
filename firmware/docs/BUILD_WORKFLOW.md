# Build Workflow Notes

## Purpose

この文書は、このリポジトリで確認済みのビルド再現手順と、Windows / PowerShell / J-Link 周りの癖をまとめたものです。センサ前提は `docs/SENSOR_ALGORITHM_ASSUMPTIONS.md` を参照してください。

## Source Of Truth

- 初回は VS Code の `APPLICATIONS` タブから build configuration を作ります。
- `build/build_info.yml` に記録された `west.command` を、この repo の再現用ビルドコマンドの正本として扱います。
- Zephyr sysbuild なので、VS Code 側で configure や target 列挙に失敗しても、まずは `build/build_info.yml` のコマンドで再現できるかを確認してください。

## Known-Good Windows Build

以下は nRF54L15 の現行ビルドを Windows PowerShell で再現するときの手順です。

```powershell
$env:PATH = 'C:\ncs\toolchains\0b393f9e1b\opt\bin;' + $env:PATH
$env:WEST_TOPDIR = 'C:\ncs\v3.0.2'
$env:ZEPHYR_BASE = 'C:\ncs\v3.0.2\zephyr'
Set-Location d:\premo\premo-sensor-firm
& 'C:\ncs\toolchains\0b393f9e1b\opt\bin\python.exe' -m west build `
  --build-dir d:/premo/premo-sensor-firm/build `
  . `
  --pristine `
  --board nrf54l15dk/nrf54l15/cpuapp `
  -- `
  '-DCONFIG_DEBUG_THREAD_INFO=y' `
  '-DCONF_FILE=prj.conf' `
  '-DEXTRA_CONF_FILE=boards/nrf54l15dk_nrf54l15_cpuapp.conf'
```

期待結果:

- `build/merged.hex` が生成される
- app 側の成果物が `build/premo-sensor-firm/zephyr/` 以下に出る

## PowerShell Quirks

- `.conf` を含む `-D` 引数は、PowerShell で個別にクォートしてください。
- たとえば `-DCONF_FILE=prj.conf` を未クォートのまま渡すと、`prj` と `.conf` に分割されて CMake 側で壊れることがあります。
- `west` を直接呼ぶより、toolchain 付属の `python.exe -m west` を使う方が依存解決で詰まりにくいです。
- 実行前に `WEST_TOPDIR` と `ZEPHYR_BASE` を明示しておくと、NCS モジュール解決で迷いにくくなります。

## Known Tooling Limitations

- この repo の nRF54L15 向け sysbuild は、CMake Tools からは configure 失敗や build target 未列挙になることがあります。
- この場合でも west build が通るなら、まずは west 側の結果を優先して切り分けてください。
- `GetDiagnostics_CMakeTools` が空でも、単に CMake Tools 側が sysbuild を正しく掴めていないだけのことがあります。

## Flash And RTT Notes

- `scripts/flash.ps1` の既定 `-FirmwarePath` は別プロジェクトの成果物を向いています。使うときは必ず `-FirmwarePath` を明示してください。
- J-Link Commander v9.28 では `interface SWD` ではなく `si SWD` を使います。
- 同環境では `rttstart` が使えないことがあります。`rttread` だけで取得できるかを先に確認してください。
- RTT Viewer や Logger が開いていると `nrfutil device program` が probe 接続失敗になることがあります。

## Runtime Log Hygiene

- `sensor_diag_rtt*.txt` には複数世代のログが混在しています。
- 少なくとも `sensor_diag_rtt_after_cmdfix.txt` は 800 Hz 時代の起動ログを含んでいるため、960 Hz 実装の検証根拠としては使えません。
- 960 Hz 変更後の確認では、現行 build を書き込んだ直後に 20 から 30 秒程度の RTT か BLE ログを取り、`event sampling active: 960Hz` を含むことを確認してください。

## Suggested Validation Flow

1. `build/build_info.yml` のコマンドで pristine build を通す
2. 必要なら `scripts/flash.ps1` に `-FirmwarePath` を明示して書き込む
3. RTT か BLE で起動ログを再取得し、`event sampling active: 960Hz` を確認する
4. しきい値や窓長を触った場合は、`docs/SENSOR_ALGORITHM_ASSUMPTIONS.md` と `README.md` を同時に更新する