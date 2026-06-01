#include "iam20380.h"
#include "flags.h"
#include "gpio_pins.h"
#include "spi.h"
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>

LOG_MODULE_REGISTER(iam20380);

/* Zero-read detection and recovery controls. */
static int iam20380_accel_zero_count = 0;
static bool iam20380_accel_zero_alerted = false;

static int iam20380_gyro_zero_count = 0;
static bool iam20380_gyro_zero_alerted = false;

static int iam20380_recovery_attempts = 0;
static uint64_t iam20380_last_recovery_ms = 0;
static bool iam20380_permanently_failed = false;
static bool iam20380_recovery_in_progress = false;

#define IAM20380_ZERO_DETECT_THRESHOLD 3
#define IAM20380_RECOVERY_COOLDOWN_MS 5000
#define IAM20380_MAX_RECOVERY_ATTEMPTS 4

static void iam20380_reset_recovery_state(void) {
  iam20380_recovery_attempts = 0;
  iam20380_last_recovery_ms = 0;
  iam20380_permanently_failed = false;
  iam20380_recovery_in_progress = false;
}

static void iam20380_handle_recovered_data(const char *source) {
  if (iam20380_recovery_attempts > 0 || iam20380_permanently_failed) {
    LOG_INF("iam20380 %s: non-zero data restored; clearing recovery state",
            source);
  }
  iam20380_reset_recovery_state();
}

static bool iam20380_attempt_recovery(const char *source, int zero_count) {
  uint64_t now = k_uptime_get();

  if (iam20380_recovery_in_progress) {
    LOG_DBG("iam20380 %s: recovery already in progress", source);
    return false;
  }

  if (iam20380_permanently_failed) {
    LOG_DBG("iam20380 %s: permanently failed; skipping recovery attempts",
            source);
    return false;
  }

  if (iam20380_recovery_attempts >= IAM20380_MAX_RECOVERY_ATTEMPTS) {
    LOG_ERR(
        "iam20380 %s: max recovery attempts reached (%d); disabling further attempts",
        source, iam20380_recovery_attempts);
    iam20380_permanently_failed = true;
    return false;
  }

  if (now - iam20380_last_recovery_ms < IAM20380_RECOVERY_COOLDOWN_MS) {
    LOG_DBG("iam20380 %s: recovery cooldown active (%llu ms left)", source,
            (unsigned long long)(IAM20380_RECOVERY_COOLDOWN_MS -
                                 (now - iam20380_last_recovery_ms)));
    return false;
  }

  iam20380_recovery_in_progress = true;
  iam20380_recovery_attempts++;
  iam20380_last_recovery_ms = now;

  LOG_WRN("iam20380 %s: %d consecutive all-zero reads — attempting recovery #%d",
          source, zero_count, iam20380_recovery_attempts);

  bool ok = true;
  if (!spi_sleep()) {
    LOG_WRN("spi_sleep failed during %s recovery", source);
    ok = false;
  }

  k_msleep(50);

  if (!spi_wakeup()) {
    LOG_ERR("spi_wakeup failed during %s recovery", source);
    ok = false;
  } else if (!iam20380_wakeup(3)) {
    LOG_ERR("iam20380_wakeup failed during %s recovery", source);
    ok = false;
  } else {
    LOG_INF("iam20380 recovery: wakeup re-run complete");
    (void)iam20380_dump_registers();
  }

  iam20380_recovery_in_progress = false;
  return ok;
}

static bool iam20380_write_and_verify_masked(uint8_t reg, uint8_t value,
                                             uint8_t mask,
                                             const char *name) {
  if (!spi_write_register(reg, value, IAM20380_CS_PIN)) {
    LOG_ERR("%s write failed", name);
    return false;
  }

  int read_back = spi_read_register(reg, IAM20380_CS_PIN);
  if (read_back < 0) {
    LOG_ERR("%s read-back failed", name);
    return false;
  }

  if ((((uint8_t)read_back) & mask) != (value & mask)) {
    LOG_ERR("%s read-back mismatch: wrote 0x%02X read 0x%02X (mask 0x%02X)",
            name, value, read_back, mask);
    return false;
  }

  return true;
}

