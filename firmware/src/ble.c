#include <bluetooth/services/nus.h>
#include <inttypes.h>
#include <zephyr/devicetree.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/settings/settings.h>

#include "ble.h"
#include "boot_indicator.h"
#include "h3lis331dl.h"
#include "iam20380.h"
#include "mmc5983.h"
#include "spi.h"
#include "uicr.h"

LOG_MODULE_REGISTER(ble);

/*
 * Local debug: enable to print raw samples, energy and trigger events to RTT
 * and allow trigger detection even when BLE notifications are not enabled.
 * This is intended for temporary debugging; keep commented-out in production.
 */
/* #define ENABLE_LOCAL_TRIGGER_LOG */

#define ACCEL_CANDIDATE_WINDOW_THRESHOLD UINT64_C(6000000)
#define ACCEL_CANDIDATE_INSTANT_PEAK_THRESHOLD UINT64_C(2500000)
#define ACCEL_CANDIDATE_CREST_FACTOR 2
#define ACCEL_CANDIDATE_RISE_FACTOR 2
#define ACCEL_CANDIDATE_RISE_MIN_DELTA UINT64_C(500000)
#define ACCEL_CANDIDATE_HOLD_SAMPLES 5
#define GYRO_CONFIRM_WINDOW_THRESHOLD UINT64_C(60000000)
#define GYRO_CONFIRM_INSTANT_PEAK_THRESHOLD UINT64_C(25000000)
#define GYRO_CONFIRM_CREST_FACTOR 2
#define GYRO_CONFIRM_RISE_FACTOR 2
#define GYRO_CONFIRM_RISE_MIN_DELTA UINT64_C(8000000)
#define EVENT_TRIGGER_REARM_THRESHOLD (ACCEL_CANDIDATE_WINDOW_THRESHOLD / 4)
#define EVENT_COOLDOWN_MS 500
#define EVENT_COOLDOWN_FRAMES ((EVENT_SAMPLING_HZ * EVENT_COOLDOWN_MS) / 1000)
#define SEND_LED_COOLDOWN_BLINK_MS 500
#define EVENT_TRIGGER_HP_DIVISOR 8
#define EVENT_TRIGGER_ENERGY_WINDOW_SAMPLES 4
#define MAG_READ_FAILURE_DISABLE_THRESHOLD 32

#define EVENT_SAMPLING_PERIOD_TICKS_FLOOR                                     \
  (CONFIG_SYS_CLOCK_TICKS_PER_SEC / EVENT_SAMPLING_HZ)
#define EVENT_SAMPLING_PERIOD_TICKS_REM                                       \
  (CONFIG_SYS_CLOCK_TICKS_PER_SEC % EVENT_SAMPLING_HZ)

#if EVENT_SAMPLING_PERIOD_TICKS_FLOOR == 0
#error "EVENT_SAMPLING_HZ exceeds kernel tick rate"
#endif

#if DT_NODE_HAS_STATUS(DT_ALIAS(led0), okay)
static const struct gpio_dt_spec send_led =
    GPIO_DT_SPEC_GET(DT_ALIAS(led0), gpios);
#define SEND_LED_AVAILABLE 1
#else
#define SEND_LED_AVAILABLE 0
#endif

enum event_capture_state {
  event_capture_state_armed,
  event_capture_state_post_trigger,
  event_capture_state_cooldown,
};

enum send_led_state {
  send_led_state_ready,
  send_led_state_cooldown,
  send_led_state_send,
};

enum accel_source {
  accel_source_none,
  accel_source_h3lis,
  accel_source_imu,
};

struct hf_energy_filter_state {
  bool highpass_valid;
  int32_t lowpass_x;
  int32_t lowpass_y;
  int32_t lowpass_z;
  uint32_t energy_window[EVENT_TRIGGER_ENERGY_WINDOW_SAMPLES];
  uint8_t energy_index;
  uint8_t energy_count;
  uint64_t energy_sum;
  uint32_t last_sample_energy;
  uint32_t prev_sample_energy;
  uint32_t prev2_sample_energy;
  uint32_t prev3_sample_energy;
};

struct trigger_eval_result {
  uint32_t sample_energy;
  uint64_t window_sum;
  uint64_t avg_window;
  uint32_t max_prev;
  uint64_t energy_delta;
  bool crest_ok;
  bool rise_ok;
  bool inst_ok;
  bool window_ok;
};

static struct k_thread send_thread_data;
static K_THREAD_STACK_DEFINE(send_stack, 2048);

static struct k_work_delayable adv_restart_work;
static struct k_work sensing_work;
static struct k_work event_send_work;
static struct k_work_delayable send_led_cooldown_work;

static struct k_timer sensing_timer;
static bool sensing_timer_initialized = false;
static uint32_t sensing_timer_period_remainder = 0;

static int ble_mtu = 0;
static struct bt_conn *current_conn = NULL;
static uint16_t conn_interval_ms = 10;
static bool nus_notify_enabled = false;

static ble_frame_t ring_buffer_storage[EVENT_TOTAL_FRAMES];
static int ring_write_idx = 0;
static bool ring_filled = false;
static uint32_t total_sample_count = 0;

static ble_frame_t send_buffer_storage[EVENT_TOTAL_FRAMES];
static int send_buffer_size = 0;
static bool send_in_progress = false;

