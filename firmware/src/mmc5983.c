#include "mmc5983.h"
#include "flags.h"
#include "gpio_pins.h"
#include "spi.h"
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>

LOG_MODULE_REGISTER(mmc5983);

static const int CTRL0 = 0x09;
static const int CTRL1 = 0x0A;
static const int CTRL2 = 0x0B;
[[maybe_unused]] static const int CTRL3 = 0x0C;

static bool whoami_diag_logged = false;
static const uint32_t MMC5983_I2C_DELAY_US = 5;

static void mmc5983_i2c_delay(void) {
  k_busy_wait(MMC5983_I2C_DELAY_US);
}

static void mmc5983_i2c_scl_release(void) {
  nrf_gpio_cfg_input(SCK_PIN, NRF_GPIO_PIN_PULLUP);
}

static void mmc5983_i2c_sda_release(void) {
  nrf_gpio_cfg_input(MOSI_PIN, NRF_GPIO_PIN_PULLUP);
}

static void mmc5983_i2c_scl_low(void) {
  nrf_gpio_cfg_output(SCK_PIN);
  nrf_gpio_pin_clear(SCK_PIN);
}

static void mmc5983_i2c_sda_low(void) {
  nrf_gpio_cfg_output(MOSI_PIN);
  nrf_gpio_pin_clear(MOSI_PIN);
}

static bool mmc5983_i2c_scl_read(void) {
  return nrf_gpio_pin_read(SCK_PIN) != 0;
}

static bool mmc5983_i2c_sda_read(void) {
  return nrf_gpio_pin_read(MOSI_PIN) != 0;
}

static bool mmc5983_i2c_clock_high(void) {
  mmc5983_i2c_scl_release();
  for (int retry = 0; retry < 50; ++retry) {
    if (mmc5983_i2c_scl_read()) {
      mmc5983_i2c_delay();
      return true;
    }
    k_busy_wait(1);
  }
  return false;
}

static void mmc5983_i2c_start(void) {
  mmc5983_i2c_sda_release();
  mmc5983_i2c_scl_release();
  mmc5983_i2c_delay();
  mmc5983_i2c_sda_low();
  mmc5983_i2c_delay();
  mmc5983_i2c_scl_low();
}

static void mmc5983_i2c_stop(void) {
  mmc5983_i2c_sda_low();
  mmc5983_i2c_delay();
  mmc5983_i2c_clock_high();
  mmc5983_i2c_sda_release();
  mmc5983_i2c_delay();
}

static bool mmc5983_i2c_write_byte(uint8_t value, bool *acked) {
  for (int bit = 0; bit < 8; ++bit) {
    if ((value & 0x80U) != 0U) {
      mmc5983_i2c_sda_release();
    } else {
      mmc5983_i2c_sda_low();
    }

    mmc5983_i2c_delay();
    if (!mmc5983_i2c_clock_high()) {
      return false;
    }
    mmc5983_i2c_scl_low();
    value <<= 1;
  }

  mmc5983_i2c_sda_release();
  mmc5983_i2c_delay();
  if (!mmc5983_i2c_clock_high()) {
    return false;
  }
  *acked = !mmc5983_i2c_sda_read();
  mmc5983_i2c_scl_low();
  return true;
}

static bool mmc5983_i2c_read_byte(uint8_t *value, bool ack) {
  uint8_t result = 0;

  mmc5983_i2c_sda_release();
  for (int bit = 0; bit < 8; ++bit) {
    result <<= 1;
    mmc5983_i2c_delay();
    if (!mmc5983_i2c_clock_high()) {
      return false;
    }
    if (mmc5983_i2c_sda_read()) {
      result |= 0x01U;
    }
    mmc5983_i2c_scl_low();
  }

  if (ack) {
    mmc5983_i2c_sda_low();
  } else {
    mmc5983_i2c_sda_release();
  }

  mmc5983_i2c_delay();
  if (!mmc5983_i2c_clock_high()) {
    return false;
  }
  mmc5983_i2c_scl_low();
  mmc5983_i2c_sda_release();

  *value = result;
  return true;
}