// Note:
//
// IAM-20380 と IAM-20380HT のレジスタの初期値は一部の例外を除いて 0x00 になります。
//
// 以下、データシートからの抜粋:
//
// ------------------------------------------------------------
//
// # IAM-20380
//
// ```
// The reset value is 0x00 for all registers other than the registers below,
// also the self-test registers contain pre-programmed values and will not be 0x00 after reset.
//
// - Register 107 (0x40) Power Management 1
// - Register 117 (0xB5) WHO_AM_I
// ```
//
// # IAM-20380HT
//
// ```
// The reset value is 0x00 for all registers other than the registers below:
//
// - Self-test registers 0, 1, 2, contain pre-programmed values
// - Register 107, PWR_MGMT_1 = 0x01
// - Register 117, WHO_AM_I: (default value is reported in section 9.26)
// ```
//
// ------------------------------------------------------------

#ifdef GYRO_IAM20380
static const int GYRO_CONFIG = 0x1B;
static const int USER_CTRL = 0x6A;
static const int PWR_MGMT_1 = 0x6B;
#endif

#ifdef GYRO_ICM42670
static const int GYRO_CONFIG0 = 0x20;
static const int DEVICE_CONFIG = 0x01;
static const int PWR_MGMT_0 = 0x1F;
#endif

#ifdef GYRO_LSM6DSO
static const int CTRL1_XL = 0x10;
static const int CTRL2_G = 0x11;
static const int CTRL4_C = 0x13;
#endif

#ifdef GYRO_LSM6DSV
static const int CTRL1 = 0x10;
static const int CTRL2 = 0x11;
static const int CTRL6 = 0x15;
static const int CTRL8 = 0x17;
#endif

void iam20380_init(void) {
  nrf_gpio_cfg_output(IAM20380_CS_PIN);
  nrf_gpio_pin_set(IAM20380_CS_PIN);
}

bool iam20380_setup(void) {
  LOG_INF("%s", __func__);

#ifdef GYRO_IAM20380
  return spi_write_register(
      USER_CTRL,
      0             // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 7  // zero
          | 0 << 6  // Disable FIFO access
          | 0 << 5  // zero
          | 1 << 4  // 1 – Disable I2C Slave module and put the serial interface in SPI mode only.
          | 0 << 3  // zero
          | 0 << 2  // FIFO_RST: 0
          | 0 << 1  // zero
          | 0 << 0, // SIG_COND_RST: 0
      IAM20380_CS_PIN);
#endif

#ifdef GYRO_ICM42670
  return spi_write_register(
      DEVICE_CONFIG,
      0             // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 7  // zero
          | 0 << 6  // zero
          | 0 << 5  // zero
          | 0 << 4  // zero
          | 0 << 3  // zero
          | 1 << 2  // 4-wire SPI : 1
          | 0 << 1  // zero
          | 0 << 0, // Mode 3: 0
      IAM20380_CS_PIN);
#endif

#ifdef GYRO_LSM6DSO
  // Nothing to do for LSM6DSO
  return true;
#endif

#ifdef GYRO_LSM6DSV
  // Nothing to do for LSM6DSV
  return true;
#endif
}