static enum event_capture_state capture_state = event_capture_state_armed;
static int accel_candidate_remaining = 0;
static int post_trigger_remaining = 0;
static int cooldown_remaining = 0;
static uint16_t event_id = 0;
static bool sampling_ready = false;
static bool manual_trigger_pending = false;
static enum send_led_state current_send_led_state = send_led_state_ready;
static bool send_led_cooldown_work_initialized = false;
static bool send_led_cooldown_on = false;
static enum accel_source active_accel_source = accel_source_imu;
static struct hf_energy_filter_state accel_hf_filter;
static struct hf_energy_filter_state gyro_hf_filter;
#ifdef CONFIG_SOC_SERIES_NRF54LX
static bool magnetometer_enabled = false;
static uint16_t magnetometer_read_failures = 0;
static mmc5983_mag_t last_magnetometer_sample = {0};
static bool last_magnetometer_sample_valid = false;
static uint32_t mag_sample_counter = 0;
/* I2Cバス占有を避けるため、mag読み出しは19サンプルに1回 (960Hzで約 50Hz) */
#define MAG_READ_INTERVAL_SAMPLES 19U
#endif

static uint32_t sensing_timer_next_period_ticks(void) {
  uint32_t period_ticks = EVENT_SAMPLING_PERIOD_TICKS_FLOOR;

  sensing_timer_period_remainder += EVENT_SAMPLING_PERIOD_TICKS_REM;
  if (sensing_timer_period_remainder >= EVENT_SAMPLING_HZ) {
    period_ticks++;
    sensing_timer_period_remainder -= EVENT_SAMPLING_HZ;
  }

  return period_ticks;
}

static void sensing_timer_arm_next_period(void) {
  uint32_t period_ticks = sensing_timer_next_period_ticks();

  if (period_ticks == 0U) {
    period_ticks = 1U;
  }

  k_timer_start(&sensing_timer, K_TICKS(period_ticks), K_NO_WAIT);
}

static void sensing_timer_cb(struct k_timer *timer) {
  ARG_UNUSED(timer);

  sensing_timer_arm_next_period();
  k_work_submit(&sensing_work);
}

static bool sensing_timer_start(void) {
  if (!sensing_timer_initialized) {
    k_timer_init(&sensing_timer, sensing_timer_cb, NULL);
    sensing_timer_initialized = true;
  }

  sensing_timer_period_remainder = 0;
  k_timer_stop(&sensing_timer);
  sensing_timer_arm_next_period();

  return true;
}

static void sensing_timer_stop(void) {
  if (!sensing_timer_initialized) {
    return;
  }

  k_timer_stop(&sensing_timer);
}

static const char *accel_source_name(enum accel_source source) {
  switch (source) {
  case accel_source_h3lis:
    return "h3lis";
  case accel_source_imu:
    return "imu";
  default:
    return "none";
  }
}

static const struct bt_le_adv_param adv_param = {
    .options = BT_LE_ADV_OPT_CONN,
    .interval_min = BT_GAP_PER_ADV_SLOW_INT_MIN,
    .interval_max = BT_GAP_PER_ADV_SLOW_INT_MAX,
    .id = BT_ID_DEFAULT,
};

static char BT_DEVICE_NAME[sizeof(CONFIG_BT_DEVICE_NAME)];

static const struct bt_data ad[] = {
    BT_DATA_BYTES(BT_DATA_FLAGS, (BT_LE_AD_GENERAL | BT_LE_AD_NO_BREDR)),
    BT_DATA(BT_DATA_NAME_COMPLETE, BT_DEVICE_NAME,
            sizeof(CONFIG_BT_DEVICE_NAME) - 1),
};

static void adv_start(void) {
  int err = bt_le_adv_start(&adv_param, ad, ARRAY_SIZE(ad), NULL, 0);
  if (err) {
    LOG_ERR("Advertising failed to start (err %d)", err);
    return;
  }

  LOG_INF("Advertising as %s", BT_DEVICE_NAME);
  boot_indicator_set_ready();
}

static void send_led_set(int value) {
#if SEND_LED_AVAILABLE
  gpio_pin_set_dt(&send_led, value);
#else
  ARG_UNUSED(value);
#endif
}

static const char *send_led_state_name(enum send_led_state state) {
  switch (state) {
  case send_led_state_ready:
    return "ready";
  case send_led_state_cooldown:
    return "cooldown";
  case send_led_state_send:
    return "send";
  default:
    return "unknown";
  }
}

static void send_led_cooldown_work_handler(struct k_work *work) {
  ARG_UNUSED(work);

#if SEND_LED_AVAILABLE
  if (current_send_led_state != send_led_state_cooldown) {
    return;
  }

  send_led_cooldown_on = !send_led_cooldown_on;
  send_led_set(send_led_cooldown_on ? 1 : 0);
  k_work_reschedule(&send_led_cooldown_work,
                    K_MSEC(SEND_LED_COOLDOWN_BLINK_MS));
#endif
}

static void send_led_cooldown_stop(void) {
#if SEND_LED_AVAILABLE
  if (send_led_cooldown_work_initialized) {
    k_work_cancel_delayable(&send_led_cooldown_work);
  }
#endif

  send_led_cooldown_on = false;
}

static void send_led_set_state(enum send_led_state next_state) {
  if (current_send_led_state == next_state) {
    return;
  }

  if (current_send_led_state == send_led_state_cooldown) {
    send_led_cooldown_stop();
  }

  current_send_led_state = next_state;

  switch (next_state) {
  case send_led_state_send:
    send_led_set(0);
    break;

  case send_led_state_cooldown:
#if SEND_LED_AVAILABLE
    if (!send_led_cooldown_work_initialized) {
      k_work_init_delayable(&send_led_cooldown_work,
                            send_led_cooldown_work_handler);
      send_led_cooldown_work_initialized = true;
    }

    send_led_cooldown_on = true;
    send_led_set(1);
    k_work_reschedule(&send_led_cooldown_work,
                      K_MSEC(SEND_LED_COOLDOWN_BLINK_MS));
#else
    send_led_set(0);
#endif
    break;

  case send_led_state_ready:
  default:
    send_led_set(0);
    break;
  }

  LOG_INF("send LED state: %s", send_led_state_name(next_state));
}

