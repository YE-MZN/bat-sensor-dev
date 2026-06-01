# Sensor Algorithm Assumptions

## Purpose

この文書は、現行ファームウェアの実運用パスで何が事実として確認できているかを整理し、下流のアルゴリズム設計で置いてよい前提と、まだ断定してはいけない項目を分離するためのメモです。

この文書の対象は、現在のデータ出力パスだけです。H3LIS331DL や MMC5983 のコードは存在しますが、ここでは現行のイベント出力で実際に使われている LSM6DSV ベースの IMU パスに限定します。

## Scope

- 現行の加速度 / ジャイロ出力パス
- BLE イベントデータのサンプリング条件
- 現行のイベント検出ロジックが置いている前提
- README と実装が食い違っていた箇所のうち、現行パスに直接関わるもの

## Confirmed Facts

### Active Sensor Path

- 起動時の実運用パスでは H3LIS331DL は使っていません。`main()` で `h3lis331dl_setup` はスキップされます。
- `swing_start()` は `iam20380_wakeup(3)` を呼び、加速度ソースを IMU 固定にしています。
- BLE ヘッダの `sensor_model_id` は `SENSOR_MODEL_IAM20380_LSM6DSV` を送ります。

根拠:

- `src/main.c`
- `src/ble.c`

### LSM6DSV Configuration

現行の `iam20380_wakeup(3)` により、LSM6DSV は次の設定になります。

- 加速度レンジ: `±16 g`
- 加速度 ODR: `960 Hz`
- ジャイロレンジ: `±4000 dps`
- ジャイロ ODR: `960 Hz`

BLE ヘッダでは、加速度の換算係数として `488 µg/LSB` を送ります。これは `±16 g` を 16-bit 生値で扱う前提と一致します。

概算:

$$
\frac{16000\ \mathrm{mg}}{32768} \approx 0.48828125\ \mathrm{mg/LSB}
$$

$$
0.48828125\ \mathrm{mg/LSB} \times 1000 \approx 488.28125\ \mathrm{\mu g/LSB}
$$

根拠:

- `src/iam20380.c`
- `src/ble.c`

### Event Output Cadence

- ファームウェアのイベント出力は `960 Hz` 管理です。
- センサ読出しの起点は 1-shot の `k_timer` です。
- `CONFIG_SYS_CLOCK_TICKS_PER_SEC=31250` の環境で、`32 tick / 33 tick` を繰り返して平均 `960 Hz` を作ります。
- 事前保存は `1000 ms`、事後保存は `200 ms` です。
- そのため、1 イベントあたりのフレーム数は `960 + 192 = 1152` です。

補足:

- 32 tick は `1024 µs`、33 tick は `1056 µs` に相当します。瞬間周期にはこの範囲の量子化が入りますが、平均周期はほぼ `1041.67 µs` になります。
- 実際のセンサ読出し処理は `k_work` で実行されます。したがって、タイマ起点は平均 960Hz ですが、読出し完了時刻には workqueue の遅延がわずかに乗る可能性があります。

根拠:

- `src/ble.h`
- `src/ble.c`

### BLE Payload

現行のイベント通知は、次の順で送られます。

1. `ble_header_t` 28 bytes
2. `ble_frame_t[]` payload

ヘッダに含まれる現行パスの重要項目:

- `sensor_model_id = SENSOR_MODEL_IAM20380_LSM6DSV`
- `accel_ug_per_lsb = 488`

フレームの現行パスでの注意点:

- `mag_x/y/z` は現状 0 固定
- 温度は `ENABLE_TEMPERATURE` を有効化しない限り送られない

根拠:

- `src/ble.h`
- `src/ble.c`

## Current Event Detection Pipeline

### Signal Conditioning

加速度とジャイロは各サンプルでそのまま使わず、同じ簡易ハイパス相当の処理を通します。

実装は次です。

$$
hp = raw - lowpass
$$

$$
lowpass = lowpass + \frac{hp}{8}
$$

各軸の `hp_x`, `hp_y`, `hp_z` からサンプルエネルギーを作ります。

$$
E = hp_x^2 + hp_y^2 + hp_z^2
$$

このエネルギー計算は accel と gyro の両方に同じ形で適用します。