bool iam20380_sleep(void) {
  LOG_INF("%s", __func__);

  if (!iam20380_whoami()) {
    return false;
  }

  // ------------------------------------------------------------
  // FCHOICE_B（DLPF == デジタル・ローパス・フィルタの設定）について:
  //
  // FCHOICE_B は DLPF_CFG と組み合わせてローパスフィルタの挙動を設定するために使用します。
  // デフォルトでは両方ともに 0 のため、以下の設定になります。
  //
  // - カットオフ周波数: 250 Hz
  // - ノイズ帯域幅: 306.6 Hz
  // - 出力レート: 8 kHz
  //
  // 他の設定としては、ローパスフィルタをオフにする（FCHOICE_B != 0x0）か、
  // カットオフ周波数を抑える方向の設定（176 Hz, 92 Hz, 41 Hz）になります。
  //
  // どの設定が適切かというのを検討します。
  // まず、野球のボールは回転数が最大で2700 rpm程度（2700/60 == 45 Hz）です。
  // https://baseball-future.com/data/blog-6-11-2/
  //
  // そのため、ローパスフィルタのデフォルト設定は 250 Hz カットオフなので、
  // 45 Hzの情報は十分余裕があるのでデフォルト値のままでも問題はありません。
  // ボールの回転数である 45 Hz をターゲットにするなら
  // カットオフ周波数を 92 Hz に下げるとそれだけノイズは減らせます。
  //
  // ただ、ボールを打ったときなどはより高い回転がかかる可能性があることを考慮すると
  // デフォルト値の 250 Hz カットオフが妥当ではないかと判断します。
  // ------------------------------------------------------------

#ifdef GYRO_IAM20380
  return spi_write_register(
      PWR_MGMT_1,
      0                               // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 7                    // DEVICE_RESET
          | 1 << 6                    // SLEEP
          | 0 << 5                    // zero
          | 0 << 4                    // GYRO_STANDBY
          | 0 << 3                    // TEMP_DIS
          | 0 << 2 | 0 << 1 | 0 << 0, // CLKSEL[2:0]
      IAM20380_CS_PIN);
#endif

#ifdef GYRO_ICM42670
#ifdef USE_GYRO_SLEEP
  return spi_write_register(
      PWR_MGMT_0,
      0                      // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 7           // ACCEL_LP_CLK_SEL
          | 0 << 6           // zero
          | 0 << 5           // zero
          | 0 << 4           // IDLE
          | 0 << 3 | 1 << 2  // GYRO_MODE[1:0] (01: standby mode)
          | 0 << 1 | 0 << 0, // ACCEL_MODE[1:0] (00: turns off)
      IAM20380_CS_PIN);
#else
  return spi_write_register(
      PWR_MGMT_0,
      0                      // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 7           // ACCEL_LP_CLK_SEL
          | 0 << 6           // zero
          | 0 << 5           // zero
          | 0 << 4           // IDLE
          | 0 << 3 | 0 << 2  // GYRO_MODE[1:0] (00: turns off)
          | 0 << 1 | 0 << 0, // ACCEL_MODE[1:0] (00: turns off)
      IAM20380_CS_PIN);
#endif
#endif

#ifdef GYRO_LSM6DSO
  // Disable accelerometer
  spi_write_register(
      CTRL1_XL,
      0                 // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0b0000 << 4 // ODR_XL[3:0] (0000: power down)
          | 0b00 << 2   // FS_XL[1:0] (00: ±2 g)
          | 0 << 1      // LPF2_XL_EN (0: output from first stage digital filtering selected)
          | 0 << 0,     // zero
      IAM20380_CS_PIN);
#ifdef USE_GYRO_SLEEP
  // Power-downではなくSleepの場合
  return spi_write_register(
      CTRL4_C,
      0             // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 7  // zero
          | 1 << 6  // SLEEP_G (1: gyro in sleep mode)
          | 0 << 5  // INT2_on_INT1 (0: interrupt signals divided between the INT1 and INT2 pins)
          | 0 << 4  // zero
          | 0 << 3  // DRDY_MASK (0: disabled)
          | 0 << 2  // I2C_disable (0: enabled)
          | 0 << 1  // LPF1_SEL_G (0: disabled)
          | 0 << 0, // zero
      IAM20380_CS_PIN);
#else
  return spi_write_register(
      CTRL2_G,
      0                 // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0b0000 << 4 // ODR_G3[3:0] (0000: power down)
          | 0b00 << 2   // FS_G[1:0] (00: 250 dps)
          | 0 << 1      // FS_125 (0: FS selected through bits FS_G)
          | 0 << 0,     // zero
      IAM20380_CS_PIN);
#endif
#endif

#ifdef GYRO_LSM6DSV
  // Disable accelerometer
  spi_write_register(
      CTRL1,
      0                  // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 8       // zero
          | 0b111 << 4   // OP_MODE_XL[2:0] (111: normal mode)
          | 0b0000 << 0, // ODR_G3[3:0] (0000: Power-down)
      IAM20380_CS_PIN);

  return spi_write_register(
      CTRL2,
      0                  // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 8       // zero
          | 0b100 << 4   // OP_MODE_G[2:0] (100: sleep mode)
          | 0b0000 << 0, // ODR_G3[3:0] (0000: Power-down)
      IAM20380_CS_PIN);
#endif
}