static void send_led_sync_from_runtime(void) {
  if (send_in_progress) {
    send_led_set_state(send_led_state_send);
    return;
  }

  if (capture_state == event_capture_state_cooldown) {
    send_led_set_state(send_led_state_cooldown);
  } else {
    send_led_set_state(send_led_state_ready);
  }
}

static void send_led_pattern_init(void) {
#if SEND_LED_AVAILABLE
  if (!send_led_cooldown_work_initialized) {
    k_work_init_delayable(&send_led_cooldown_work,
                          send_led_cooldown_work_handler);
    send_led_cooldown_work_initialized = true;
  }
#endif

  send_led_cooldown_on = false;
  current_send_led_state = send_led_state_ready;
  send_led_set(0);
}

static uint32_t sum_sq3_i32(int32_t x, int32_t y, int32_t z) {
  uint64_t energy = 0;

  energy += (uint64_t)((int64_t)x * (int64_t)x);
  energy += (uint64_t)((int64_t)y * (int64_t)y);
  energy += (uint64_t)((int64_t)z * (int64_t)z);

  if (energy > UINT32_MAX) {
    return UINT32_MAX;
  }

  return (uint32_t)energy;
}

static bool tx_ready(void) {
  return current_conn != NULL && nus_notify_enabled;
}

static void reset_event_capture_state(void) {
  capture_state = event_capture_state_armed;
  accel_candidate_remaining = 0;
  post_trigger_remaining = 0;
  cooldown_remaining = 0;
}

static void reset_hf_energy_filter(struct hf_energy_filter_state *filter) {
  memset(filter, 0, sizeof(*filter));
}

static void reset_accel_trigger_filter(void) {
  accel_candidate_remaining = 0;
  reset_hf_energy_filter(&accel_hf_filter);
  reset_hf_energy_filter(&gyro_hf_filter);
}

static void update_hf_energy_score(struct hf_energy_filter_state *filter,
                                   int16_t axis_x, int16_t axis_y,
                                   int16_t axis_z) {
  if (!filter->highpass_valid) {
    filter->highpass_valid = true;
    filter->lowpass_x = axis_x;
    filter->lowpass_y = axis_y;
    filter->lowpass_z = axis_z;
    return;
  }

  int32_t hp_x = (int32_t)axis_x - filter->lowpass_x;
  int32_t hp_y = (int32_t)axis_y - filter->lowpass_y;
  int32_t hp_z = (int32_t)axis_z - filter->lowpass_z;
  uint32_t sample_energy = sum_sq3_i32(hp_x, hp_y, hp_z);

  filter->last_sample_energy = sample_energy;

  filter->lowpass_x += hp_x / EVENT_TRIGGER_HP_DIVISOR;
  filter->lowpass_y += hp_y / EVENT_TRIGGER_HP_DIVISOR;
  filter->lowpass_z += hp_z / EVENT_TRIGGER_HP_DIVISOR;

  filter->energy_sum -= filter->energy_window[filter->energy_index];
  filter->energy_window[filter->energy_index] = sample_energy;
  filter->energy_sum += sample_energy;
  filter->energy_index =
      (filter->energy_index + 1) % EVENT_TRIGGER_ENERGY_WINDOW_SAMPLES;

  if (filter->energy_count < EVENT_TRIGGER_ENERGY_WINDOW_SAMPLES) {
    filter->energy_count++;
  }
}

static struct trigger_eval_result evaluate_hf_trigger(
    const struct hf_energy_filter_state *filter, uint64_t instant_threshold,
    uint64_t window_threshold, uint32_t crest_factor, uint32_t rise_factor,
    uint64_t rise_min_delta) {
  struct trigger_eval_result result = {
      .sample_energy = filter->last_sample_energy,
      .window_sum = filter->energy_sum,
      .avg_window = filter->energy_count ? (filter->energy_sum / filter->energy_count) : 0,
      .max_prev = filter->prev_sample_energy,
      .energy_delta = 0,
      .crest_ok = false,
      .rise_ok = false,
      .inst_ok = false,
      .window_ok = false,
  };

  if (filter->prev2_sample_energy > result.max_prev) {
    result.max_prev = filter->prev2_sample_energy;
  }
  if (filter->prev3_sample_energy > result.max_prev) {
    result.max_prev = filter->prev3_sample_energy;
  }

  result.crest_ok =
      (result.avg_window == 0)
          ? true
          : ((uint64_t)result.sample_energy >=
             (result.avg_window * crest_factor));

  if (result.sample_energy > result.max_prev) {
    result.energy_delta =
        (uint64_t)result.sample_energy - (uint64_t)result.max_prev;
  }

  if (result.max_prev == 0) {
    result.rise_ok = true;
  } else if ((uint64_t)result.sample_energy >=
                 (uint64_t)result.max_prev * rise_factor &&
             result.energy_delta >= rise_min_delta) {
    result.rise_ok = true;
  }

  result.inst_ok =
      ((uint64_t)result.sample_energy >= instant_threshold) && result.rise_ok;
  result.window_ok =
      (filter->energy_count >= EVENT_TRIGGER_ENERGY_WINDOW_SAMPLES) &&
      (result.window_sum >= window_threshold) &&
      (result.crest_ok || result.rise_ok);

  return result;
}

static void advance_hf_energy_history(struct hf_energy_filter_state *filter) {
  filter->prev3_sample_energy = filter->prev2_sample_energy;
  filter->prev2_sample_energy = filter->prev_sample_energy;
  filter->prev_sample_energy = filter->last_sample_energy;
}