### Trigger Inputs

現行コードは次の量を見ています。

- 加速度の単発サンプルエネルギー
- 加速度の直近 4 サンプルのエネルギー和
- ジャイロの単発サンプルエネルギー
- ジャイロの直近 4 サンプルのエネルギー和
- 直近 3 サンプルに対する立ち上がり
- 直近ウィンドウ平均に対する crest factor
- 加速度候補成立後の短い hold window

現行の主要パラメータ:

- `ACCEL_CANDIDATE_WINDOW_THRESHOLD = 6000000`
- `ACCEL_CANDIDATE_INSTANT_PEAK_THRESHOLD = 2500000`
- `ACCEL_CANDIDATE_CREST_FACTOR = 2`
- `ACCEL_CANDIDATE_RISE_FACTOR = 2`
- `ACCEL_CANDIDATE_RISE_MIN_DELTA = 500000`
- `ACCEL_CANDIDATE_HOLD_SAMPLES = 5`
- `GYRO_CONFIRM_WINDOW_THRESHOLD = 60000000`
- `GYRO_CONFIRM_INSTANT_PEAK_THRESHOLD = 25000000`
- `GYRO_CONFIRM_CREST_FACTOR = 2`
- `GYRO_CONFIRM_RISE_FACTOR = 2`
- `GYRO_CONFIRM_RISE_MIN_DELTA = 8000000`
- `EVENT_TRIGGER_ENERGY_WINDOW_SAMPLES = 4`

判定の意味論は次です。

- accel が候補を立てる
- 候補成立後 5 サンプルだけ gyro 確認を受け付ける
- hold 中に gyro 側の instant または window 条件が通ったときだけイベントを確定する

この初期値は recall 優先で設定しており、最終チューニング値ではありません。

### What Changed With 960Hz

- 以前の 800Hz では、4 サンプル窓は `5.0 ms` でした。
- 現在の 960Hz では、4 サンプル窓は約 `4.17 ms` です。

つまり、4 サンプル窓の時間幅は 800Hz 時代より短いままです。現行の accel candidate / gyro confirm の初期しきい値は、この短い窓を前提にした実装開始値であり、最適値だとは断定しません。

## Safe Assumptions For Downstream Algorithms

現時点で、下流アルゴリズム側が前提にしてよいのは次です。

- 現行イベントデータの加速度・ジャイロは LSM6DSV 由来である
- 加速度は `±16 g`、ジャイロは `±4000 dps` で出てくる
- 出力管理の名目サンプリングは `960 Hz`
- 事前 `1000 ms`、事後 `200 ms` の固定長イベントである
- BLE ヘッダの `accel_ug_per_lsb = 488` を単位換算に使ってよい
- `mag_x/y/z` は現行では意味を持たない

## Assumptions That Are Not Yet Validated

次はコード上の事実ではなく、今後の検証対象です。

- 上記ハイパス相当処理の実効カットオフ周波数
- accel candidate / gyro confirm のしきい値が物理的に妥当かどうか
- 960Hz 化した現在の窓長 `4.17 ms` が目的に対して適切かどうか
- タイマ起点から workqueue 実行までのジッタがアルゴリズムに与える影響
- センサ読出し値のノイズフロア、温度依存、個体差

これらは現段階では「正しい」と断定せず、実機ログとラベル付きデータで評価する前提にしてください。

## Known Non-Active Sensors

### H3LIS331DL

- ドライバは存在しますが、現行の実運用パスでは使っていません。
- したがって、現行イベントデータを H3LIS331DL 前提で解釈してはいけません。

### MMC5983

- ドライバは存在しますが、現行の BLE フレームには乗っていません。
- 現行では `mag_x/y/z` は 0 固定です。

## Suggested Next Step For Algorithm Work

アルゴリズム設計を進める際は、まずこの文書の「Confirmed Facts」だけで前処理と特徴量抽出を組み、その後に次を別タスクで評価するのが安全です。

1. 960Hz 化後の実機ログ取得
2. 既存しきい値でのイベント検出再評価
3. 必要なら窓長としきい値の再チューニング
4. タイマ起点と workqueue 実行時刻のばらつき測定