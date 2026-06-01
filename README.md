# bat-sensor-dev

バットスイングセンサーの開発リポジトリ。ファームウェアとスイング解析アプリを統合管理する。

## 構成

| フォルダ | 概要 |
|----------|------|
| [firmware/](firmware/) | nRF52/nRF54L センサーファームウェア (Zephyr / nRF Connect SDK) |
| [swing-app/](swing-app/) | スイング解析 Web アプリ (Python / Streamlit) |

## 開発環境

### VS Code ワークスペース

`bat-sensor-dev.code-workspace` を開くと、両フォルダがマルチルートワークスペースとして読み込まれる。
各フォルダの `.github/` 配下にある Copilot Instructions・Skills・Prompts がそれぞれ独立して機能する。

### firmware

- nRF Connect SDK v3.0.2 / Toolchain v3.0.2
- 対象ボード: nRF52DK (nRF52832), nRF54L15DK
- 詳細: [firmware/README.md](firmware/README.md)

### swing-app

- Python 3.10+
- Streamlit ベースの BLE 接続・解析・可視化アプリ
- 詳細: [swing-app/README.md](swing-app/README.md)

## クイックスタート

```powershell
git clone https://github.com/EPD-bat-swing-sensor/bat-sensor-dev.git
cd bat-sensor-dev
code bat-sensor-dev.code-workspace
```

### swing-app の起動

```powershell
cd swing-app
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m streamlit run app.py
```

### firmware のビルド

VS Code の nRF Connect 拡張から Build Configuration を作成してビルド。
詳細は [firmware/README.md](firmware/README.md) を参照。
