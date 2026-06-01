# Premo BLE / JSON Data Format

This document describes the BLE packet header and the saved JSON structure used by the Premo project.

## BLE Header (28 bytes)

- `magic` (uint32, little-endian): 0xA5A5A5A5
- `body_len` (uint32, little-endian): number of bytes in the body (frames * 18)
- `flags` (uint32, little-endian): bit flags (currently used for optional fields)
- `event_seq` (uint32, little-endian): firmware event sequence id (incrementing per event)
- `t0_ms` (uint32, little-endian): device uptime in milliseconds at extraction start
- `sensor_model_id` (uint32, little-endian): optional sensor model identifier (0 == unknown)
- `accel_ug_per_lsb` (uint32, little-endian): optional accel scale in micro-g per LSB (µg/LSB). 0 == unknown.

Each frame in the body is 18 bytes with the following little-endian struct:

- `int16 ax, ay, az`  (raw accel LSB)
- `int16 gx, gy, gz`  (raw gyro LSB)
- `uint16 mx, my, mz` (raw mag uint16 with center offset 32768)

BYTES_PER_SAMPLE = 18

## Host-side decoding (services/local_bridge.py)

- The host decodes frames using `struct` and converts raw ints to physical units.
- Accelerometer values are reported as `ax_mg`, `ay_mg`, `az_mg` in milli-g (mg).
- Gyro values are reported as `gx_dps`, `gy_dps`, `gz_dps` in degrees-per-second (dps).
- Magnetometer values are reported as `mx_ut`, `my_ut`, `mz_ut` in micro-Tesla (µT).

### Dynamic accel scale detection

When the header has `accel_ug_per_lsb` (non-zero), the host uses that value
first for converting accel raw LSB to mg.

Current firmware sends `accel_ug_per_lsb = 488` (≈0.488 mg/LSB), so the host
decoding path should use this value directly.

If `accel_ug_per_lsb` is missing or invalid, the host falls back to a
best-effort estimate from the first samples, and then to a safe default
(≈0.48828125 mg/LSB) if estimation is implausible.

### Host receive sequence

- Each received swing event is assigned an incremental `host_rx_seq` (host-side
  counter) and included in the saved event meta. This helps detect missed or
  duplicate saves on the host even when the firmware does not include per-frame
  sequence numbers.

## Saved JSON structure

Example:

```
{
  "meta": {
    "header_magic": "0xA5A5A5A5",
    "header_body_len": 20736,
    "header_flags": 0,
    "magic_ok": true,
    "samples": 1152,
    "hz_nominal": 960,
    "window_ms": 1200,
    "received_at": "2026-04-06T15:24:55",
    "connected_address": "CE:89:C7:B2:C1:3E",
    "source": "ble",
    "dataset_id": "20260406_152455",
    "created_at": "2026-04-06T15:24:55",
    "saved_at": "2026-04-06T15:24:56",
    "detected_accel_mg_per_lsb": 0.48828125,
    "host_rx_seq": 12
  },
  "raw": {
    "ax_mg": [...],
    "ay_mg": [...],
    "az_mg": [...],
    "gx_dps": [...],
    "gy_dps": [...],
    "gz_dps": [...],
    "mx_ut": [...],
    "my_ut": [...],
    "mz_ut": [...]
  }
}
```

## Notes & Recommendations

- The header now includes `sensor_model_id` and `accel_ug_per_lsb` (µg/LSB).
  If the firmware sets `accel_ug_per_lsb` (non-zero) the host will prefer that
  value for converting raw accel LSB → mg. When `accel_ug_per_lsb` is 0 the
  host may fall back to a per-model mapping or its best-effort estimator.

- Current firmware assumptions on the receiver side:
  - LSM6DSV event stream at 960 Hz
  - 1152 frames per event (1000 ms pre-impact + 200 ms post-impact)
  - `accel_ug_per_lsb = 488`
  - `mag_x/y/z` are currently 0 in live BLE payloads

- Known `sensor_model_id` values (shared by firmware and host):
  - `0`: SENSOR_MODEL_UNKNOWN
  - `1`: SENSOR_MODEL_H3LIS331DL
  - `2`: SENSOR_MODEL_IAM20380_LSM6DSV
  - `3`: SENSOR_MODEL_MMC5983

- Use the `tools/validate_swing_data.py` script to validate saved JSONs and to
  compare HPF vs orientation-based velocity estimators.

