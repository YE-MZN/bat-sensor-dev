#include "uicr.h"
#include <nrfx.h>
#include <zephyr/logging/log.h>

LOG_MODULE_REGISTER(uicr);

// nRF52のUICR CUSTOMERレジスタは、nRF54Lには存在しない。
// nRF54LにはOTPという名前のレジスタが用意され、CUSTOMERと同様、Erase後に1回だけ、1->0の方向に変更が可能。
//   https://docs.nordicsemi.com/bundle/ps_nrf54L15/page/uicr.html#register.OTP
// 変更された理由は、セキュリティ機能の関連か？
// CUSTOMERと同じ用途で使えそうなので、nRF54LではOTPを使うようにする。

// nRF54L は OTP[0～319] が存在するが、0～287 は Nordicが予約。利用できるのは 288～319 の32個。
//   https://docs.nordicsemi.com/bundle/ncs-latest/page/nrf/app_dev/device_guides/nrf54l/otp_map_nrf54l.html
#define NRF54L_CUSTOM_OFFSET 288

uint32_t uicr_customer(int index)
{
#if defined(CONFIG_SOC_SERIES_NRF54LX)
    uint32_t val = NRF_UICR->OTP[index + NRF54L_CUSTOM_OFFSET];
    return val;
#else
    // nRF52832 は CUSTOMER[0～31] が存在
    uint32_t val = NRF_UICR->CUSTOMER[index];
    return val;
#endif
}

volatile uint32_t *uicr_customer_address(int index)
{
#if defined(CONFIG_SOC_SERIES_NRF54LX)
    return &(NRF_UICR->OTP[index + NRF54L_CUSTOM_OFFSET]);
#else
    return &(NRF_UICR->CUSTOMER[index]);
#endif
}
