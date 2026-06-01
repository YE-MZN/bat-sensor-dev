#pragma once

// #define GPIO_PINS_PROD

////////////////////////////////////////
// nRF52 シリーズ向け
////////////////////////////////////////

#ifdef CONFIG_SOC_SERIES_NRF52X

// 利用する SPIM (SPI マスター) のインスタンス番号 (SPIM1 なら 1)
#define SPIM_INST_IDX 1

#ifdef GPIO_PINS_PROD

// 納品向け基板のピン定義

// 「スイッチサイエンス MDBT42V搭載 nRF52832開発ボード」では
// P0.09 と P0.10 が使えませんので、他のピンを使う必要があります。
//
// また、以下のピンについても避けたほうが無難です。
// - リセットスイッチ（RESET）：P0.21
// - DFUスイッチ（DFU）：P0.20
// - 汎用LED（D1）：P0.11
// - Qwiic/STEMMA QTコネクタ搭載：P0.06（SDA/RX）、P0.08（SCL/TX）

static const int SCK_PIN = 14; // Orange
static const int MOSI_PIN = 3; // Green
static const int MISO_PIN = 2; // Yellow

static const int H3LIS331DL_CS_PIN = 16;    // Blue
static const int IAM20380_CS_PIN = 6;       // Blue

#else

// 注意: nRF52832 DK では以下のピンは GPIO 以外にも役割があり避けたほうが無難です。
//
// -   P0.00 and P0.01 are used for the 32.768 kHz crystal and are not available on the connectors. See 32.768 kHz crystal for more information.
// -   P0.05, P0.06, P0.07, and P0.08 are used by the Universal Asynchronous Receiver/Transmitter (UART) connected to the interface MCU. See Virtual serial port for more information.
// -   P0.09 and P0.10 are by default used by signals NFC1 and NFC2. See NFC antenna interface for more information.
// -   P0.13–P0.20 are by default connected to the buttons and LEDs. See Buttons and LEDs for more information.
//
// <https://docs.nordicsemi.com/bundle/ug_nrf52832_dk/page/UG/dk/connector_if.html>

static const int SCK_PIN = 22;  // Orange
static const int MOSI_PIN = 23; // Green
static const int MISO_PIN = 24; // Yellow

static const int H3LIS331DL_CS_PIN = 25;    // Blue
static const int IAM20380_CS_PIN = 26;      // Blue

#endif
#endif // CONFIG_SOC_SERIES_NRF52X

////////////////////////////////////////
// nRF54L シリーズ向け
////////////////////////////////////////

#ifdef CONFIG_SOC_SERIES_NRF54LX

// 利用する SPIM (SPI マスター) のインスタンス番号 (SPIM20 なら 20)
// 同時に利用する UART の番号 (UART20 の "20") と重ならないようにする。
#define SPIM_INST_IDX 21

#ifdef GPIO_PINS_PROD

// 納品向け基板は未設計につき、ピンは未定義

#else 

// nRF54L15 DK を利用

// この設定で動かすには、Board Configurator で以下の設定をすること。
//   - "Connect port VCOM1": 無効
//       (USBの仮想COMポートと nRF54L15 の UART1を接続しない)

// nRF54L15 DK での マイコンのGPIOは、デフォルトでは、
//   オンボードのデバイスに接続されている場合がある → 別目的で使うには切り離しが必要
//   PORT P0～P2のピンヘッダにつながっていない場合がある → ピンヘッダから使うにはnRF54L15とピンヘッダの接続が必要
//     https://docs.nordicsemi.com/bundle/ug_nrf54l15_dk/page/UG/nRF54L15_DK/hw_desription/connector_if.html
//   これらの切り替えにはソフトウェア的に行われ、Board Configurator というパソコン用の専用ツールを使う。
//   まず nRF Connect for Desktop をインストールし、そこからインストールできる。
//     https://docs.nordicsemi.com/bundle/ug_nrf54l15_dk/page/UG/nRF54L15_DK/hw_desription/board_control.html


#include <hal/nrf_gpio.h>

// nRF54L のピンは P1.03 のようにポート番号(1)とピン番号(03)の組で表すのに対し、
// API上は1つの整数で表す。
// 前者から後者に変換するにはNRF_GPIO_PIN_MAP(port, pin)を使う。
// (実際には port * 32 + pin が API上のピン番号となる模様)

// GPIO P1.xx (ペリフェラル電源ドメイン)
static const int SCK_PIN = NRF_GPIO_PIN_MAP(1, 8);   // Orange, Button 2と共通
static const int MOSI_PIN = NRF_GPIO_PIN_MAP(1, 11); // Green
static const int MISO_PIN = NRF_GPIO_PIN_MAP(1, 12); // Yellow

static const int H3LIS331DL_CS_PIN = NRF_GPIO_PIN_MAP(1, 6);    // Blue, defaultではUART20 RTSだがそこからはoverlayで切り離して利用
static const int IAM20380_CS_PIN = NRF_GPIO_PIN_MAP(1, 7);      // Blue, defaultではUART20 CTSだがそこからはoverlayで切り離して利用
static const int MMC5983_CS_PIN = NRF_GPIO_PIN_MAP(1, 10);

#endif

#endif // CONFIG_SOC_SERIES_NRF54LX
