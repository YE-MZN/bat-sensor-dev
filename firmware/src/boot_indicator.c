#include "boot_indicator.h"

#include <zephyr/devicetree.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>

LOG_MODULE_REGISTER(boot_indicator);

#if DT_NODE_HAS_STATUS(DT_ALIAS(led3), okay)
static const struct gpio_dt_spec status_led3 =
  GPIO_DT_SPEC_GET(DT_ALIAS(led3), gpios);
#define BOOT_INDICATOR_HAS_LED3 1
#else
#define BOOT_INDICATOR_HAS_LED3 0
#endif

enum indicator_mode {
  indicator_mode_booting,
  indicator_mode_ready,
  indicator_mode_connected,
  indicator_mode_error,
};

static volatile enum indicator_mode current_mode = indicator_mode_booting;
static volatile uint8_t error_code = 1;

static struct k_thread indicator_thread_data;
static K_THREAD_STACK_DEFINE(indicator_stack, 1024);

static bool led_enabled = false;
static struct gpio_dt_spec active_leds[4];
static int active_led_count = 0;

// Use symmetric duty where possible so patterns remain readable even if
// the board LED polarity appears inverted to the user.
static const int BLINK_SLOW_MS = 500;

static void led_set(int value);

static void startup_visibility_test(void) {
  // Make startup unmistakable: all selected LEDs ON for 2s, then OFF for 2s.
  led_set(1);
  k_msleep(2000);
  led_set(0);
  k_msleep(2000);
}

static void led_set(int value) {
  if (!led_enabled) {
    return;
  }

  for (int i = 0; i < active_led_count; ++i) {
    gpio_pin_set_dt(&active_leds[i], value);
  }
}

static void blink_once(int on_ms, int off_ms) {
  led_set(1);
  k_msleep(on_ms);
  led_set(0);
  k_msleep(off_ms);
}

static void indicator_thread(void *arg1, void *arg2, void *arg3) {
  ARG_UNUSED(arg1);
  ARG_UNUSED(arg2);
  ARG_UNUSED(arg3);

  enum indicator_mode last_mode = indicator_mode_booting;

  while (true) {
    enum indicator_mode mode = current_mode;

    if (mode == indicator_mode_booting) {
      // Booting: 1 blink per second (50% duty).
      led_set(1);
      k_msleep(500);
      led_set(0);
      k_msleep(500);
      last_mode = mode;
      continue;
    }

    if (mode == indicator_mode_ready) {
      // Connectable state: 0.5s ON / 0.5s OFF.
      blink_once(BLINK_SLOW_MS, BLINK_SLOW_MS);
      last_mode = mode;
      continue;
    }

    if (mode == indicator_mode_connected) {
      // Connected state: solid ON.
      led_set(1);
      k_msleep(200);
      last_mode = mode;
      continue;
    }

    // Error mode: blink error code at 1 blink/sec in 3 cycles, then pause.
    uint8_t code = error_code;
    if (code == 0) {
      code = 1;
    }
    for (int cycle = 0; cycle < 3; ++cycle) {
      for (uint8_t i = 0; i < code; ++i) {
        blink_once(BLINK_SLOW_MS, BLINK_SLOW_MS);
      }
      k_msleep(1000);
      if (current_mode != indicator_mode_error) {
        break;
      }
    }
    led_set(0);
    k_msleep(2000);
    last_mode = indicator_mode_error;
  }
}

bool boot_indicator_init(void) {
  int err;

  led_enabled = false;
  active_led_count = 0;

  struct gpio_dt_spec candidate_leds[2];
  int candidate_count = 0;

#if BOOT_INDICATOR_HAS_LED3
  if (gpio_is_ready_dt(&status_led3)) {
    candidate_leds[candidate_count++] = status_led3;
  }
#endif

  if (candidate_count > 0) {
    for (int i = 0; i < candidate_count; ++i) {
      err = gpio_pin_configure_dt(&candidate_leds[i], GPIO_OUTPUT_INACTIVE);
      if (err) {
        LOG_ERR("gpio_pin_configure_dt failed (idx=%d): %d", i, err);
        continue;
      }

      active_leds[active_led_count++] = candidate_leds[i];
    }

    if (active_led_count > 0) {
      led_enabled = true;
      LOG_INF("boot indicator LED enabled (LED3)");
      startup_visibility_test();
    } else {
      LOG_WRN("LED3 exists but could not be configured");
    }
  } else {
    LOG_WRN("No ready LED alias found for LED3; indicator disabled");
  }

  k_thread_create(&indicator_thread_data,
                  indicator_stack,
                  K_THREAD_STACK_SIZEOF(indicator_stack),
                  indicator_thread,
                  NULL,
                  NULL,
                  NULL,
                  K_PRIO_PREEMPT(8),
                  0,
                  K_NO_WAIT);

  return led_enabled;
}

void boot_indicator_set_booting(void) {
  current_mode = indicator_mode_booting;
}

void boot_indicator_set_ready(void) {
  current_mode = indicator_mode_ready;
}

void boot_indicator_set_connected(void) {
  current_mode = indicator_mode_connected;
}

void boot_indicator_set_error(uint8_t code) {
  if (code == 0) {
    code = 1;
  }

  error_code = code;
  current_mode = indicator_mode_error;
}
