# ミズノ MA-Q nRF52/nRF54L ファームウェア

-   SDK: nRF Connect SDK v3.0.2
-   Toolchain: nRF Connect Toolchain v3.0.2

## ビルド方法

ビルド環境の構築は以下を参照してください。

-   [nRF52 OTA 開発](https://premo-inc.atlassian.net/wiki/spaces/TD/pages/373784579/nRF52+OTA)
    -   前提
    -   準備

### Build Configurations の作成

VSCode でこのフォルダを指定して開いたのち、
「APPLICATIONS」のタブから「Add build configuration」を選択し Build Configuration を作成。

#### nRF52 の場合

以下の設定にしてください。

![build-configurations](./files/images/build-configurations.png)

#### nRF54L の場合

以下の設定にしてください。

![build-configurations-nrf54l15](./files/images/build-configurations-nrf54l15.png)

-   "Extra devicetree overlay" は自動で読み込まれるため指定不要です。
-   `Generate and Build` ボタンを押した後に作成される `build/build_info.yml` に `--board nrf54l15dk/nrf54l15/cpuapp` が含まれていれば OK。

### ビルドの実施

上記の画面で設定したら、そのフォームの一番下の「Generate and Build」をクリックするとビルドが実施される。

2 回目以降のビルドは「ACTIONS」タブの「Build」から行う。

VS Code 上の CMake Tools で sysbuild の構成や target 列挙がうまくいかない場合があります。手動で west build を再現する場合の手順と PowerShell 固有の注意点は [docs/BUILD_WORKFLOW.md](docs/BUILD_WORKFLOW.md) を参照してください。Copilot から同じ手順を呼び出す場合は [.github/prompts/rebuild-nrf54l-sysbuild.prompt.md](.github/prompts/rebuild-nrf54l-sysbuild.prompt.md) と [.github/prompts/refresh-960hz-rtt-validation.prompt.md](.github/prompts/refresh-960hz-rtt-validation.prompt.md) を使えます。

### プロダクション向けのビルドを行う場合の変更点

以下の変更を行った上でビルドをしてください。

-   `prj.conf` の `CONFIG_BT_DEVICE_NAME` は、Production のものを残し、Development のものをコメントアウトします。
-   `gpio_pins.h` の `GPIO_PINS_PROD` を以下のように有効化します。

```c
// #define GPIO_PINS_PROD
↓
#define GPIO_PINS_PROD
```

### メモリ使用について

センサーデータは静的バッファ（BSS）に保存しています。イベントウィンドウを変更する場合は以下を修正してください。

-   `src/ble.h` の `EVENT_PRE_TRIGGER_MS` / `EVENT_POST_TRIGGER_MS` を変更すると、リングバッファ・送信バッファ両方のサイズが自動で変わります。
-   `prj.conf` の `CONFIG_HEAP_MEM_POOL_SIZE` は BLE スタック等の動的領域用です（現在 64 KB）。

現在のメモリ使用状況（`arm-zephyr-eabi-size` 実測値、nRF54L15）:

```text
text (Flash) : 259,268 B
data         :   5,588 B
bss  (SRAM)  : 175,271 B   ← リング+送信バッファ 2×34,560 B を含む
合計 SRAM    : 180,859 B / 192,512 B (188 KB)  残り約 11 KB
```

イベントウィンドウを変更する場合の目安:

-   1 秒増やすたびに SRAM が約 34.5 KB 増加します（ring + send バッファ各 960×18 B）。
-   現在の残り余裕（約 11 KB）では追加拡張は困難です。縮小方向は問題ありません。

## マイコンへの書き込み

-   nRF52 DK とマイコンを SWD で接続
-   VSCode の画面で ACTIONS タブの Flash ボタンまたは Erase and Flash to Board をクリック

### RTTを使わない書き込み確認（LED）

RTTを開かなくても、LEDパターンで起動状態を確認できます。

注記:

-   起動/待機確認は `LED2` と `LED3` を使用します。
-   リセット直後に「LED2/LED3 2秒点灯 → 2秒消灯」の確認シーケンスが1回入ります（アプリ起動確認用）。

-   起動中: 1秒で1回点滅（500ms ON / 500ms OFF）
-   起動成功（BLEアドバタイズ開始、接続可能状態）: 1秒で1回点滅（500ms ON / 500ms OFF）
-   BLE接続中: 点灯固定
-   起動失敗: エラーコード点滅（1秒で1回、3サイクル）後に2秒休止

エラーコード（点滅回数）は以下です。

-   1回: BLE初期化失敗（`nus_setup`）
-   2回: SPI初期化失敗（`spi_setup`）
-   3回: 加速度センサ初期化失敗（`h3lis331dl_setup`）
-   4回: ジャイロ初期化失敗（`iam20380_setup`）
-   5回: 地磁気センサ初期化失敗（`mmc5983_setup`）

詳細は以下を参考にしてください。

-   [ファーム書き込み・書き換え手順](https://premo-inc.atlassian.net/wiki/spaces/TD/pages/413859841)

### nRF54L の場合

-   マイコンを SWD で接続する方法は [nRF54L15 DK 外部機器デバッグ・プログラム](https://premo-inc.atlassian.net/wiki/spaces/TD/pages/515211265/nRF54L15+DK) を参照

### Raytac AN54L15V-DB

nRF54L15-DKを使った書き込みが可能。次のように配線する

-   nRF54L15-DKのDEBUG OUTとRaytacの2x5(1.27mm pitch)ピンヘッダをIDCケーブルで接続
-   nRF54L15-DKのVDD SWD0にVDD:IOから電源を供給する。ここで設定した電圧がRaytacの電源電圧となる

SWD、電源の配線は以下のようになる（Raytac側のケーブル向きに注意）
  
![raytac-connection](./files/images/raytac-connection.png)

書き込み方法についてはこれまでと同様。

## BLE 接続名の変更方法

このプロジェクトでは、不揮発メモリである UICR.CUSTOMER の先頭 1 バイト（0x10001080）をデバイス番号としています。このデバイス番号は BLE 上で表示されるデバイス名に付加されるものであり、Flash を Erase→ プログラム書き込み後 1 回に限り変更することができます（再度変更する場合は再度プログラムを「Erase and Flash to Board」で Flash する）。プログラム書き込み後、次のコマンドで UICR の 0x10001080 にデバイス番号（0 ～ 255）を書き込むことができます。
なお、nRF54L では UICR.CUSTOMER が存在せず、代わりに UICR.OTP を使います。

-   書き込み例（デバイス番号：14）

```bash
# nRF52
nrfjprog --memwr 0x10001080 -f nrf52 --val 14
# nRF54
nrfjprog --memwr 0xffd980 -f nrf54l --val 14
```

以下の警告が出た場合は `y`（メモリの値が 0xffffffff でない場合にこのような警告が出ます。ビットの値を 0 から 1 に変更できないため）

```
WARNING: Writing to a non-empty address may result in unexpected behavior.
Would you like to continue with the operation? [Y]/N y
```

-   書き込んだ値の確認方法

```bash
# nRF52
nrfjprog --memrd 0x10001080 -f nrf52
0x10001080: 0000000E                              |....|
# nRF54
nrfjprog --memrd 0xffd980 -f nrf54l
0x00FFD500: 0000000E                              |....|
```

UICR 書き込み後、デバイスをリセットすると変更されたデバイス名でアドバタイズが実施されます。上の例の場合、BLE 上で表示されるデバイス名は`nRF52_Premo_Ext_014`となります。

## BLEイベントデータ確認

### 現在の確認結果

-   nRF54L15 の現物確認では、H3LIS331DL は応答せず、LSM6DSV 側の内蔵 accelerometer / gyroscope で生データ取得を確認しています。
-   現在の実運用パスは H3LIS331DL を使わず、LSM6DSV の加速度 / ジャイロを前提にしています。
-   実機 RTT では、静止時に accel がおおむね `x≈50, y≈170, z≈2045`、gyro がおおむね 0 付近で推移し、動かした瞬間に両方が大きく変化することを確認済みです。
-   `sensor_diag_rtt*.txt` には 800 Hz 時代のログやゼロ読出し調査ログが混在しています。960 Hz 実装の検証根拠として扱う場合は、現行ファームで再取得したログに差し替えてください。
-   MMC5983 地磁気センサは、パワーアップ時に CS ピンがプルアップされるため **I2C モードで起動**します。I2C アドレス `0x30` で WHO_AM_I=0x30 を確認済みです。ファームウェアは SPI ピン（SCK=SCL / MOSI=SDA）を一時的に GPIO として使うビットバン I2C で通信します（通信中は SPIM を一時停止）。
-   地磁気は **50 Hz**（960 Hz サンプルの 19 回に 1 回）で実際に読み出し、それ以外のフレームは直近有効値をキャッシュして埋め込みます。

詳細な前提整理は `docs/SENSOR_ALGORITHM_ASSUMPTIONS.md` を参照してください。

### 既存のStreamlitアプリで確認する手順

1.  ファームウェアを書き込み後、既存の Streamlit アプリを起動します。
2.  BLE デバイス一覧から、本ファームウェアのデバイス名 `CONFIG_BT_DEVICE_NAME + _NNN` を選んで接続します。
3.  NUS の notify を有効にします。
4.  次のどちらかでイベント送信を発生させます。
    -   ボードを叩く、当てるなどの短い衝撃を加えて、加速度候補検出とジャイロ確認条件を満たす
    -   アプリから NUS RX に 1 バイト以上を書き込んで手動トリガーする
5.  受信したイベントデータをグラフ表示して、accel / gyro が連続波形として見えることを確認します。

LED0 の状態表示（イベント送信系）は次のとおりです。

-   送信中: 従来どおりの短周期点滅
-   cooldown 中: 500 ms ON / 500 ms OFF で点滅
-   次トリガー受付可能（re-armed）: 消灯

注記:

-   LED3 の起動/接続表示（`boot_indicator`）は従来どおりです。

ファームウェア側の現状仕様は以下です。

-   サンプリング周波数: `960 Hz`
-   事前保存: `1800 ms`（インパクト時刻はイベントデータの 1.8 秒地点）
-   事後保存: `200 ms`
-   総ウィンドウ: `2000 ms`（2 秒）
-   1イベント総フレーム数: `1920`
-   地磁気: `50 Hz`（960 Hz の 19 サンプルに 1 回実読み出し、それ以外は直近値保持で全フレームに埋め込み）
-   トリガー判定: 低周波成分を除いた加速度 `hp_accel` とジャイロ `hp_gyro` の高域エネルギーを使う二段構成
-   加速度候補: 直近 4 サンプル和 `Σ(hp_accel_x^2 + hp_accel_y^2 + hp_accel_z^2) >= 6000000` または単発エネルギー `>= 2500000` を基準に候補を立てる
-   ジャイロ確認: 候補成立後 5 サンプル以内に、直近 4 サンプル和 `Σ(hp_gyro_x^2 + hp_gyro_y^2 + hp_gyro_z^2) >= 60000000` または単発エネルギー `>= 25000000` を満たした場合にイベントを確定する

### NUSペイロード仕様

通知は以下の順で送られます。

1.  28 バイトのヘッダ `ble_header_t`
2.  可変長のフレーム列 `ble_frame_t[]`

ヘッダ:

```c
typedef struct ble_header {
    uint32_t magic;   // 0xA5A5A5A5
    uint32_t length;  // 後続 payload のバイト数
    uint32_t flags;   // 現状 0（温度有効時のみ bit0 使用）
    uint32_t event_seq;
    uint32_t t0_ms;
    uint32_t sensor_model_id;
    uint32_t accel_ug_per_lsb;
} ble_header_t;
```

フレーム:

```c
typedef struct ble_frame {
    int16_t acceleration_x;
    int16_t acceleration_y;
    int16_t acceleration_z;
    int16_t gyro_x;
    int16_t gyro_y;
    int16_t gyro_z;
    uint16_t mag_x;
    uint16_t mag_y;
    uint16_t mag_z;
} ble_frame_t;
```

補足:

-   `mag_x/y/z` は MMC5983 の 16bit 生値（中心値 32768 = 0 µT、感度 25/1024 µT/LSB ≒ 0.0244 µT/LSB）です。**更新レートは 50 Hz**（960 Hz フレームの 19 個に 1 回ビットバン I2C で読み出し）。読み出し失敗時は直近の有効値を維持し、初回有効値を得る前のみ中心値 (`32768`) を送ります。連続 32 回失敗すると地磁気機能が無効化されます。
-   現行の実運用パスでは `sensor_model_id` は `SENSOR_MODEL_IAM20380_LSM6DSV`、`accel_ug_per_lsb` は `488` です。
-   `length / sizeof(ble_frame_t)` が受信フレーム数になります。
-   先頭ヘッダの `magic` が `0xA5A5A5A5` でなければ、アプリ側で不正パケットとして扱ってください。

### 既存Streamlitアプリで表示できない場合

共有資料ベースの既存アプリが `2048 サンプル固定` や `500/200 Hz` を前提にしている場合、現在のファームウェア仕様とは一致しません。その場合は次のどちらかが必要です。

1.  Streamlit アプリ側を本 README の NUS ペイロード仕様に合わせる
2.  ファームウェア側の `src/ble.h` と `src/ble.c` のイベント長 / サンプリング条件をアプリ仕様に合わせる

アプリ実装が別リポジトリにある場合は、そのコードを開いた状態で parser 側を合わせるのが最短です。

## 開発ボードへの物理的な変更

-   nRF52832 DK は変更不要です。
-   nRF54L15 DK は、[Board Configurator アプリ](https://premo-inc.atlassian.net/wiki/spaces/TD/pages/514555906/nRF54L15+DK+VS+Code) で以下を無効にします。
    -   Connect port VCOM1
-   H3LIS331DL の CS Jumper について、半田を除去します。
-   IAM-20380 の JP1 と JP2 について、3VO と VDD をショートさせます。

## 開発ボードでの結線

H3LIS331DL

| SPI        | I2C | Color  | nRF52832 DK | nRF52832 | nRF54L15 DK, Raytac AN54L15V-DB |
| ---------- | --- | ------ | ----------- | -------- | ----------- |
| SPC        | SCL | Orange | P0.22       | P0.14    | P1.08       |
| SDI (MOSI) | SDA | Green  | P0.23       | P0.03    | P1.11       |
| SDO (MISO) | SA0 | Yellow | P0.24       | P0.02    | P1.12       |
| CS         | CS  | Blue   | P0.25       | P0.16    | P1.06       |

注意: nRF54L15 DK では、**Button2 を押さないでください。** ピン数不足のため、やむをえず SPI SCK に Button 2 と同じ P1.08 を割り当てています。

注意:
「スイッチサイエンス MDBT42V 搭載 nRF52832 開発ボード」では P0.14 のシルク印刷が P0.15 になっています。
二つある P0.15 のうち、P0.12 に隣接しているのが P0.14 です。

備考: nRF54L15 DK では、センサーへの電源は PORT P0, PORT P1, PORT P2 ピンヘッダの最後の VDD:IO ピンが利用できます。ここから供給される電圧は可変であり、Board Configuration アプリでの設定にしたがいます。

IAM-20380

| SPI        | I2C | Color  | nRF52832 DK       | nRF52832          | nRF54L15 DK, Raytac AN54L15V-DB |
| ---------- | --- | ------ | ----------------- | ----------------- | ----------------- |
| SPC        | SCL | Orange | H3LIS331DL と共通 | H3LIS331DL と共通 | H3LIS331DL と共通 |
| SDI (MOSI) | SDA | Green  | H3LIS331DL と共通 | H3LIS331DL と共通 | H3LIS331DL と共通 |
| SDO (MISO) | SA0 | Yellow | H3LIS331DL と共通 | H3LIS331DL と共通 | H3LIS331DL と共通 |
| CS         | CS  | Blue   | P0.26             | P0.06             | P1.07             |

MMC5983（nRF54L15 のみ、I2C モード動作）

ファームウェアは SPI ピンを GPIO として流用したビットバン I2C で MMC5983 と通信します。  
MMC5983 は電源投入時に CS=High を検知し I2C モードで起動するため、CS は配線しますが通常は High のままです。

| I2C | 色     | nRF54L15 DK, Raytac AN54L15V-DB | 備考                         |
| --- | ------ | -------------------------------- | ---------------------------- |
| SCL | Orange | P1.08（SPI SCK と共用）          | I2C 通信中は SPIM を一時停止 |
| SDA | Green  | P1.11（SPI MOSI と共用）         |                              |
| CS  | Blue   | P1.10                            | 常時 High（I2C モード選択）  |
| SA0 | —      | GND                              | I2C アドレス = 0x30          |

注意: nRF54L15 DK では MMC5983 の I2C 通信中（約 0.5 ms）SPIM が停止します。地磁気読み出しは 50 Hz（19 サンプルに 1 回）のため、IMU サンプリングへの影響は無視できます。

### ピンアサインの変更の仕方 (nRF52)

gpio_pins.h にある以下のコードを変更します。

```c
static const int SCK_PIN = 22;  // Orange
static const int MOSI_PIN = 23; // Green
static const int MISO_PIN = 24; // Yellow

static const int H3LIS331DL_CS_PIN = 25;    // Blue
static const int IAM20380_CS_PIN = 26;      // Blue
```

注意: nRF52832 DK では以下のピンは GPIO 以外にも役割があり避けたほうが無難です。

-   P0.00 and P0.01 are used for the 32.768 kHz crystal and are not available on the connectors. See 32.768 kHz crystal for more information.
-   P0.05, P0.06, P0.07, and P0.08 are used by the Universal Asynchronous Receiver/Transmitter (UART) connected to the interface MCU. See Virtual serial port for more information.
-   P0.09 and P0.10 are by default used by signals NFC1 and NFC2. See NFC antenna interface for more information.
-   P0.13–P0.20 are by default connected to the buttons and LEDs. See Buttons and LEDs for more information.

<https://docs.nordicsemi.com/bundle/ug_nrf52832_dk/page/UG/dk/connector_if.html>

### ピンアサインの変更の仕方 (nRF54L)

nRF52 と同様に gpio_pins.h を変更します。
nRF52 と異なり、ポート番号とピン番号の組で指定するため、`NRF_GPIO_PIN_MAP` マクロを使います。

```c
static const int SCK_PIN = NRF_GPIO_PIN_MAP(1, 8);   // Orange
static const int MOSI_PIN = NRF_GPIO_PIN_MAP(1, 11); // Green
static const int MISO_PIN = NRF_GPIO_PIN_MAP(1, 12); // Yellow

static const int H3LIS331DL_CS_PIN = NRF_GPIO_PIN_MAP(1, 6);    // Blue
static const int IAM20380_CS_PIN = NRF_GPIO_PIN_MAP(1, 7);      // Blue
```

本ファームウェアでは、P1.06, P1.07 を SPI CS として利用していますが、これらのピンは DK 上ではデフォルトで USB 仮想 COM ポートの UART1(VCOM1) が接続されています。仮想 COM ポートの接続を切る必要があり、前述のとおり Board Configurator アプリで切り離してください。

別の電源ドメイン、別のポート(P0, P2)に変更するには、ペリフェラルの番号 (SPIMxx) も変更が必要です。

-   SPI
    -   boards\nrf54l15dk_nrf54l15_cpuapp.conf
        ```
        CONFIG_NRFX_SPIM21=y
        ```
    -   src\gpio_pins.h
        ```
        #define SPIM_INST_IDX 21
        ```

DK のピンのデフォルトの接続は [
nRF54L15 DK Hardware](https://docs.nordicsemi.com/bundle/ug_nrf54l15_dk/page/UG/nRF54L15_DK/hw_desription/connector_if.html) で確認できます。

## Links

-   H3LIS331DL
    -   [H3LIS331DL Accelerometer Breakout Hookup Guide](https://learn.sparkfun.com/tutorials/h3lis331dl-accelerometer-breakout-hookup-guide)
    -   [H3LIS331DL Datasheet (PDF)](https://www.st.com/content/ccc/resource/technical/document/datasheet/3e/48/02/c7/a4/e6/41/bb/DM00053090.pdf/files/DM00053090.pdf/jcr:content/translations/en.DM00053090.pdf)
    -   [H3LIS331DL Application note](https://www.st.com/resource/en/application_note/an5881-h3lis331dl-highg-400-g-full-scale-lowpower-3axis-digital-accelerometer-stmicroelectronics.pdf)
-   IAM-20380
    -   [EV_IAM-20380HT](https://www.digikey.jp/ja/products/detail/tdk-invensense/EV-IAM-20380HT/16891557)
    -   [TDK-InvenSense Motion Sensor IAM2038x/680x EVB User Guide](https://invensense.tdk.com/wp-content/uploads/documentation/AN-000385_EV_IAM-2038x_680x_EVB-user-guide.pdf)
    -   [IAM-20380 Datasheet](https://invensense.tdk.com/wp-content/uploads/2017/11/DS-000195-IAM-20380_v1.0-Typ.pdf)
    -   [IAM-20380HT Datasheet](https://invensense.tdk.com/wp-content/uploads/2022/11/DS-000521-IAM-20380HT-TYP-v1.0.pdf)
-   スイッチサイエンス MDBT42V 搭載 nRF52832 開発ボード
    -   [スイッチサイエンス MDBT42V 搭載 nRF52832 開発ボード](https://www.switch-science.com/products/9626?_pos=7&_sid=d29f02b94&_ss=r)
