#pragma once

#include <stdbool.h>
#include <stdint.h>

// Initialize LED indicator state machine thread.
bool boot_indicator_init(void);

// Fast blink while boot sequence is in progress.
void boot_indicator_set_booting(void);

// Signal successful startup (advertising started) and enter heartbeat.
void boot_indicator_set_ready(void);

// Signal active BLE connection.
void boot_indicator_set_connected(void);

// Signal startup error with blink count code (1..9).
void boot_indicator_set_error(uint8_t code);
