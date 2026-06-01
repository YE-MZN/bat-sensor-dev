#pragma once

#include <nrfx_spim.h>
#include <stdbool.h>

extern nrfx_spim_t spim_inst;

// 初期設定をします。
bool spi_setup(void);

bool spi_wakeup(void);

bool spi_sleep(void);

nrfx_err_t spi_transfer(const nrfx_spim_xfer_desc_t *xfer, int pin);

// 現在のSPIMモードを取得する。
nrf_spim_mode_t spi_get_mode(void);

// SPIMを再初期化してモードを変更する。
// 失敗時はfalseを返す。
bool spi_reconfigure_mode(nrf_spim_mode_t mode);

// 指定した address から uint8_t の値を読み取って返す。
// エラー時は -1 を返す。
int spi_read_register(uint8_t address, int pin);

bool spi_write_register(uint8_t address, uint8_t value, int pin);
