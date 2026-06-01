# Premo Sensor Soft

Premo デバイスへ直接 BLE 接続し、スイングデータの取得・保存・再読込・解析・可視化を 1 つで完結させる Streamlit アプリです。

## 機能

- Premo デバイスを BLE スキャンして接続
- スイングデータをリアルタイム受信・JSON 保存
- 9軸 IMU データの可視化（加速度・角速度・地磁気）
- スイングフェーズ検出・速度推定
- 9軸姿勢フュージョン（6軸 + 地磁気補正）
- 3D アニメーション出力

## 前提

- Windows 上で BLE (Bluetooth Low Energy) が利用できること
- Premo デバイスの電源が入り、広告または接続待機状態であること
- Python 3.10+

## セットアップ

```powershell
git clone https://github.com/YE-MZN/premo-sensor-soft.git
cd premo-sensor-soft
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## 起動

```powershell
python -m streamlit run app.py
```

または `start_web.bat` をダブルクリック。

## VS Code から起動

- 実行とデバッグから `Premo Streamlit` を選んで F5
- ターミナルからなら `Premo Streamlit` タスクを実行

## 使い方

1. サイドバーで `Scan BLE Devices` を押す
2. 対象デバイスを選んで `Connect`
3. 実際にスイングする
4. `Fetch Latest Swing` で最新受信データを読み込む
5. 必要なら `Save Live Dataset` で保存する

## プロジェクト構成

```
app.py              # Streamlit メインアプリ
analysis/           # 解析アルゴリズム（前処理・フェーズ検出・速度推定・姿勢推定）
components/         # UI コンポーネント（チャート）
services/           # BLE通信・ストレージ・エクスポート
tests/              # 検証スクリプト
tools/              # データ検証ツール
docs/               # アルゴリズム設計ドキュメント
assets/             # アイコン等リソース
data/               # スイングデータ保存先（.gitignore 対象）
```

## データ保存先

- `data/swings/*.json`（git 管理外）

## 現行センサ前提（受信側）

- IMU: LSM6DSV
- サンプリング周波数: 960 Hz
- 記録ウィンドウ: 1920 サンプル (2.0 秒)

## ライセンス

Proprietary - MIZUNO Corporation
- 1イベントの長さ: 1.2 秒（1000 ms pre-impact + 200 ms post-impact）
- 1イベントのフレーム数: 1152
- BLE ヘッダの `accel_ug_per_lsb` は現行で `488`（受信側はこの値を優先して単位換算）
- 現行イベントでは `mag_x/y/z` は 0 の場合がある（解析は accel/gyro 主体）

## v1 の範囲

- 最新スイング取得
- JSON 保存 / 再読込
- Acc / Gyro / Mag の 3 パネル表示
- 移動平均、オフセット補正、軸反転
- 基本メトリクス表示