static void advance_trigger_histories(void) {
  advance_hf_energy_history(&accel_hf_filter);
  advance_hf_energy_history(&gyro_hf_filter);
}

static void log_event_preview(const ble_frame_t *frames, int frame_count) {
  if (frame_count <= 0) {
    return;
  }

  const ble_frame_t *first = &frames[0];
  const ble_frame_t *last = &frames[frame_count - 1];

  LOG_INF(
      "event preview first(ax=%d ay=%d az=%d gx=%d gy=%d gz=%d) "
      "last(ax=%d ay=%d az=%d gx=%d gy=%d gz=%d)",
      first->acceleration_x, first->acceleration_y, first->acceleration_z,
      first->gyro_x, first->gyro_y, first->gyro_z, last->acceleration_x,
      last->acceleration_y, last->acceleration_z, last->gyro_x, last->gyro_y,
      last->gyro_z);
}

static void send_event_data(void *arg1, void *arg2, void *arg3) {
  ARG_UNUSED(arg1);
  ARG_UNUSED(arg2);
  ARG_UNUSED(arg3);

  if (send_buffer_size == 0 || !tx_ready()) {
    send_in_progress = false;
    send_led_sync_from_runtime();
    return;
  }

  send_led_set_state(send_led_state_send);

  LOG_INF("send_event_data: event_id=%d, %d bytes (%d frames)", event_id,
          send_buffer_size, send_buffer_size / (int)sizeof(ble_frame_t));

  ble_header_t header;
  header.magic = BLE_MAGIC;
  header.length = send_buffer_size;
  header.flags = 0;
#ifdef ENABLE_TEMPERATURE
  header.flags |= ble_flags_enable_temperature;
#endif
  header.event_seq = event_id;
  header.t0_ms = (uint32_t)k_uptime_get();

  // Populate sensor identity / accel range fields when available.
  header.sensor_model_id = SENSOR_MODEL_UNKNOWN;
  header.accel_ug_per_lsb = 0;
  if (active_accel_source == accel_source_imu) {
    // Built-in IMU (IAM20380 wrapper around LSM6DSV/LSM6DSO).
    header.sensor_model_id = SENSOR_MODEL_IAM20380_LSM6DSV;
    // LSM6DSV configured as ±16g -> mg/LSB = 16000/32768 ≈ 0.48828125 mg
    // µg/LSB = 0.48828125 * 1000 ≈ 488.28125 -> send integer 488
    header.accel_ug_per_lsb = 488;
  } else if (active_accel_source == accel_source_h3lis) {
    // External high-g accel (H3LIS331DL). Exact µg/LSB depends on configured FS;
    // leave accel_ug_per_lsb==0 so host can fall back to heuristics if needed.
    header.sensor_model_id = SENSOR_MODEL_H3LIS331DL;
    header.accel_ug_per_lsb = 0;
  }

  send_led_set(1);

  int err = bt_nus_send(NULL, (const uint8_t *)(&header), sizeof(header));
  if (err) {
    LOG_WRN("send header error: %d", err);
    send_led_set(0);
    send_in_progress = false;
    send_led_sync_from_runtime();
    return;
  }
  k_msleep(10);

  const int att_header_size = 3;
  int chunk_size = ble_mtu > att_header_size ? (ble_mtu - att_header_size) : 20;
  int offset = 0;
  const uint8_t *payload = (const uint8_t *)send_buffer_storage;

  while (offset < send_buffer_size) {
    int size = chunk_size;
    if (send_buffer_size - offset < size) {
      size = send_buffer_size - offset;
    }

    err = bt_nus_send(NULL, payload + offset, size);
    if (err) {
      LOG_WRN("send data error: %d", err);
      break;
    }

    offset += size;
    send_led_set((offset / chunk_size) & 1);
    k_msleep(conn_interval_ms + 4);
  }

  send_led_set(0);
  LOG_INF("event %d send complete", event_id);
  send_in_progress = false;
  send_led_sync_from_runtime();
}

static void event_send_handler(struct k_work *work) {
  ARG_UNUSED(work);

  if (send_in_progress) {
    LOG_WRN("event_send: previous send still in progress");
    return;
  }
  if (!sampling_ready) {
    LOG_ERR("event_send: sampling is not ready");
    return;
  }

  int available = ring_filled ? EVENT_TOTAL_FRAMES : ring_write_idx;
  if (available < EVENT_TOTAL_FRAMES) {
    LOG_WRN("event_send: insufficient data available (%d/%d)", available,
            EVENT_TOTAL_FRAMES);
    return;
  }

  int capture_idx = ring_write_idx;
  int start_idx =
      (capture_idx - EVENT_TOTAL_FRAMES + EVENT_TOTAL_FRAMES) % EVENT_TOTAL_FRAMES;
  int first_part = EVENT_TOTAL_FRAMES - start_idx;

  if (first_part > EVENT_TOTAL_FRAMES) {
    first_part = EVENT_TOTAL_FRAMES;
  }

  memcpy(send_buffer_storage, &ring_buffer_storage[start_idx],
         first_part * sizeof(ble_frame_t));

  if (first_part < EVENT_TOTAL_FRAMES) {
    memcpy(send_buffer_storage + first_part, ring_buffer_storage,
           (EVENT_TOTAL_FRAMES - first_part) * sizeof(ble_frame_t));
  }

  send_buffer_size = EVENT_TOTAL_FRAMES * sizeof(ble_frame_t);
  event_id++;
  send_in_progress = true;

  LOG_INF(
      "event %d: extracted %d frames (%d ms total, pre=%d ms post=%d ms)",
      event_id, EVENT_TOTAL_FRAMES, EVENT_TOTAL_MS, EVENT_PRE_TRIGGER_MS,
      EVENT_POST_TRIGGER_MS);
  log_event_preview(send_buffer_storage, EVENT_TOTAL_FRAMES);

  k_thread_create(&send_thread_data, send_stack,
                  K_THREAD_STACK_SIZEOF(send_stack), send_event_data, NULL,
                  NULL, NULL, K_PRIO_COOP(10), 0, K_NO_WAIT);
}

