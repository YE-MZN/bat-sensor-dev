#include <SEGGER_RTT.h>
#include <math.h>
#include <nrfx_power.h>
#include <nrfx_spim.h>
#include <zephyr/device.h>
#include <zephyr/devicetree.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/types.h>

#include "boot_indicator.h"
#include "ble.h"
#include "gpio_pins.h"
#include "h3lis331dl.h"
#include "iam20380.h"
#include "mmc5983.h"
#include "spi.h"

LOG_MODULE_REGISTER(mznmaq);

static const uint32_t H3LIS_I2C_DELAY_US = 5;

static void stop_with_error(uint8_t code, const char *message) {
  LOG_ERR("%s", message);
  boot_indicator_set_error(code);
  k_sleep(K_FOREVER);
}

static void h3lis_i2c_delay(void) {
  k_busy_wait(H3LIS_I2C_DELAY_US);
}

static void h3lis_i2c_scl_release(void) {
  nrf_gpio_cfg_input(SCK_PIN, NRF_GPIO_PIN_PULLUP);
}

static void h3lis_i2c_sda_release(void) {
  nrf_gpio_cfg_input(MOSI_PIN, NRF_GPIO_PIN_PULLUP);
}

static void h3lis_i2c_scl_low(void) {
  nrf_gpio_cfg_output(SCK_PIN);
  nrf_gpio_pin_clear(SCK_PIN);
}

static void h3lis_i2c_sda_low(void) {
  nrf_gpio_cfg_output(MOSI_PIN);
  nrf_gpio_pin_clear(MOSI_PIN);
}

static bool h3lis_i2c_scl_read(void) {
  return nrf_gpio_pin_read(SCK_PIN) != 0;
}

static bool h3lis_i2c_sda_read(void) {
  return nrf_gpio_pin_read(MOSI_PIN) != 0;
}

static bool h3lis_i2c_clock_high(void) {
  h3lis_i2c_scl_release();
  for (int retry = 0; retry < 50; ++retry) {
    if (h3lis_i2c_scl_read()) {
      h3lis_i2c_delay();
      return true;
    }
    k_busy_wait(1);
  }
  return false;
}

static void h3lis_i2c_start(void) {
  h3lis_i2c_sda_release();
  h3lis_i2c_scl_release();
  h3lis_i2c_delay();
  h3lis_i2c_sda_low();
  h3lis_i2c_delay();
  h3lis_i2c_scl_low();
}

static void h3lis_i2c_stop(void) {
  h3lis_i2c_sda_low();
  h3lis_i2c_delay();
  h3lis_i2c_clock_high();
  h3lis_i2c_sda_release();
  h3lis_i2c_delay();
}

static bool h3lis_i2c_write_byte(uint8_t value, bool *acked) {
  for (int bit = 0; bit < 8; ++bit) {
    if ((value & 0x80U) != 0U) {
      h3lis_i2c_sda_release();
    } else {
      h3lis_i2c_sda_low();
    }

    h3lis_i2c_delay();
    if (!h3lis_i2c_clock_high()) {
      return false;
    }
    h3lis_i2c_scl_low();
    value <<= 1;
  }

  h3lis_i2c_sda_release();
  h3lis_i2c_delay();
  if (!h3lis_i2c_clock_high()) {
    return false;
  }
  *acked = !h3lis_i2c_sda_read();
  h3lis_i2c_scl_low();
  return true;
}

static bool h3lis_i2c_read_byte(uint8_t *value, bool ack) {
  uint8_t result = 0;

  h3lis_i2c_sda_release();
  for (int bit = 0; bit < 8; ++bit) {
    result <<= 1;
    h3lis_i2c_delay();
    if (!h3lis_i2c_clock_high()) {
      return false;
    }
    if (h3lis_i2c_sda_read()) {
      result |= 0x01U;
    }
    h3lis_i2c_scl_low();
  }

  if (ack) {
    h3lis_i2c_sda_low();
  } else {
    h3lis_i2c_sda_release();
  }

  h3lis_i2c_delay();
  if (!h3lis_i2c_clock_high()) {
    return false;
  }
  h3lis_i2c_scl_low();
  h3lis_i2c_sda_release();

  *value = result;
  return true;
}

static bool __attribute__((unused)) h3lis_i2c_probe_addr(uint8_t addr, uint8_t *whoami) {
  bool acked = false;
  uint8_t reg = 0x0F;

  h3lis_i2c_start();
  if (!h3lis_i2c_write_byte((uint8_t)((addr << 1) | 0x00U), &acked) || !acked) {
    h3lis_i2c_stop();
    return false;
  }

  if (!h3lis_i2c_write_byte(reg, &acked) || !acked) {
    h3lis_i2c_stop();
    return false;
  }

  h3lis_i2c_start();
  if (!h3lis_i2c_write_byte((uint8_t)((addr << 1) | 0x01U), &acked) || !acked) {
    h3lis_i2c_stop();
    return false;
  }

  if (!h3lis_i2c_read_byte(whoami, false)) {
    h3lis_i2c_stop();
    return false;
  }

  h3lis_i2c_stop();
  return true;
}