static bool mmc5983_i2c_probe_addr(uint8_t addr, uint8_t reg, uint8_t *value) {
  bool acked = false;

  mmc5983_i2c_start();
  if (!mmc5983_i2c_write_byte((uint8_t)((addr << 1) | 0x00U), &acked) ||
      !acked) {
    mmc5983_i2c_stop();
    return false;
  }

  if (!mmc5983_i2c_write_byte(reg, &acked) || !acked) {
    mmc5983_i2c_stop();
    return false;
  }

  mmc5983_i2c_start();
  if (!mmc5983_i2c_write_byte((uint8_t)((addr << 1) | 0x01U), &acked) ||
      !acked) {
    mmc5983_i2c_stop();
    return false;
  }

  if (!mmc5983_i2c_read_byte(value, false)) {
    mmc5983_i2c_stop();
    return false;
  }

  mmc5983_i2c_stop();
  return true;
}

static void mmc5983_log_i2c_probe_diag(void) {
  nrf_spim_mode_t original_mode = spi_get_mode();

  if (!spi_sleep()) {
    LOG_WRN("MMC5983 diag i2c-probe: failed to stop SPI");
    return;
  }

  // Keep all sensor CS lines deasserted while probing SDA/SCL.
  nrf_gpio_pin_set(H3LIS331DL_CS_PIN);
  nrf_gpio_pin_set(IAM20380_CS_PIN);
  nrf_gpio_pin_set(MMC5983_CS_PIN);

  uint8_t whoami_30 = 0;
  uint8_t whoami_31 = 0;
  bool ack_30 = mmc5983_i2c_probe_addr(0x30, 0x2F, &whoami_30);
  bool ack_31 = mmc5983_i2c_probe_addr(0x31, 0x2F, &whoami_31);

  LOG_WRN(
      "MMC5983 diag i2c-probe: addr=0x30 %s whoami=0x%02X, addr=0x31 %s whoami=0x%02X",
      ack_30 ? "ACK" : "NACK", whoami_30, ack_31 ? "ACK" : "NACK",
      whoami_31);

  if (!spi_wakeup()) {
    LOG_ERR("MMC5983 diag i2c-probe: failed to restart SPI");
    return;
  }

  if (!spi_reconfigure_mode(original_mode)) {
    LOG_ERR("MMC5983 diag i2c-probe: failed to restore mode=%u", original_mode);
  }
}

static void mmc5983_log_mode_sweep_diag(void) {
  static const nrf_spim_mode_t modes[] = {
      NRF_SPIM_MODE_0,
      NRF_SPIM_MODE_1,
      NRF_SPIM_MODE_2,
      NRF_SPIM_MODE_3,
  };

  nrf_spim_mode_t original_mode = spi_get_mode();

  for (size_t i = 0; i < ARRAY_SIZE(modes); ++i) {
    nrf_spim_mode_t mode = modes[i];
    if (!spi_reconfigure_mode(mode)) {
      LOG_WRN("MMC5983 diag mode-sweep: mode=%u reconfigure failed", mode);
      continue;
    }

    int whoami = spi_read_register(0x2F, MMC5983_CS_PIN);
    LOG_WRN("MMC5983 diag mode-sweep: mode=%u whoami=0x%02X", mode, whoami);
  }

  if (!spi_reconfigure_mode(original_mode)) {
    LOG_ERR("MMC5983 diag mode-sweep: failed to restore mode=%u", original_mode);
  }
}

static void mmc5983_probe_cs_line(int cs_pin) {
  int reg_2f = spi_read_register(0x2F, cs_pin);
  int reg_0f = spi_read_register(0x0F, cs_pin);

  LOG_WRN("MMC5983 diag cs-probe: cs_pin=%d reg2F=0x%02X reg0F=0x%02X",
          cs_pin, reg_2f, reg_0f);
}