static void sensing_work_handler(struct k_work *work) {
  ARG_UNUSED(work);

  if (!sampling_ready) {
    return;
  }

  iam20380_gyro_t gyro = iam20380_read_gyro();
  int16_t accel_x = 0;
  int16_t accel_y = 0;
  int16_t accel_z = 0;

  if (active_accel_source == accel_source_h3lis) {
    h3lis331dl_acceleration_t acceleration = h3lis331dl_get_acceleration();
    accel_x = acceleration.x;
    accel_y = acceleration.y;
    accel_z = acceleration.z;
  } else if (active_accel_source == accel_source_imu) {
    iam20380_acceleration_t acceleration = iam20380_read_acceleration();
    accel_x = acceleration.x;
    accel_y = acceleration.y;
    accel_z = acceleration.z;
  }

  ble_frame_t frame;
  frame.acceleration_x = accel_x;
  frame.acceleration_y = accel_y;
  frame.acceleration_z = accel_z;
  frame.gyro_x = gyro.x;
  frame.gyro_y = gyro.y;
  frame.gyro_z = gyro.z;
  frame.mag_x = MMC5983_RAW_CENTER;
  frame.mag_y = MMC5983_RAW_CENTER;
  frame.mag_z = MMC5983_RAW_CENTER;
#ifdef CONFIG_SOC_SERIES_NRF54LX
  if (magnetometer_enabled) {
    bool do_mag_read = (mag_sample_counter % MAG_READ_INTERVAL_SAMPLES == 0);
    mag_sample_counter++;

    if (do_mag_read) {
      mmc5983_mag_t mag;
      if (mmc5983_read_mag(&mag)) {
        frame.mag_x = mag.x;
        frame.mag_y = mag.y;
        frame.mag_z = mag.z;
        last_magnetometer_sample = mag;
        last_magnetometer_sample_valid = true;
        magnetometer_read_failures = 0;
      } else {
        if (last_magnetometer_sample_valid) {
          frame.mag_x = last_magnetometer_sample.x;
          frame.mag_y = last_magnetometer_sample.y;
          frame.mag_z = last_magnetometer_sample.z;
        }

        if (magnetometer_read_failures < UINT16_MAX) {
          magnetometer_read_failures++;
        }

        if (magnetometer_read_failures == MAG_READ_FAILURE_DISABLE_THRESHOLD) {
          magnetometer_enabled = false;
          LOG_WRN("magnetometer disabled after %u consecutive read failures",
                  magnetometer_read_failures);
        }
      }
    } else {
      if (last_magnetometer_sample_valid) {
        frame.mag_x = last_magnetometer_sample.x;
        frame.mag_y = last_magnetometer_sample.y;
        frame.mag_z = last_magnetometer_sample.z;
      }
    }
  }
#endif
#ifdef ENABLE_TEMPERATURE
  frame.temperature = gyro.temperature;
#endif

#ifdef ENABLE_LOCAL_TRIGGER_LOG
  LOG_INF("SAMPLE: cnt=%u ax=%d ay=%d az=%d gx=%d gy=%d gz=%d",
          (unsigned)total_sample_count, accel_x, accel_y, accel_z, gyro.x,
          gyro.y, gyro.z);
#else
  LOG_DBG("SAMPLE: cnt=%u ax=%d ay=%d az=%d gx=%d gy=%d gz=%d",
          (unsigned)total_sample_count, accel_x, accel_y, accel_z, gyro.x,
          gyro.y, gyro.z);
#endif

  ring_buffer_storage[ring_write_idx] = frame;
  ring_write_idx = (ring_write_idx + 1) % EVENT_TOTAL_FRAMES;
  if (ring_write_idx == 0) {
    ring_filled = true;
  }
  total_sample_count++;

#ifndef ENABLE_LOCAL_TRIGGER_LOG
  if (!tx_ready()) {
    if (capture_state != event_capture_state_armed ||
        accel_candidate_remaining != 0 || post_trigger_remaining != 0 ||
        cooldown_remaining != 0) {
      reset_event_capture_state();
      send_led_set_state(send_led_state_ready);
    }
    return;
  }
#else
  if (!tx_ready()) {
    LOG_DBG("tx not ready; running local trigger detection (RTT logging enabled)");
    /* Continue running detection even when not connected for local debugging. */
  }
#endif

  int available = ring_filled ? EVENT_TOTAL_FRAMES : ring_write_idx;
  update_hf_energy_score(&accel_hf_filter, accel_x, accel_y, accel_z);
  update_hf_energy_score(&gyro_hf_filter, gyro.x, gyro.y, gyro.z);

  struct trigger_eval_result accel_eval =
      evaluate_hf_trigger(&accel_hf_filter,
                          ACCEL_CANDIDATE_INSTANT_PEAK_THRESHOLD,
                          ACCEL_CANDIDATE_WINDOW_THRESHOLD,
                          ACCEL_CANDIDATE_CREST_FACTOR,
                          ACCEL_CANDIDATE_RISE_FACTOR,
                          ACCEL_CANDIDATE_RISE_MIN_DELTA);
  struct trigger_eval_result gyro_eval =
      evaluate_hf_trigger(&gyro_hf_filter,
                          GYRO_CONFIRM_INSTANT_PEAK_THRESHOLD,
                          GYRO_CONFIRM_WINDOW_THRESHOLD,
                          GYRO_CONFIRM_CREST_FACTOR,
                          GYRO_CONFIRM_RISE_FACTOR,
                          GYRO_CONFIRM_RISE_MIN_DELTA);

#ifdef ENABLE_LOCAL_TRIGGER_LOG
  LOG_INF(
      "ENERGY: cnt=%u accel(sample=%u window=%llu avg=%llu) gyro(sample=%u "
      "window=%llu avg=%llu) state=%d",
      (unsigned)total_sample_count, (unsigned)accel_eval.sample_energy,
      (unsigned long long)accel_eval.window_sum,
      (unsigned long long)accel_eval.avg_window,
      (unsigned)gyro_eval.sample_energy,
      (unsigned long long)gyro_eval.window_sum,
      (unsigned long long)gyro_eval.avg_window, (int)capture_state);
#endif

  if (manual_trigger_pending && !send_in_progress) {
    if (available < EVENT_PRE_TRIGGER_FRAMES) {
      advance_trigger_histories();
      return;
    }

    manual_trigger_pending = false;
    capture_state = event_capture_state_post_trigger;
    post_trigger_remaining = EVENT_POST_TRIGGER_FRAMES;
    accel_candidate_remaining = 0;
    send_led_set_state(send_led_state_ready);
    LOG_INF("manual event trigger accepted: sample=%u post_frames=%d",
            total_sample_count, EVENT_POST_TRIGGER_FRAMES);
    advance_trigger_histories();
    return;
  }

  switch (capture_state) {
  case event_capture_state_armed:
    if (send_in_progress || available < EVENT_PRE_TRIGGER_FRAMES) {
      accel_candidate_remaining = 0;
      advance_trigger_histories();
      return;
    }

    bool accel_candidate_now = accel_eval.inst_ok || accel_eval.window_ok;
    bool gyro_confirm_now = gyro_eval.inst_ok || gyro_eval.window_ok;

    if (accel_candidate_now) {
      accel_candidate_remaining = ACCEL_CANDIDATE_HOLD_SAMPLES;
    }

#ifdef ENABLE_LOCAL_TRIGGER_LOG
    if (accel_candidate_now) {
      LOG_INF(
          "ACCEL_CANDIDATE: cnt=%u hold=%d inst=%d window=%d sample=%u "
          "window_sum=%llu max_prev=%u delta=%llu",
          (unsigned)total_sample_count, ACCEL_CANDIDATE_HOLD_SAMPLES,
          (int)accel_eval.inst_ok, (int)accel_eval.window_ok,
          (unsigned)accel_eval.sample_energy,
          (unsigned long long)accel_eval.window_sum,
          (unsigned)accel_eval.max_prev,
          (unsigned long long)accel_eval.energy_delta);
    }

    LOG_INF(
        "TRIG_EVAL: cnt=%u hold=%d accel(inst=%d window=%d rise=%d crest=%d) "
        "gyro(inst=%d window=%d rise=%d crest=%d)",
        (unsigned)total_sample_count, accel_candidate_remaining,
        (int)accel_eval.inst_ok, (int)accel_eval.window_ok,
        (int)accel_eval.rise_ok, (int)accel_eval.crest_ok,
        (int)gyro_eval.inst_ok, (int)gyro_eval.window_ok,
        (int)gyro_eval.rise_ok, (int)gyro_eval.crest_ok);
#endif

    if (accel_candidate_remaining > 0 && gyro_confirm_now) {
#ifdef ENABLE_LOCAL_TRIGGER_LOG
      LOG_INF("TRIGGER_CONFIRMED: cnt=%u post_frames=%d tx_ready=%d",
                (unsigned)total_sample_count, EVENT_POST_TRIGGER_FRAMES,
                tx_ready());
#endif
      capture_state = event_capture_state_post_trigger;
      post_trigger_remaining = EVENT_POST_TRIGGER_FRAMES;
      accel_candidate_remaining = 0;
      LOG_INF(
          "impact trigger detected: accel(inst=%u window=%llu) gyro(inst=%u "
          "window=%llu) sample=%u post_frames=%d",
          (unsigned)accel_eval.sample_energy,
          (unsigned long long)accel_eval.window_sum,
          (unsigned)gyro_eval.sample_energy,
          (unsigned long long)gyro_eval.window_sum, total_sample_count,
          EVENT_POST_TRIGGER_FRAMES);
      advance_trigger_histories();
      return;
    }

    if (accel_candidate_remaining > 0) {
      accel_candidate_remaining--;
#ifdef ENABLE_LOCAL_TRIGGER_LOG
      if (accel_candidate_remaining == 0) {
        LOG_INF("ACCEL_CANDIDATE_EXPIRED: cnt=%u", (unsigned)total_sample_count);
      }
#endif
    }

    advance_trigger_histories();
    return;

  case event_capture_state_post_trigger:
    if (post_trigger_remaining > 0) {
      post_trigger_remaining--;
    }
    if (post_trigger_remaining == 0) {
      LOG_INF("event capture complete: queue send");
      k_work_submit(&event_send_work);
      capture_state = event_capture_state_cooldown;
      cooldown_remaining = EVENT_COOLDOWN_FRAMES;
      send_led_set_state(send_led_state_cooldown);
    }
    advance_trigger_histories();
    return;

  case event_capture_state_cooldown:
    if (cooldown_remaining > 0) {
      cooldown_remaining--;
    }
    if (cooldown_remaining == 0 &&
      accel_eval.window_sum < EVENT_TRIGGER_REARM_THRESHOLD &&
      accel_eval.sample_energy < ACCEL_CANDIDATE_INSTANT_PEAK_THRESHOLD &&
        !send_in_progress) {
      capture_state = event_capture_state_armed;
      send_led_set_state(send_led_state_ready);
      LOG_INF("event detector re-armed");
    }
    advance_trigger_histories();
    return;
  }
}