// Optional debug helper kept for manual bring-up; excluded from normal builds.
#if 0
static void h3lis_probe_i2c_mode(void) {
  uint8_t whoami_18 = 0;
  uint8_t whoami_19 = 0;
  bool found_18 = false;
  bool found_19 = false;

  LOG_INF("probing H3LIS over I2C on shared SCL/SDA");

  if (!spi_sleep()) {
    LOG_WRN("spi_sleep failed before H3LIS I2C probe");
  }

  nrf_gpio_pin_set(H3LIS331DL_CS_PIN);
  nrf_gpio_pin_set(IAM20380_CS_PIN);
#ifdef CONFIG_SOC_SERIES_NRF54LX
  nrf_gpio_pin_set(MMC5983_CS_PIN);
#endif

  h3lis_i2c_sda_release();
  h3lis_i2c_scl_release();
  h3lis_i2c_delay();

  found_18 = h3lis_i2c_probe_addr(0x18, &whoami_18);
  found_19 = h3lis_i2c_probe_addr(0x19, &whoami_19);

  LOG_INF("H3LIS I2C probe: addr=0x18 %s whoami=0x%02X", found_18 ? "ACK" : "NACK", whoami_18);
  LOG_INF("H3LIS I2C probe: addr=0x19 %s whoami=0x%02X", found_19 ? "ACK" : "NACK", whoami_19);

  if ((found_18 && whoami_18 == 0x32U) || (found_19 && whoami_19 == 0x32U)) {
    LOG_WRN("H3LIS is alive on I2C and is not entering SPI mode");
  }

  h3lis331dl_init();
  iam20380_init();
#ifdef CONFIG_SOC_SERIES_NRF54LX
  mmc5983_init();
#endif

  if (!spi_wakeup()) {
    LOG_ERR("spi_wakeup failed after H3LIS I2C probe");
    return;
  }

  h3lis331dl_setup();
  iam20380_setup();
}
#endif

static void log_sensor_ids(void) {
  int accel_id = spi_read_register(0x0F, H3LIS331DL_CS_PIN);
  int gyro_id = spi_read_register(0x0F, IAM20380_CS_PIN);

#ifdef CONFIG_SOC_SERIES_NRF54LX
  int mag_id = spi_read_register(0x2F, MMC5983_CS_PIN);
  LOG_INF("raw WHO_AM_I: accel=0x%02X gyro=0x%02X mag=0x%02X", accel_id,
          gyro_id, mag_id);
#else
  LOG_INF("raw WHO_AM_I: accel=0x%02X gyro=0x%02X", accel_id, gyro_id);
#endif

  // Prefer IMU (IAM20380 / LSM6 family) as the acceleration source.
  // Warn if IMU WHO_AM_I looks unexpected but continue startup.
  if (gyro_id != 0x70) {
    LOG_WRN("IMU WHO_AM_I unexpected: 0x%02X", gyro_id);
  }

#ifdef CONFIG_SOC_SERIES_NRF54LX
  if (mag_id != 0x30) {
    LOG_WRN("MMC5983 WHO_AM_I unexpected: 0x%02X", mag_id);
  }
#endif
}

int main(void) {
  SEGGER_RTT_Init();

  h3lis331dl_init();
  iam20380_init();
#ifdef CONFIG_SOC_SERIES_NRF54LX
  mmc5983_init();
#endif

  LOG_INF("main");
  LOG_INF("sensor probe + BLE/NUS event mode");

  boot_indicator_init();
  boot_indicator_set_booting();

  //
  // Initialize
  //

  k_msleep(100);

  //
  // Setup
  //

#ifdef CONFIG_SOC_SERIES_NRF52X
  LOG_INF("dcdcen:%d", nrf_power_dcdcen_get(NRF_POWER));
#endif
  LOG_INF("SCK_PIN %d", SCK_PIN);
  LOG_INF("MOSI_PIN %d", MOSI_PIN);
  LOG_INF("MISO_PIN %d", MISO_PIN);
  LOG_INF("H3LIS331DL_CS_PIN %d", H3LIS331DL_CS_PIN);
  LOG_INF("IAM20380_CS_PIN %d", IAM20380_CS_PIN);
  LOG_INF("MMC5983_CS_PIN %d", MMC5983_CS_PIN);

  LOG_INF("spi_setup");
  if (!spi_setup()) {
    stop_with_error(1, "spi_setup failed");
  }

  LOG_INF("spi_wakeup");
  if (!spi_wakeup()) {
    stop_with_error(2, "spi_wakeup failed");
  }

  LOG_INF("h3lis331dl_setup skipped (IMU-only)");
  // If you want to attempt optional H3LIS initialization without failing
  // startup, uncomment the following lines. By default we prefer the IMU
  // (IAM20380) as the accel source and continue even if external H3LIS
  // is not present/responding.
  // if (!h3lis331dl_setup()) {
  //   LOG_WRN("h3lis331dl_setup failed; continuing with IMU only");
  // }

  LOG_INF("iam20380_setup");
  if (!iam20380_setup()) {
    stop_with_error(4, "iam20380_setup failed");
  }

  k_msleep(10);

  log_sensor_ids();
  iam20380_dump_registers();

  if (!spi_sleep()) {
    stop_with_error(2, "spi_sleep failed before BLE start");
  }

  LOG_INF("nus_setup");
  if (!nus_setup()) {
    stop_with_error(1, "nus_setup failed");
  }

  LOG_INF("swing_start");
  if (!swing_start()) {
    LOG_ERR("swing_start failed");
    k_sleep(K_FOREVER);
  }

  LOG_INF("BLE/NUS event mode started");

  while (true) {
    k_sleep(K_FOREVER);
  }
}
