#pragma once

#include <stdint.h>

uint32_t uicr_customer(int index);
volatile uint32_t *uicr_customer_address(int index);