bool iam20380_wakeup(uint8_t scale) {
  LOG_INF("%s", __func__);

  (void)scale;

  if (!iam20380_whoami()) {
    return false;
  }

#ifdef GYRO_IAM20380
#ifdef ENABLE_TEMPERATURE
  int disable_temperature = 0;
#else
  int disable_temperature = 1;
#endif
#endif

  // ------------------------------------------------------------
  // Note:
  //
  // iam20380のレンジ設定については、
  // PWR_MGMT_1が0でないと設定しても値が反映されなかったため、
  // 一度PWR_MGMT_1に0を書き込みその直後に設定するようにしています。
  //
  // ------------------------------------------------------------

#ifdef GYRO_IAM20380
  spi_write_register(PWR_MGMT_1, 0, IAM20380_CS_PIN);
  k_msleep(10);
  spi_write_register(
      GYRO_CONFIG,
      0                      // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 7           // X Gyro self-test : 0
          | 0 << 6           // Y Gyro self-test : 0
          | 0 << 5           // Z Gyro self-test : 0
          | scale << 3       // Gyro Full Scale Select[1:0]
          | 0 << 2           // zero
          | 0 << 1 | 0 << 0, // FCHOICE_B （DLPF == デジタル・ローパス・フィルタの設定）
      IAM20380_CS_PIN);

  return spi_write_register(
      PWR_MGMT_1,
      0                               // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 7                    // DEVICE_RESET
          | 0 << 6                    // SLEEP
          | 0 << 5                    // zero
          | 0 << 4                    // GYRO_STANDBY
          | disable_temperature << 3  // TEMP_DIS
          | 0 << 2 | 0 << 1 | 1 << 0, // CLKSEL[2:0] (001)
      IAM20380_CS_PIN);
#endif

#ifdef GYRO_ICM42670
  spi_write_register(
      GYRO_CONFIG0,
      0                  // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 7       // zero
          | scale << 5   // Gyro Full Scale Select[1:0]
          | 0 << 4       // zero
          | 0b0110 << 0, // GYRO_ODR (0110: 800Hz)
      IAM20380_CS_PIN);

  return spi_write_register(
      PWR_MGMT_0,
      0                      // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 7           // ACCEL_LP_CLK_SEL
          | 0 << 6           // zero
          | 0 << 5           // zero
          | 0 << 4           // IDLE
          | 1 << 3 | 1 << 2  // GYRO_MODE[1:0] (11: low noise mode)
          | 0 << 1 | 0 << 0, // ACCEL_MODE[1:0] (00: turn off)
      IAM20380_CS_PIN);
#endif

#ifdef GYRO_LSM6DSO
  // Sleep解除
  spi_write_register(
      CTRL4_C,
      0             // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 7  // zero
          | 0 << 6  // SLEEP_G (0: gyro in active mode)
          | 0 << 5  // INT2_on_INT1 (0: interrupt signals divided between the INT1 and INT2 pins)
          | 0 << 4  // zero
          | 0 << 3  // DRDY_MASK (0: disabled)
          | 0 << 2  // I2C_disable (0: enabled)
          | 0 << 1  // LPF1_SEL_G (0: disabled)
          | 0 << 0, // zero
      IAM20380_CS_PIN);

  return spi_write_register(
      CTRL2_G,
      0                 // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0b0111 << 4 // ODR_G3[3:0] (0111: 833 Hz (high performance))
          | scale << 2  // FS_G[1:0]
          | 0 << 1      // FS_125 (0: FS selected through bits FS_G)
          | 0 << 0,     // zero
      IAM20380_CS_PIN);
#endif

#ifdef GYRO_LSM6DSV
  const uint8_t ctrl8_value =
      0                  // Use 0 on the first line to keep the bit flag indentation consistent.
      | 0b000 << 5       // HP_LPF2_XL_BW[2:0]
      | 0 << 4           // zero
      | 0 << 3           // XL_DUALC_EN
      | 0 << 2           // zero
      | 0b11 << 0;       // FS_XL[1:0] (11: ±16 g)

  const uint8_t ctrl1_value =
      0                  // Use 0 on the first line to keep the bit flag indentation consistent.
      | 0 << 7           // zero
      | 0b000 << 4       // OP_MODE_XL[2:0] (000: high-performance mode)
      | 0b1001 << 0;     // ODR_XL[3:0] (1001: 960 Hz)

  const uint8_t ctrl6_value =
      0                  // Use 0 on the first line to keep the bit flag indentation consistent.
      | 0 << 7           // zero
      | 0b000 << 4       // LPF1_G_BW[2:0]
      | 0b1100 << 0;     // FS_G[3:0] (1100: ±4000 dps)

  const uint8_t ctrl2_value =
      0                  // Use 0 on the first line to keep the bit flag indentation consistent.
      | 0 << 7           // zero
      | 0b001 << 4       // OP_MODE_G[2:0] (001: high-accuracy ODR mode)
      | 0b1001 << 0;     // ODR_G[3:0] (1001: 960 Hz (high-performance mode))

  if (!iam20380_write_and_verify_masked(CTRL8, ctrl8_value, 0xFF, "CTRL8")) {
    return false;
  }

  if (!iam20380_write_and_verify_masked(CTRL1, ctrl1_value, 0x7F, "CTRL1")) {
    return false;
  }

  if (!iam20380_write_and_verify_masked(CTRL6, ctrl6_value, 0xFF, "CTRL6")) {
    return false;
  }

  if (!iam20380_write_and_verify_masked(CTRL2, ctrl2_value, 0x7F, "CTRL2")) {
    return false;
  }

  return true;
#endif
}