static void nus_received_cb(struct bt_conn *conn, const uint8_t *const data,
                            uint16_t len) {
  ARG_UNUSED(conn);

  if (len == 0) {
    return;
  }

  manual_trigger_pending = true;
  LOG_INF("manual trigger requested via NUS (%u bytes, first=0x%02x)", len,
          data[0]);
}

static void nus_send_enabled_cb(enum bt_nus_send_status status) {
  bool enabled = (status == BT_NUS_SEND_STATUS_ENABLED);

  nus_notify_enabled = enabled;
  if (!enabled) {
    manual_trigger_pending = false;
    reset_event_capture_state();
    reset_accel_trigger_filter();
    send_led_set_state(send_led_state_ready);
  } else {
    send_led_sync_from_runtime();
  }

  LOG_INF("NUS notifications %s", enabled ? "enabled" : "disabled");
}

#ifdef ENABLE_MTU
static struct bt_gatt_exchange_params exchange_params;

static void mtu_exch_cb(struct bt_conn *conn, uint8_t err,
                        struct bt_gatt_exchange_params *p) {
  ARG_UNUSED(p);

  if (!err) {
    ble_mtu = bt_gatt_get_mtu(conn);
    LOG_INF("MTU negotiated: %u", ble_mtu);
  } else {
    LOG_WRN("MTU exchange failed (err %u)", err);
  }
}
#endif