static void mmc5983_log_whoami_diag_once(int whoami_value) {
  if (whoami_diag_logged) {
    return;
  }
  whoami_diag_logged = true;

  // GPIO readback helps detect wrong pin mapping or electrical contention.
  uint32_t cs_idle = nrf_gpio_pin_read(MMC5983_CS_PIN);
  nrf_gpio_pin_clear(MMC5983_CS_PIN);
  k_busy_wait(2);
  uint32_t cs_low = nrf_gpio_pin_read(MMC5983_CS_PIN);
  nrf_gpio_pin_set(MMC5983_CS_PIN);
  k_busy_wait(2);
  uint32_t cs_high = nrf_gpio_pin_read(MMC5983_CS_PIN);

  uint32_t miso_idle = nrf_gpio_pin_read(MISO_PIN);

  uint8_t tx2[2] = {(uint8_t)(0x2F | 0x80), 0x00};
  uint8_t rx2[2] = {0};
  nrfx_spim_xfer_desc_t whoami_2b =
      NRFX_SPIM_XFER_TRX(tx2, sizeof(tx2), rx2, sizeof(rx2));
  nrfx_err_t err2 = spi_transfer(&whoami_2b, MMC5983_CS_PIN);

  // Some devices place valid read data one byte later; probe that pattern too.
  uint8_t tx3[3] = {(uint8_t)(0x2F | 0x80), 0x00, 0x00};
  uint8_t rx3[3] = {0};
  nrfx_spim_xfer_desc_t whoami_3b =
      NRFX_SPIM_XFER_TRX(tx3, sizeof(tx3), rx3, sizeof(rx3));
  nrfx_err_t err3 = spi_transfer(&whoami_3b, MMC5983_CS_PIN);

  int iam_whoami = spi_read_register(0x0F, IAM20380_CS_PIN);

  const char *err2_text = (err2 == NRFX_SUCCESS) ? "success" : "failed";
  const char *err3_text = (err3 == NRFX_SUCCESS) ? "success" : "failed";

  LOG_WRN(
      "MMC5983 diag: cs(pin=%d idle=%u low=%u high=%u) miso_idle=%u "
      "whoami=0x%02X 2B(%s err=0x%08X rx=[0x%02X 0x%02X]) "
      "3B(%s err=0x%08X rx=[0x%02X 0x%02X 0x%02X]) iam_whoami=0x%02X",
      MMC5983_CS_PIN, cs_idle, cs_low, cs_high, miso_idle, whoami_value,
      err2_text, err2, rx2[0], rx2[1], err3_text, err3, rx3[0], rx3[1],
      rx3[2], iam_whoami);

  // Probe existing CS lines to detect accidental CS miswiring.
  mmc5983_probe_cs_line(MMC5983_CS_PIN);
  mmc5983_probe_cs_line(IAM20380_CS_PIN);
  mmc5983_probe_cs_line(H3LIS331DL_CS_PIN);

  // Probe different SPI modes to detect CPOL/CPHA mismatch.
  mmc5983_log_mode_sweep_diag();

  // Probe I2C addresses to check if the sensor is alive but in I2C mode.
  mmc5983_log_i2c_probe_diag();

  if (whoami_value == 0xFF && rx2[0] == 0xFF && rx2[1] == 0xFF &&
      rx3[0] == 0xFF && rx3[1] == 0xFF && rx3[2] == 0xFF) {
    LOG_WRN(
        "MMC5983 diag hint: bus reads all-0xFF (open MISO / CS not reaching sensor / sensor unpowered)");
  }
}

/* ----------------------------------------------------------------------- *
 * I2C bit-bang register access  (SPIM must already be stopped by caller)
 * SCK_PIN = SCL,  MOSI_PIN = SDA,  sensor I2C addr = 0x30
 * ----------------------------------------------------------------------- */
#define MMC5983_I2C_ADDR 0x30U

static int mmc5983_i2c_read_reg(uint8_t reg) {
  uint8_t value = 0;
  if (!mmc5983_i2c_probe_addr(MMC5983_I2C_ADDR, reg, &value)) {
    return -1;
  }
  return (int)value;
}

