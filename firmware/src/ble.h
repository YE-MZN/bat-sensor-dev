#pragma once

#include <zephyr/bluetooth/bluetooth.h>
#include <zephyr/bluetooth/gatt.h>
#include <zephyr/bluetooth/uuid.h>

#include "flags.h"

#define BLE_CHUNK_SIZE 200
#define BLE_MAGIC 0xA5A5A5A5

// Sensor model identifiers included in the BLE header (header.sensor_model_id)
#define SENSOR_MODEL_UNKNOWN 0
#define SENSOR_MODEL_H3LIS331DL 1
#define SENSOR_MODEL_IAM20380_LSM6DSV 2
#define SENSOR_MODEL_MMC5983 3

// Event mode constants
#define EVENT_SAMPLING_HZ         960
#define EVENT_PRE_TRIGGER_MS      1800
#define EVENT_POST_TRIGGER_MS     200
#define EVENT_PRE_TRIGGER_FRAMES  ((EVENT_SAMPLING_HZ * EVENT_PRE_TRIGGER_MS) / 1000)
#define EVENT_POST_TRIGGER_FRAMES ((EVENT_SAMPLING_HZ * EVENT_POST_TRIGGER_MS) / 1000)
#define EVENT_TOTAL_FRAMES        (EVENT_PRE_TRIGGER_FRAMES + EVENT_POST_TRIGGER_FRAMES)
#define EVENT_TOTAL_MS            (EVENT_PRE_TRIGGER_MS + EVENT_POST_TRIGGER_MS)

enum ble_flags {
  ble_flags_enable_temperature = 1 << 0,
};

typedef struct ble_header {
  uint32_t magic;
  uint32_t length;
  uint32_t flags;
  uint32_t event_seq;
  uint32_t t0_ms;
  // Optional: identifies the accel sensor model (SENSOR_MODEL_*)
  uint32_t sensor_model_id;
  // Optional: accel scale in micro-g per LSB (µg/LSB). 0 == unknown.
  uint32_t accel_ug_per_lsb;
} ble_header_t;

typedef struct ble_frame {
  int16_t acceleration_x;
  int16_t acceleration_y;
  int16_t acceleration_z;
  int16_t gyro_x;
  int16_t gyro_y;
  int16_t gyro_z;
  uint16_t mag_x;
  uint16_t mag_y;
  uint16_t mag_z;
#ifdef ENABLE_TEMPERATURE
  int16_t temperature;
#endif
} ble_frame_t;

bool nus_setup(void);

// Start event mode: continuous sampling + impact trigger
bool swing_start(void);