static void save_conn_interval(struct bt_conn *conn) {
  struct bt_conn_info info;
  int err = bt_conn_get_info(conn, &info);
  if (err) {
    LOG_ERR("bt_conn_get_info failed (err %d)", err);
    return;
  }

  uint16_t interval_100 = info.le.interval * 125;
  conn_interval_ms = (interval_100 + 124) / 100;
}

static void log_conn_param(const char *msg, uint16_t interval, uint16_t latency,
                           uint16_t timeout) {
  uint16_t interval_100 = interval * 125;
  uint16_t interval_int = interval_100 / 100;
  uint16_t interval_dec = interval_100 % 100;
  uint16_t supervision_timeout = timeout * 10;

  LOG_INF("%s: interval %d.%02d ms, latency %d intervals, timeout %d * 10 ms",
          msg, interval_int, interval_dec, latency, supervision_timeout);
}

static void log_conn_info(struct bt_conn *conn) {
  struct bt_conn_info info;
  int err = bt_conn_get_info(conn, &info);
  if (err) {
    LOG_ERR("bt_conn_get_info failed (err %d)", err);
    return;
  }

  log_conn_param("Connection parameters", info.le.interval, info.le.latency,
                 info.le.timeout);
}

static void connected_cb(struct bt_conn *conn, uint8_t err) {
  LOG_INF("%s", __func__);
  LOG_INF("err %d", err);

  if (err != 0) {
    return;
  }

  boot_indicator_set_connected();
  current_conn = conn;
  send_in_progress = false;
  reset_event_capture_state();
  reset_accel_trigger_filter();
  send_led_set_state(send_led_state_ready);

  ble_mtu = bt_gatt_get_mtu(conn);
  LOG_INF("MTU: %u", ble_mtu);

  log_conn_info(conn);
  save_conn_interval(conn);

#ifdef ENABLE_MTU
  k_msleep(1000);
  exchange_params.func = mtu_exch_cb;
  bt_gatt_exchange_mtu(conn, &exchange_params);
#endif

  bt_le_adv_stop();

  if (!sampling_ready) {
    LOG_ERR("connected but event sampling is not ready");
  }

  LOG_INF(
      "BLE connected, event mode active (%dHz, pre=%dms, post=%dms, "
      "accel-candidate(win>%llu inst>%llu) + gyro-confirm(win>%llu "
      "inst>%llu), hold=%d samples)",
      EVENT_SAMPLING_HZ, EVENT_PRE_TRIGGER_MS, EVENT_POST_TRIGGER_MS,
      (unsigned long long)ACCEL_CANDIDATE_WINDOW_THRESHOLD,
      (unsigned long long)ACCEL_CANDIDATE_INSTANT_PEAK_THRESHOLD,
      (unsigned long long)GYRO_CONFIRM_WINDOW_THRESHOLD,
      (unsigned long long)GYRO_CONFIRM_INSTANT_PEAK_THRESHOLD,
      ACCEL_CANDIDATE_HOLD_SAMPLES);
}

static void param_updated_cb(struct bt_conn *conn, uint16_t interval,
                             uint16_t latency, uint16_t timeout) {
  ARG_UNUSED(conn);
  log_conn_param("Connection parameters updated", interval, latency, timeout);
  save_conn_interval(current_conn);
}

static void adv_restart_fn(struct k_work *work) {
  ARG_UNUSED(work);
  adv_start();
}

static void disconnected_cb(struct bt_conn *conn, uint8_t reason) {
  ARG_UNUSED(conn);
  ARG_UNUSED(reason);

  LOG_INF("%s", __func__);

  current_conn = NULL;
  nus_notify_enabled = false;
  send_in_progress = false;
  manual_trigger_pending = false;
  reset_event_capture_state();
  reset_accel_trigger_filter();
  send_led_set_state(send_led_state_ready);
  boot_indicator_set_ready();

  k_work_init_delayable(&adv_restart_work, adv_restart_fn);
  k_work_reschedule(&adv_restart_work, K_MSEC(1000));
}

