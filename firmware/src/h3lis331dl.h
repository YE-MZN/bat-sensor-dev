#pragma once

#include <stdbool.h>
#include <stdint.h>

// CSを0Vにします。mainの先頭で呼んでください。
void h3lis331dl_init(void);

// 初期設定をします。
bool h3lis331dl_setup(void);

// センサーを無効化して消費電力を最低限にします。
bool h3lis331dl_sleep(void);

// センサーを有効化して、センサーのパラメータを設定します。
bool h3lis331dl_wakeup(uint8_t scale);

bool h3lis331dl_whoami(void);

typedef struct h3lis331dl_acceleration {
  int16_t x;
  int16_t y;
  int16_t z;
} h3lis331dl_acceleration_t;

h3lis331dl_acceleration_t h3lis331dl_get_acceleration(void);