bool iam20380_whoami(void) {
#if defined(GYRO_IAM20380) || defined(GYRO_ICM42670)
  const int WHO_AM_I_REG = 0x75;
#endif
#if defined(GYRO_LSM6DSO) || defined(GYRO_LSM6DSV)
  const int WHO_AM_I_REG = 0x0F;
#endif

#ifdef GYRO_IAM20380
  const int WHO_AM_I_VAL_IAM20380 = 0xB5;
  const int WHO_AM_I_VAL_IAM20380HT = 0xFD;
#endif
#ifdef GYRO_ICM42670
  const int WHO_AM_I_VAL_IAM20380 = 0x67;
  const int WHO_AM_I_VAL_IAM20380HT = 0x4C;
#endif
#ifdef GYRO_LSM6DSO
  const int WHO_AM_I_VAL_IAM20380 = 0x6C;
  const int WHO_AM_I_VAL_IAM20380HT = 0x6C;
#endif
#ifdef GYRO_LSM6DSV
  const int WHO_AM_I_VAL_IAM20380 = 0x70;
  const int WHO_AM_I_VAL_IAM20380HT = 0x70;
#endif

  int value = spi_read_register(WHO_AM_I_REG, IAM20380_CS_PIN);
  if (value != WHO_AM_I_VAL_IAM20380 &&
      value != WHO_AM_I_VAL_IAM20380HT) {
    LOG_ERR("WHO_AM_I returned: 0x%02X (expected: 0x%02X or 0x%02X)",
            value,
            WHO_AM_I_VAL_IAM20380,
            WHO_AM_I_VAL_IAM20380HT);
    return false;
  }

  return true;
}

iam20380_acceleration_t iam20380_read_acceleration(void) {

  iam20380_acceleration_t result = {0, 0, 0};

#if defined(GYRO_LSM6DSO) || defined(GYRO_LSM6DSV)
  // ACCEL_XOUT_L, ..., ACCEL_ZOUT_H
  // LSM6 family uses bit7 as R/W for SPI; keep register address bits unchanged.
  // Auto-increment behavior is controlled by sensor register settings.
  uint8_t cmd = 0x28 | 0x80;
  uint8_t rx[7] = {0}; // [0]=dummy, [1]..[6]=data
  nrfx_spim_xfer_desc_t desc = NRFX_SPIM_XFER_TRX(&cmd, 1, rx, sizeof(rx));

  nrfx_err_t status = spi_transfer(&desc, IAM20380_CS_PIN);
  if (status == NRFX_SUCCESS) {
    bool all_zero = true;
    for (int i = 1; i <= 6; ++i) {
      if (rx[i] != 0) { all_zero = false; break; }
    }
#ifdef ENABLE_VERBOSE_IMU_LOG
    LOG_INF("iam20380 accel raw rx: %02X %02X %02X %02X %02X %02X", rx[1], rx[2], rx[3], rx[4], rx[5], rx[6]);
#else
    LOG_DBG("iam20380 accel raw rx: %02X %02X %02X %02X %02X %02X", rx[1], rx[2], rx[3], rx[4], rx[5], rx[6]);
#endif

    if (all_zero) {
      iam20380_accel_zero_count++;
      if (iam20380_accel_zero_count >= IAM20380_ZERO_DETECT_THRESHOLD) {
        if (!iam20380_accel_zero_alerted) {
          LOG_WRN("iam20380 accel: %d consecutive all-zero reads detected",
                  iam20380_accel_zero_count);
          iam20380_accel_zero_alerted = true;
        }

        (void)iam20380_attempt_recovery("accel", iam20380_accel_zero_count);
        iam20380_accel_zero_count = 0;
      }
    } else {
      /* Received non-zero data: clear zero counters and recovery state */
      iam20380_accel_zero_count = 0;
      iam20380_accel_zero_alerted = false;
      iam20380_handle_recovered_data("accel");
      result.x = (int16_t)((rx[2] << 8) | rx[1]);
      result.y = (int16_t)((rx[4] << 8) | rx[3]);
      result.z = (int16_t)((rx[6] << 8) | rx[5]);
    }
  } else {
    LOG_DBG("spi_transfer status: %d", status);
  }
#endif

  return result;
}

