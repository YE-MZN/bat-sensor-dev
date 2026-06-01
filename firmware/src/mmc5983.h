#pragma once

#include <stdbool.h>
#include <stdint.h>

// CSを3.3Vにします。mainの先頭で呼んでください。
void mmc5983_init(void);

// 初期設定をします。
bool mmc5983_setup(void);

// センサーを無効化して消費電力を最低限にします。
bool mmc5983_sleep(void);

// センサーを有効化して、センサーのパラメータを設定します。
bool mmc5983_wakeup(uint8_t bw);

bool mmc5983_whoami(void);

typedef struct mmc5983_mag {
  uint16_t x;
  uint16_t y;
  uint16_t z;
} mmc5983_mag_t;

#define MMC5983_RAW_CENTER UINT16_C(32768)

// 地磁気データを1サンプル読み取る。
// 失敗時は false を返し、out は変更しない。
bool mmc5983_read_mag(mmc5983_mag_t *out);