static struct bt_conn_cb conn_callbacks = {
    .connected = connected_cb,
    .disconnected = disconnected_cb,
    .le_param_updated = param_updated_cb,
};

static struct bt_nus_cb nus_cb = {
    .received = nus_received_cb,
    .send_enabled = nus_send_enabled_cb,
};

void bt_ready_cb(int err) {
  if (err) {
    LOG_ERR("bt_ready_cb err: %d", err);
    return;
  }

  if (IS_ENABLED(CONFIG_SETTINGS)) {
    settings_load();
  }

  bt_conn_cb_register(&conn_callbacks);

  err = bt_nus_init(&nus_cb);
  if (err) {
    LOG_ERR("bt_nus_init failed (err %d)", err);
    return;
  }

  uint8_t uicr_value = uicr_customer(0) & 0xff;
  if (uicr_value == 0xff) {
    LOG_WRN(
        "Please set the device number to UICR register CUSTOMER[0] on "
        "address %p",
        uicr_customer_address(0));
  }
  snprintf(BT_DEVICE_NAME, sizeof(BT_DEVICE_NAME), CONFIG_BT_DEVICE_NAME);
  snprintf(BT_DEVICE_NAME + sizeof(BT_DEVICE_NAME) - 5, 5, "_%03d",
           uicr_value);
  bt_set_name(BT_DEVICE_NAME);

  adv_start();
}

bool nus_setup(void) {
  int err = bt_enable(bt_ready_cb);
  if (err) {
    LOG_ERR("bt_enable failed (err %d)", err);
    return false;
  }

  k_work_init(&sensing_work, sensing_work_handler);
  k_work_init(&event_send_work, event_send_handler);

  return true;
}

bool swing_start(void) {
  LOG_INF(
      "event_start: initializing buffers (%d frames, %d bytes per buffer)",
      EVENT_TOTAL_FRAMES, (int)(EVENT_TOTAL_FRAMES * sizeof(ble_frame_t)));

  sensing_timer_stop();
  sampling_ready = false;
  memset(ring_buffer_storage, 0, sizeof(ring_buffer_storage));
  memset(send_buffer_storage, 0, sizeof(send_buffer_storage));
  ring_write_idx = 0;
  ring_filled = false;
  total_sample_count = 0;
  send_buffer_size = 0;
  send_in_progress = false;
  active_accel_source = accel_source_none;
#ifdef CONFIG_SOC_SERIES_NRF54LX
  magnetometer_enabled = false;
  magnetometer_read_failures = 0;
  last_magnetometer_sample = (mmc5983_mag_t){0};
  last_magnetometer_sample_valid = false;
  mag_sample_counter = 0;
#endif
  reset_event_capture_state();
  reset_accel_trigger_filter();

  LOG_INF("event_start: spi_wakeup");
  if (!spi_wakeup()) {
    LOG_ERR("spi_wakeup failed in swing_start");
    boot_indicator_set_error(2);
    return false;
  }

  // Use integrated IMU (iam20380) for acceleration. Skip external H3LIS331DL.
  LOG_INF("event_start: iam20380_wakeup");
  if (!iam20380_wakeup(3)) {
    LOG_ERR("iam20380_wakeup failed in swing_start");
    boot_indicator_set_error(4);
    return false;
  }

  // Force IMU as the acceleration source
  active_accel_source = accel_source_imu;

#ifdef CONFIG_SOC_SERIES_NRF54LX
  LOG_INF("event_start: mmc5983_setup");
  if (!mmc5983_setup()) {
    LOG_WRN("mmc5983_setup failed; continuing without magnetometer");
  } else {
    LOG_INF("event_start: mmc5983_wakeup");
    if (!mmc5983_wakeup(0b11)) {
      LOG_WRN("mmc5983_wakeup failed; continuing without magnetometer");
    } else {
      magnetometer_enabled = true;
      LOG_INF("magnetometer enabled");
    }
  }
#endif

  if (active_accel_source == accel_source_none) {
    LOG_ERR("event_start: no acceleration source is available");
    boot_indicator_set_error(3);
    return false;
  }

  LOG_INF("event_start: sensor wakeup complete (accel source=%s)",
          accel_source_name(active_accel_source));
  k_msleep(100);

#if SEND_LED_AVAILABLE
  if (gpio_is_ready_dt(&send_led)) {
    gpio_pin_configure_dt(&send_led, GPIO_OUTPUT_INACTIVE);
  }
#endif

  send_led_pattern_init();

  if (!sensing_timer_start()) {
    LOG_ERR("sensing_timer_start failed in swing_start");
    boot_indicator_set_error(2);
    return false;
  }

  sampling_ready = true;

  LOG_INF(
      "event sampling active: %dHz, pre=%dms, post=%dms, "
      "trigger=accel-candidate(win>%llu inst>%llu) + gyro-confirm(win>%llu "
      "inst>%llu), hold=%d samples, cooldown=%dms",
      EVENT_SAMPLING_HZ, EVENT_PRE_TRIGGER_MS, EVENT_POST_TRIGGER_MS,
      (unsigned long long)ACCEL_CANDIDATE_WINDOW_THRESHOLD,
      (unsigned long long)ACCEL_CANDIDATE_INSTANT_PEAK_THRESHOLD,
      (unsigned long long)GYRO_CONFIRM_WINDOW_THRESHOLD,
      (unsigned long long)GYRO_CONFIRM_INSTANT_PEAK_THRESHOLD,
      ACCEL_CANDIDATE_HOLD_SAMPLES, EVENT_COOLDOWN_MS);

  send_led_set_state(send_led_state_ready);
  return true;
}