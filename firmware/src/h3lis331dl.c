#include "h3lis331dl.h"
#include "gpio_pins.h"
#include "spi.h"
#include <zephyr/init.h>
#include <zephyr/logging/log.h>

LOG_MODULE_REGISTER(h3lis331dl);

static const int CTRL_REG1 = 0x20;
static const int CTRL_REG2 = 0x21;
static const int CTRL_REG4 = 0x23;

static int h3lis331dl_early_init(void) {
  nrf_gpio_cfg_output(H3LIS331DL_CS_PIN);
  nrf_gpio_pin_clear(H3LIS331DL_CS_PIN);
  return 0;
}

SYS_INIT(h3lis331dl_early_init, PRE_KERNEL_1, 0);

void h3lis331dl_init(void) {
  nrf_gpio_cfg_output(H3LIS331DL_CS_PIN);
  nrf_gpio_pin_clear(H3LIS331DL_CS_PIN);
}

bool h3lis331dl_setup(void) {
  LOG_INF("%s", __func__);

  nrf_gpio_pin_set(H3LIS331DL_CS_PIN);
  return true;
}

bool h3lis331dl_sleep(void) {
  LOG_INF("%s", __func__);

  if (!h3lis331dl_whoami()) {
    return false;
  }

  if (!spi_write_register(CTRL_REG1, 0x00, H3LIS331DL_CS_PIN)) {
    LOG_ERR("h3lis331dl_sleep failed");
    return false;
  }

  return true;
}

bool h3lis331dl_wakeup(uint8_t scale) {
  LOG_INF("%s", __func__);

  if (!h3lis331dl_whoami()) {
    return false;
  }

  //
  // Set CTRL_REG1
  //

  LOG_INF("Set CTRL_REG1");

  // CTRL_REG1: PM2 PM1 PM0 DR1 DR0 Zen Yen Xen
  if (!spi_write_register(
          CTRL_REG1,
          0                               // Use 0 on the first line to keep the bit flag indentation consistent.
              | 1 << 4 | 1 << 3           // ODR: 1000 Hz (DR1 DR0 == 11)
              | 0 << 7 | 0 << 6 | 1 << 5  // Power mode: Normal (PM2 PM1 PM0 == 001)
              | 1 << 2 | 1 << 1 | 1 << 0, // XYZ enabled (Zen Yen Xen == 111)
          H3LIS331DL_CS_PIN)) {
    return false;
  }

  //
  // Set CTRL_REG2
  //

  LOG_INF("Set CTRL_REG2");

  // CTRL_REG2: BOOT HPM1 HPM0 FDS HPen2 HPen1 HPCF1 HPCF0
  if (!spi_write_register(
          CTRL_REG2,
          0x00,
          H3LIS331DL_CS_PIN)) {
    return false;
  }

  //
  // Set CTRL_REG4
  //

  LOG_INF("Set CTRL_REG4");

  // CTRL_REG4: BDU BLE FS1 FS0 0 0 0 SIM
  if (!spi_write_register(
          CTRL_REG4,
          0                              // Use 0 on the first line to keep the bit flag indentation consistent.
              | 1 << 7                   // Block data update: 読み込み中にデータが更新されないようにBDUを有効にします。
              | 0 << 6                   // Little endian
              | scale << 4               // Full scale selection
              | 0 << 3 | 0 << 2 | 0 << 1 // zero
              | 0 << 0,                  // SPI serial interface mode (4-wire interface)
          H3LIS331DL_CS_PIN)) {
    return false;
  }

  return true;
}

bool h3lis331dl_whoami(void) {
  const int WHO_AM_I_REG = 0x0F;
  const int WHO_AM_I_VAL = 0x32;

  int value = spi_read_register(WHO_AM_I_REG, H3LIS331DL_CS_PIN);
  if (value != WHO_AM_I_VAL) {
    LOG_ERR("WHO_AM_I returned: 0x%02X (expected: 0x%02X)", value, WHO_AM_I_VAL);
    return false;
  }

  return true;
}

h3lis331dl_acceleration_t h3lis331dl_get_acceleration(void) {
  h3lis331dl_acceleration_t result = {0, 0, 0};
  uint8_t tx_buf[7] = {0x28 | 0x80 | 0x40}; // Read command with auto-increment
  uint8_t rx_buf[7] = {0};                  // 1バイト目はゴミ、2〜7バイトが実データ
  static uint32_t suspicious_pattern_count = 0;

  nrfx_spim_xfer_desc_t desc = NRFX_SPIM_XFER_TRX(tx_buf, sizeof(tx_buf), rx_buf, sizeof(rx_buf));
  nrfx_err_t status = spi_transfer(&desc, H3LIS331DL_CS_PIN);
  if (status == NRFX_SUCCESS) {
    bool all_ff = true;
    bool all_00 = true;
    for (int i = 1; i <= 6; i++) {
      all_ff = all_ff && (rx_buf[i] == 0xFF);
      all_00 = all_00 && (rx_buf[i] == 0x00);
    }

    if (all_ff || all_00) {
      suspicious_pattern_count++;
      if (suspicious_pattern_count == 1 || (suspicious_pattern_count % 200) == 0) {
        LOG_WRN("H3LIS suspicious raw pattern #%u: %02X %02X %02X %02X %02X %02X",
                suspicious_pattern_count,
                rx_buf[1], rx_buf[2], rx_buf[3], rx_buf[4], rx_buf[5], rx_buf[6]);
      }
    } else {
      suspicious_pattern_count = 0;
    }

    result.x = (rx_buf[2] << 8) | rx_buf[1];
    result.y = (rx_buf[4] << 8) | rx_buf[3];
    result.z = (rx_buf[6] << 8) | rx_buf[5];

    // H3LIS331DL Application note に以下の記載があるので4ビットシフトする。
    //
    // > Acceleration data are represented as 16-bit numbers and are left-justified (12-bit format).
    // > https://www.st.com/resource/en/application_note/an5881-h3lis331dl-highg-400-g-full-scale-lowpower-3axis-digital-accelerometer-stmicroelectronics.pdf

    result.x >>= 4;
    result.y >>= 4;
    result.z >>= 4;
  }

  return result;
}