static bool mmc5983_i2c_write_reg(uint8_t reg, uint8_t data) {
  bool acked;
  bool ok = true;

  mmc5983_i2c_start();
  if (!mmc5983_i2c_write_byte((uint8_t)(MMC5983_I2C_ADDR << 1U), &acked) ||
      !acked) {
    ok = false;
    goto done;
  }
  if (!mmc5983_i2c_write_byte(reg, &acked) || !acked) {
    ok = false;
    goto done;
  }
  if (!mmc5983_i2c_write_byte(data, &acked) || !acked) {
    ok = false;
    goto done;
  }
done:
  mmc5983_i2c_stop();
  return ok;
}

static bool mmc5983_i2c_read_multi(uint8_t start_reg, uint8_t *buf,
                                   size_t len) {
  bool acked;
  bool ok = true;

  mmc5983_i2c_start();
  if (!mmc5983_i2c_write_byte((uint8_t)(MMC5983_I2C_ADDR << 1U), &acked) ||
      !acked) {
    ok = false;
    goto done;
  }
  if (!mmc5983_i2c_write_byte(start_reg, &acked) || !acked) {
    ok = false;
    goto done;
  }
  mmc5983_i2c_start();
  if (!mmc5983_i2c_write_byte((uint8_t)((MMC5983_I2C_ADDR << 1U) | 1U),
                               &acked) ||
      !acked) {
    ok = false;
    goto done;
  }
  for (size_t i = 0; i < len; i++) {
    bool is_last = (i == len - 1U);
    if (!mmc5983_i2c_read_byte(&buf[i], !is_last)) {
      ok = false;
      goto done;
    }
  }
done:
  mmc5983_i2c_stop();
  return ok;
}

void mmc5983_init(void) {
  nrf_gpio_cfg_output(MMC5983_CS_PIN);
  nrf_gpio_pin_set(MMC5983_CS_PIN);
}

bool mmc5983_setup(void) {
  LOG_INF("%s", __func__);

  nrf_gpio_pin_set(H3LIS331DL_CS_PIN);
  nrf_gpio_pin_set(IAM20380_CS_PIN);
  nrf_gpio_pin_set(MMC5983_CS_PIN);
  if (!spi_sleep()) {
    return false;
  }

  int whoami = mmc5983_i2c_read_reg(0x2F);
  if (whoami != 0x30) {
    (void)spi_wakeup();
    mmc5983_log_whoami_diag_once(whoami);
    LOG_ERR("WHO_AM_I returned: 0x%02X (expected: 0x30)", whoami);
    return false;
  }

  LOG_INF("mmc5983_setup: sensor detected via I2C (addr=0x30)");

  // Disable Continuous Measurement Mode
  bool ok = mmc5983_i2c_write_reg(
      CTRL2,
      0                // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0b000 << 5 // CM_Freq[2:0] (000: Continuous Measurement Mode is off)
          | 0b0 << 4   // Cmm_en (0: Continuous Measurement Mode disabled)
          | 0b000 << 1 // Prd_set[2:0] (000: 1)
          | 0b0 << 0); // BEn_prd_set (0: Disable the feature of periodic set)

  (void)spi_wakeup();
  return ok;
}

bool mmc5983_sleep(void) {
  LOG_INF("%s", __func__);

  nrf_gpio_pin_set(H3LIS331DL_CS_PIN);
  nrf_gpio_pin_set(IAM20380_CS_PIN);
  nrf_gpio_pin_set(MMC5983_CS_PIN);
  if (!spi_sleep()) {
    return false;
  }

  bool ok = mmc5983_i2c_write_reg(
      CTRL1,
      0                // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 7     // zero
          | 0b00 << 5  // zero
          | 0b11 << 3  // YZ-inhibit (1: disable Y and Z channels)
          | 0b1 << 2   // X-inhibit (1: disable X channel)
          | 0b11 << 0); // BW[1:0]

  (void)spi_wakeup();
  return ok;
}

