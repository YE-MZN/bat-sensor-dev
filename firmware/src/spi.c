#include "spi.h"
#include "gpio_pins.h"
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>


// 利用する SPIM の番号 (SPIM20 など) とピン割り当ては gpio_pins.h で指定


LOG_MODULE_REGISTER(spi);

nrfx_spim_t spim_inst = NRFX_SPIM_INSTANCE(SPIM_INST_IDX);

nrfx_spim_config_t spim_config = NRFX_SPIM_DEFAULT_CONFIG(SCK_PIN,
                                                          MOSI_PIN,
                                                          MISO_PIN,
                                                          NRF_SPIM_PIN_NOT_CONNECTED);

bool spi_setup(void) {
  LOG_INF("%s", __func__);

  spim_config.frequency = NRFX_KHZ_TO_HZ(250);

  spim_config.mode = NRF_SPIM_MODE_3;

  // spim_config.miso_pull = NRF_GPIO_PIN_PULLDOWN;
  // spim_config.miso_pull = NRF_GPIO_PIN_PULLUP;
  // spim_config.miso_pull = NRF_GPIO_PIN_NOPULL;

  return true;
}

bool spi_wakeup(void) {
  LOG_DBG("%s", __func__);

  nrfx_err_t status = nrfx_spim_init(&spim_inst, &spim_config, NULL, NULL);
  if (status != NRFX_SUCCESS) {
    LOG_ERR("nrfx_spim_init status: %d", status);
    return false;
  }

  return true;
}

bool spi_sleep(void) {
  LOG_DBG("%s", __func__);

  nrfx_spim_abort(&spim_inst);
  nrfx_spim_uninit(&spim_inst);
  return true;
}

nrf_spim_mode_t spi_get_mode(void) {
  return spim_config.mode;
}

bool spi_reconfigure_mode(nrf_spim_mode_t mode) {
  if (spim_config.mode == mode) {
    return true;
  }

  nrfx_spim_abort(&spim_inst);
  nrfx_spim_uninit(&spim_inst);

  spim_config.mode = mode;
  nrfx_err_t status = nrfx_spim_init(&spim_inst, &spim_config, NULL, NULL);
  if (status != NRFX_SUCCESS) {
    LOG_ERR("spi_reconfigure_mode failed: mode=%d status=%d", mode, status);
    return false;
  }

  return true;
}

nrfx_err_t spi_transfer(const nrfx_spim_xfer_desc_t *xfer, int pin) {
  nrf_gpio_pin_clear(pin);
  k_busy_wait(1);

  nrfx_err_t err = nrfx_spim_xfer(&spim_inst, xfer, 0);

  k_busy_wait(1);
  nrf_gpio_pin_set(pin);

  if (err != NRFX_SUCCESS) {
    LOG_ERR("nrfx_spim_xfer error: %d", err);
  }

  return err;
}

int spi_read_register(uint8_t address, int pin) {
  uint8_t tx_buf[1] = {address | 0x80};
  uint8_t rx_buf[2];

  nrfx_spim_xfer_desc_t desc = NRFX_SPIM_XFER_TRX(tx_buf, sizeof(tx_buf), rx_buf, sizeof(rx_buf));
  nrfx_err_t status = spi_transfer(&desc, pin);
  if (status != NRFX_SUCCESS) {
    LOG_ERR("spi_read_register error: address:0x%02X status:%d", address, status);
    return -1;
  }

  return rx_buf[1];
}

bool spi_write_register(uint8_t address, uint8_t value, int pin) {
  uint8_t tx_buf[2] = {address, value};

  nrfx_spim_xfer_desc_t desc = NRFX_SPIM_XFER_TX(tx_buf, sizeof(tx_buf));
  nrfx_err_t status = spi_transfer(&desc, pin);
  if (status != NRFX_SUCCESS) {
    LOG_ERR("spi_write_register error: address:0x%02X value:0x%02X status:%d", address, value, status);
    return false;
  }

  return true;
}
