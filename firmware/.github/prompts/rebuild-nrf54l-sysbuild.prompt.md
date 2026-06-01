---
mode: ask
description: Reproduce the known-good nRF54L15 sysbuild on Windows and explain only the actionable deltas.
---

# Rebuild nRF54L15 sysbuild

この repo の nRF54L15 向け sysbuild を Windows 上で再現し、失敗時は原因を最短で切り分けてください。

要件:

1. 最初に `build/build_info.yml` を読み、そこに記録された `west.command` を正本として扱う。
2. VS Code の CMake Tools が configure や target 列挙に失敗しても、それだけで build failure と断定しない。
3. Windows PowerShell では `.conf` を含む `-D` 引数を個別にクォートする。
4. `west` ではなく toolchain 付属の `python.exe -m west` を優先して使う。
5. 実行前に `PATH`, `WEST_TOPDIR`, `ZEPHYR_BASE` を必要に応じて設定する。

出力してほしい内容:

- 実際に使った build コマンド
- build 成否
- `merged.hex` の生成有無
- 新規の warning / error だけ
- CMake Tools 側の失敗が単なる sysbuild 制約か、実際の設定不整合か

補足:

- 既知の repo 固有事情は `.github/copilot-instructions.md` と `docs/BUILD_WORKFLOW.md` にある。
- センサ仕様を説明するときは H3LIS331DL ではなく、現行の IMU / LSM6DSV パスを前提にする。