iam20380_gyro_t iam20380_read_gyro(void) {

  iam20380_gyro_t result = {0, 0, 0};

#ifdef GYRO_IAM20380
  // TEMP_OUT_H, ..., GYRO_ZOUT_L
  uint8_t cmd = 0x41 | 0x80 | 0x40;
  uint8_t rx[9] = {0}; // [0]=dummy, [1]..[8]=data
  nrfx_spim_xfer_desc_t desc = NRFX_SPIM_XFER_TRX(&cmd, 1, rx, sizeof(rx));

  nrfx_err_t status = spi_transfer(&desc, IAM20380_CS_PIN);
  if (status == NRFX_SUCCESS) {
    result.temperature = (int16_t)((rx[1] << 8) | rx[2]);
    result.x = (int16_t)((rx[3] << 8) | rx[4]);
    result.y = (int16_t)((rx[5] << 8) | rx[6]);
    result.z = (int16_t)((rx[7] << 8) | rx[8]);
  }
#endif

#ifdef GYRO_ICM42670
  // GYRO_XOUT_H, ..., GYRO_ZOUT_L
  uint8_t cmd = 0x11 | 0x80;
  uint8_t rx[7] = {0}; // [0]=dummy, [1]..[6]=data
  nrfx_spim_xfer_desc_t desc = NRFX_SPIM_XFER_TRX(&cmd, 1, rx, sizeof(rx));

  nrfx_err_t status = spi_transfer(&desc, IAM20380_CS_PIN);
  if (status == NRFX_SUCCESS) {
    result.x = (int16_t)((rx[1] << 8) | rx[2]);
    result.y = (int16_t)((rx[3] << 8) | rx[4]);
    result.z = (int16_t)((rx[5] << 8) | rx[6]);
  }
#endif

#if defined(GYRO_LSM6DSO) || defined(GYRO_LSM6DSV)
  // GYRO_XOUT_L, ..., GYRO_ZOUT_H
  // LSM6 family uses bit7 as R/W for SPI; keep register address bits unchanged.
  uint8_t cmd = 0x22 | 0x80;
  uint8_t rx[7] = {0}; // [0]=dummy, [1]..[6]=data
  nrfx_spim_xfer_desc_t desc = NRFX_SPIM_XFER_TRX(&cmd, 1, rx, sizeof(rx));

  nrfx_err_t status = spi_transfer(&desc, IAM20380_CS_PIN);
  if (status == NRFX_SUCCESS) {
    bool all_zero = true;
    for (int i = 1; i <= 6; ++i) {
      if (rx[i] != 0) { all_zero = false; break; }
    }
#ifdef ENABLE_VERBOSE_IMU_LOG
    LOG_INF("iam20380 gyro raw rx: %02X %02X %02X %02X %02X %02X", rx[1], rx[2], rx[3], rx[4], rx[5], rx[6]);
#else
    LOG_DBG("iam20380 gyro raw rx: %02X %02X %02X %02X %02X %02X", rx[1], rx[2], rx[3], rx[4], rx[5], rx[6]);
#endif

    if (all_zero) {
      iam20380_gyro_zero_count++;
      if (iam20380_gyro_zero_count >= IAM20380_ZERO_DETECT_THRESHOLD) {
        if (!iam20380_gyro_zero_alerted) {
          LOG_WRN("iam20380 gyro: %d consecutive all-zero reads detected",
                  iam20380_gyro_zero_count);
          iam20380_gyro_zero_alerted = true;
        }

        (void)iam20380_attempt_recovery("gyro", iam20380_gyro_zero_count);
        iam20380_gyro_zero_count = 0;
      }
    } else {
      iam20380_gyro_zero_count = 0;
      iam20380_gyro_zero_alerted = false;
      iam20380_handle_recovered_data("gyro");
      result.x = (int16_t)((rx[2] << 8) | rx[1]);
      result.y = (int16_t)((rx[4] << 8) | rx[3]);
      result.z = (int16_t)((rx[6] << 8) | rx[5]);
    }
  }
#endif

  return result;
}