bool mmc5983_wakeup(uint8_t bw) {
  LOG_INF("%s", __func__);

  nrf_gpio_pin_set(H3LIS331DL_CS_PIN);
  nrf_gpio_pin_set(IAM20380_CS_PIN);
  nrf_gpio_pin_set(MMC5983_CS_PIN);
  if (!spi_sleep()) {
    return false;
  }

  bool ok = mmc5983_i2c_write_reg(
      CTRL1,
      0               // Use 0 on the first line to keep the bit flag indentation consistent.
          | 0 << 7    // zero
          | 0b00 << 5 // zero
          | 0b00 << 3 // YZ-inhibit (0: enable Y and Z channels)
          | 0b0 << 2  // X-inhibit (0: enable X channel)
          | bw << 0); // BW[1:0] (11: 0.5ms, 800Hz)

  /* read_mag() 内で TM_M をセットするため、ここでは不要 */
  (void)spi_wakeup();
  return ok;
}

bool mmc5983_whoami(void) {
  const int WHO_AM_I_REG = 0x2F;
  const int WHO_AM_I_VAL_MMC5983 = 0x30;

  nrf_gpio_pin_set(H3LIS331DL_CS_PIN);
  nrf_gpio_pin_set(IAM20380_CS_PIN);
  nrf_gpio_pin_set(MMC5983_CS_PIN);
  if (!spi_sleep()) {
    return false;
  }

  int value = mmc5983_i2c_read_reg(WHO_AM_I_REG);
  bool ok = (value == WHO_AM_I_VAL_MMC5983);

  (void)spi_wakeup();

  if (!ok) {
    mmc5983_log_whoami_diag_once(value);
    LOG_ERR("WHO_AM_I returned: 0x%02X (expected: 0x%02X)",
            value,
            WHO_AM_I_VAL_MMC5983);
  }

  return ok;
}

bool mmc5983_read_mag(mmc5983_mag_t *out) {
  if (out == NULL) {
    return false;
  }

  nrf_gpio_pin_set(H3LIS331DL_CS_PIN);
  nrf_gpio_pin_set(IAM20380_CS_PIN);
  nrf_gpio_pin_set(MMC5983_CS_PIN);
  if (!spi_sleep()) {
    return false;
  }

  /* TM_M をセット → 変換待機 → 読み取り (SPIM 停止中に完結) */
  if (!mmc5983_i2c_write_reg(
          CTRL0,
          0
              | 0 << 7  // zero
              | 0 << 6  // OTP_Read
              | 0 << 5  // Auto_SR_en
              | 0 << 4  // Reset
              | 0 << 3  // Set
              | 0 << 2  // INT_meas_done_en
              | 0 << 1  // TM_T
              | 1 << 0  // TM_M
          )) {
    LOG_WRN("mmc5983_read_mag: TM_M write failed");
    (void)spi_wakeup();
    return false;
  }
  /* BW=0b11 の変換時間は 0.5 ms。余裕を持って 1 ms 待機 */
  k_busy_wait(1000);

  /* MAG_XOUT_H..MAG_ZOUT_L (regs 0x00-0x05) via I2C burst read */
  uint8_t buf[6] = {0};
  if (!mmc5983_i2c_read_multi(0x00, buf, 6)) {
    LOG_WRN("mmc5983_read_mag: i2c_read_multi failed");
    (void)spi_wakeup();
    return false;
  }

  mmc5983_mag_t result;
  result.x = (uint16_t)((buf[0] << 8) | buf[1]);
  result.y = (uint16_t)((buf[2] << 8) | buf[3]);
  result.z = (uint16_t)((buf[4] << 8) | buf[5]);

  /* 通信破綻時に出やすい all-0 / all-1 は無効とみなす */
  if ((result.x == 0U && result.y == 0U && result.z == 0U) ||
      (result.x == UINT16_MAX && result.y == UINT16_MAX &&
       result.z == UINT16_MAX)) {
    LOG_WRN("mmc5983_read_mag: invalid (all-0 or all-FF) x=%u y=%u z=%u",
            result.x, result.y, result.z);
    (void)spi_wakeup();
    return false;
  }

  (void)spi_wakeup();
  *out = result;
  return true;
}
