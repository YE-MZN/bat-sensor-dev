#pragma once

#include <stdbool.h>
#include <stdint.h>

// #define GYRO_IAM20380
// #define GYRO_ICM42670
// #define GYRO_LSM6DSO
#define GYRO_LSM6DSV

// #define USE_GYRO_SLEEP

// CSを3.3Vにします。mainの先頭で呼んでください。
void iam20380_init(void);

// 初期設定をします。
bool iam20380_setup(void);

// センサーを無効化して消費電力を最低限にします。
bool iam20380_sleep(void);

// センサーを有効化して、センサーのパラメータを設定します。
bool iam20380_wakeup(uint8_t scale);

bool iam20380_whoami(void);

static inline bool iam20380_has_acceleration(void) {
#if defined(GYRO_LSM6DSO) || defined(GYRO_LSM6DSV)
  return true;
#else
  return false;
#endif
}

typedef struct iam20380_acceleration {
  int16_t x;
  int16_t y;
  int16_t z;
} iam20380_acceleration_t;

iam20380_acceleration_t iam20380_read_acceleration(void);

typedef struct iam20380_gyro {
  int16_t temperature;
  int16_t x;
  int16_t y;
  int16_t z;
} iam20380_gyro_t;

iam20380_gyro_t iam20380_read_gyro(void);
bool iam20380_dump_registers(void);