bool iam20380_dump_registers(void) {
#if defined(GYRO_IAM20380) || defined(GYRO_ICM42670)
  const int WHO_AM_I_REG = 0x75;
#endif
#if defined(GYRO_LSM6DSO) || defined(GYRO_LSM6DSV)
  const int WHO_AM_I_REG = 0x0F;
#endif

  int who = spi_read_register(WHO_AM_I_REG, IAM20380_CS_PIN);
  if (who < 0) {
    LOG_ERR("iam20380: WHO_AM_I read failed");
    return false;
  }
  LOG_INF("iam20380 WHO_AM_I: 0x%02X", who);

  int v;

#ifdef GYRO_IAM20380
  v = spi_read_register(GYRO_CONFIG, IAM20380_CS_PIN);
  if (v >= 0) LOG_INF("GYRO_CONFIG(0x%02X)=0x%02X", GYRO_CONFIG, v);
  else LOG_ERR("GYRO_CONFIG read failed");
  v = spi_read_register(USER_CTRL, IAM20380_CS_PIN);
  if (v >= 0) LOG_INF("USER_CTRL(0x%02X)=0x%02X", USER_CTRL, v);
  else LOG_ERR("USER_CTRL read failed");
  v = spi_read_register(PWR_MGMT_1, IAM20380_CS_PIN);
  if (v >= 0) LOG_INF("PWR_MGMT_1(0x%02X)=0x%02X", PWR_MGMT_1, v);
  else LOG_ERR("PWR_MGMT_1 read failed");
#endif

#ifdef GYRO_ICM42670
  v = spi_read_register(DEVICE_CONFIG, IAM20380_CS_PIN);
  if (v >= 0) LOG_INF("DEVICE_CONFIG(0x%02X)=0x%02X", DEVICE_CONFIG, v);
  else LOG_ERR("DEVICE_CONFIG read failed");
  v = spi_read_register(GYRO_CONFIG0, IAM20380_CS_PIN);
  if (v >= 0) LOG_INF("GYRO_CONFIG0(0x%02X)=0x%02X", GYRO_CONFIG0, v);
  else LOG_ERR("GYRO_CONFIG0 read failed");
  v = spi_read_register(PWR_MGMT_0, IAM20380_CS_PIN);
  if (v >= 0) LOG_INF("PWR_MGMT_0(0x%02X)=0x%02X", PWR_MGMT_0, v);
  else LOG_ERR("PWR_MGMT_0 read failed");
#endif

#ifdef GYRO_LSM6DSO
  v = spi_read_register(CTRL1_XL, IAM20380_CS_PIN);
  if (v >= 0) LOG_INF("CTRL1_XL(0x%02X)=0x%02X", CTRL1_XL, v);
  else LOG_ERR("CTRL1_XL read failed");
  v = spi_read_register(CTRL2_G, IAM20380_CS_PIN);
  if (v >= 0) LOG_INF("CTRL2_G(0x%02X)=0x%02X", CTRL2_G, v);
  else LOG_ERR("CTRL2_G read failed");
  v = spi_read_register(CTRL4_C, IAM20380_CS_PIN);
  if (v >= 0) LOG_INF("CTRL4_C(0x%02X)=0x%02X", CTRL4_C, v);
  else LOG_ERR("CTRL4_C read failed");
#endif

#ifdef GYRO_LSM6DSV
  v = spi_read_register(CTRL1, IAM20380_CS_PIN);
  if (v >= 0) LOG_INF("CTRL1(0x%02X)=0x%02X", CTRL1, v);
  else LOG_ERR("CTRL1 read failed");
  v = spi_read_register(CTRL2, IAM20380_CS_PIN);
  if (v >= 0) LOG_INF("CTRL2(0x%02X)=0x%02X", CTRL2, v);
  else LOG_ERR("CTRL2 read failed");
  v = spi_read_register(CTRL6, IAM20380_CS_PIN);
  if (v >= 0) LOG_INF("CTRL6(0x%02X)=0x%02X", CTRL6, v);
  else LOG_ERR("CTRL6 read failed");
  v = spi_read_register(CTRL8, IAM20380_CS_PIN);
  if (v >= 0) LOG_INF("CTRL8(0x%02X)=0x%02X", CTRL8, v);
  else LOG_ERR("CTRL8 read failed");
#endif

  return true;
}
