from __future__ import annotations

import asyncio
import copy
import logging
import struct
import threading
from dataclasses import asdict
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from bleak import BleakClient
from bleak import BleakScanner
import numpy as np


logger = logging.getLogger(__name__)

MAGIC = 0xA5A5A5A5
# Extended header: magic, body_len, flags, event_seq, t0_ms, sensor_model_id, accel_ug_per_lsb
HEADER_FMT = "<IIIIIII"
HEADER_SIZE = struct.calcsize(HEADER_FMT)
SAMPLE_FMT = "<hhhhhhHHH"
BYTES_PER_SAMPLE = 18

# Accelerometer scale (mg per LSB) for LSM6DSV ±16g: 16000 mg / 32768 LSB
ACC_MG_PER_LSB = 16000.0 / 32768.0  # ≈0.48828125 mg/LSB

# Gyro scale (mdps per LSB) for LSM6DSV ±4000 dps: 4,000,000 mdps / 32768 LSB
GYRO_MDPS_PER_LSB = 4000000.0 / 32768.0  # ≈122.0703125 mdps/LSB
MAG_CENTER = 32768
MAG_UT_PER_LSB = 100.0 / 4096.0

# Sensor model identifiers (mirror firmware definitions)
SENSOR_MODEL_UNKNOWN = 0
SENSOR_MODEL_H3LIS331DL = 1
SENSOR_MODEL_IAM20380_LSM6DSV = 2
SENSOR_MODEL_MMC5983 = 3

# Mapping sensor model -> accel scale (mg per LSB) when known. Prefer header accel_ug_per_lsb
SENSOR_MODEL_TO_MG_PER_LSB = {
    SENSOR_MODEL_IAM20380_LSM6DSV: 16000.0 / 32768.0,
}

NUS_TX_UUID = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
NUS_RX_UUID = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
# Current firmware stream assumptions: 960 Hz, 1800 ms pre-impact + 200 ms post-impact.
# SWING_SAMPLES はファームウェアの EVENT_PRE_TRIGGER_MS / EVENT_POST_TRIGGER_MS 変更時に合わせて更新する。
SWING_HZ = 960
SWING_POST_TRIGGER_MS = 200    # ファームウェア EVENT_POST_TRIGGER_MS に対応
SWING_SAMPLES = 1920           # 1800ms pre + 200ms post at 960 Hz
SWING_FIXED_WINDOW_MS = int(round(1000.0 * SWING_SAMPLES / SWING_HZ))


@dataclass
class Header:
    magic: int
    body_len: int
    flags: int
    event_seq: int
    t0_ms: int
    sensor_model_id: int = 0
    accel_ug_per_lsb: int = 0


@dataclass
class DiscoveredDevice:
    name: str
    address: str
    rssi: int | None = None


def unpack_header(hb: bytes) -> Header:
    # Unpack the extended header (7 uint32 fields)
    vals = struct.unpack(HEADER_FMT, hb)
    magic = int(vals[0])
    body_len = int(vals[1])
    flags = int(vals[2])
    event_seq = int(vals[3])
    t0_ms = int(vals[4])
    sensor_model_id = int(vals[5])
    accel_ug_per_lsb = int(vals[6])
    return Header(magic, body_len, flags, event_seq, t0_ms, sensor_model_id, accel_ug_per_lsb)


def decode_block(body: bytes, preferred_accel_mg_per_lsb: float | None = None) -> tuple[
    list[float], list[float], list[float],
    list[float], list[float], list[float],
    list[float], list[float], list[float],
]:
    if len(body) % BYTES_PER_SAMPLE != 0:
        raise ValueError(f"body length {len(body)} is not multiple of {BYTES_PER_SAMPLE}")

    count = len(body) // BYTES_PER_SAMPLE

    # First unpack raw integer samples so we can make a best-effort scale estimate
    ax_raw = [0] * count
    ay_raw = [0] * count
    az_raw = [0] * count
    gx_raw = [0] * count
    gy_raw = [0] * count
    gz_raw = [0] * count
    mx_raw = [0] * count
    my_raw = [0] * count
    mz_raw = [0] * count

    for index, (ax, ay, az, gx, gy, gz, mx, my, mz) in enumerate(struct.iter_unpack(SAMPLE_FMT, memoryview(body))):
        ax_raw[index] = int(ax)
        ay_raw[index] = int(ay)
        az_raw[index] = int(az)
        gx_raw[index] = int(gx)
        gy_raw[index] = int(gy)
        gz_raw[index] = int(gz)
        mx_raw[index] = int(mx)
        my_raw[index] = int(my)
        mz_raw[index] = int(mz)

    # If firmware provided a preferred accel scale (mg/LSB), use it when plausible.
    if preferred_accel_mg_per_lsb is not None:
        try:
            if 0.05 < float(preferred_accel_mg_per_lsb) < 5.0:
                accel_scale = float(preferred_accel_mg_per_lsb)
            else:
                accel_scale = ACC_MG_PER_LSB
        except Exception:
            accel_scale = ACC_MG_PER_LSB
    else:
        # Best-effort accel scale estimation: assume mean gravity ~1000 mg in a
        # stationary window at the start of the buffer. If estimation is plausible,
        # override the default ACC_MG_PER_LSB. Otherwise fall back to configured value.
        accel_scale = ACC_MG_PER_LSB
        try:
            first_n = min(200, count)
            if first_n > 0:
                ax_a = np.asarray(ax_raw[:first_n], dtype=float)
                ay_a = np.asarray(ay_raw[:first_n], dtype=float)
                az_a = np.asarray(az_raw[:first_n], dtype=float)
                raw_mag_mean = float(np.mean(np.sqrt(ax_a * ax_a + ay_a * ay_a + az_a * az_a)))
                if raw_mag_mean > 0.0:
                    est = 1000.0 / raw_mag_mean
                    # plausible per-LSB ranges: 0.05 .. 5.0 mg/LSB
                    if 0.05 < est < 5.0:
                        accel_scale = est
        except Exception:
            accel_scale = ACC_MG_PER_LSB

    ax_mg, ay_mg, az_mg = [0.0] * count, [0.0] * count, [0.0] * count
    gx_dps, gy_dps, gz_dps = [0.0] * count, [0.0] * count, [0.0] * count
    mx_ut, my_ut, mz_ut = [0.0] * count, [0.0] * count, [0.0] * count

    for index in range(count):
        ax_mg[index] = ax_raw[index] * accel_scale
        ay_mg[index] = ay_raw[index] * accel_scale
        az_mg[index] = az_raw[index] * accel_scale
        gx_dps[index] = gx_raw[index] * (GYRO_MDPS_PER_LSB / 1000.0)
        gy_dps[index] = gy_raw[index] * (GYRO_MDPS_PER_LSB / 1000.0)
        gz_dps[index] = gz_raw[index] * (GYRO_MDPS_PER_LSB / 1000.0)
        mx_ut[index] = (mx_raw[index] - MAG_CENTER) * MAG_UT_PER_LSB
        my_ut[index] = (my_raw[index] - MAG_CENTER) * MAG_UT_PER_LSB
        mz_ut[index] = (mz_raw[index] - MAG_CENTER) * MAG_UT_PER_LSB

    return ax_mg, ay_mg, az_mg, gx_dps, gy_dps, gz_dps, mx_ut, my_ut, mz_ut, accel_scale


class PremoBleManager:
    def __init__(self) -> None:
        self.client: BleakClient | None = None
        self.connected_address: str | None = None
        self._swing_callback: Any = None
        self._notify_callback: Any = None
        self._bad_magic_callback: Any = None
        self._listening = False
        self._notify_char_uuid: str | None = None
        self._header_bytes = bytearray()
        self._body_bytes = bytearray()
        self._current_header: Header | None = None

    async def scan_devices(self, timeout: float = 5.0, premo_only: bool = True) -> list[DiscoveredDevice]:
        devices = await BleakScanner.discover(timeout=timeout)
        discovered: list[DiscoveredDevice] = []
        for device in devices:
            name = (device.name or "").strip()
            if premo_only and "premo" not in name.lower():
                continue
            # Prefer RSSI from metadata (newer Bleak versions) to avoid deprecation warning
            rssi_val = None
            metadata = getattr(device, "metadata", None)
            if metadata and isinstance(metadata, dict) and "rssi" in metadata:
                rssi_val = metadata.get("rssi")
            else:
                rssi_val = getattr(device, "rssi", None)
            discovered.append(
                DiscoveredDevice(
                    name=name or "(no name)",
                    address=device.address,
                    rssi=rssi_val,
                )
            )
        discovered.sort(key=lambda item: (item.name.lower(), item.address))
        return discovered

    async def connect(self, address: str) -> None:
        if self.client and self.client.is_connected:
            if self.connected_address == address:
                return
            await self.disconnect()

        self.client = BleakClient(address)
        await self.client.connect()
        self.connected_address = address

    async def disconnect(self) -> None:
        if self.client:
            try:
                await self.stop_swing_listener()
            except Exception:
                pass
            try:
                await self.client.disconnect()
            finally:
                self.client = None
                self.connected_address = None

    def _reset_rx_state(self) -> None:
        self._header_bytes.clear()
        self._body_bytes.clear()
        self._current_header = None

    async def _get_services_compat(self) -> Any:
        """Get services with compatibility across Bleak API versions."""
        if not self.client:
            raise RuntimeError("Not connected")
        get_services = getattr(self.client, "get_services", None)
        if callable(get_services):
            return await get_services()
        return self.client.services

    def _on_swing_notify(self, _sender: Any, data: bytearray) -> None:
        logger.debug("notify received from %s size=%d notify_uuid=%s", _sender, len(data), self._notify_char_uuid)

        if self._notify_callback:
            try:
                self._notify_callback(len(data))
            except Exception:
                pass

        if self._current_header is None:
            self._header_bytes.extend(data)
            if len(self._header_bytes) >= HEADER_SIZE:
                header = unpack_header(bytes(self._header_bytes[:HEADER_SIZE]))
                if header.magic != MAGIC:
                    logger.warning("Bad magic: 0x%08X", header.magic)
                    if self._bad_magic_callback:
                        try:
                            self._bad_magic_callback(header.magic)
                        except Exception:
                            pass
                    self._reset_rx_state()
                    return
                self._current_header = header
                extra = self._header_bytes[HEADER_SIZE:]
                self._header_bytes.clear()
                if extra:
                    self._body_bytes.extend(extra)
        else:
            self._body_bytes.extend(data)

        if self._current_header is not None and len(self._body_bytes) >= self._current_header.body_len:
            header = self._current_header
            body = bytes(self._body_bytes[:header.body_len])
            meta = {
                "header_magic": f"0x{header.magic:08X}",
                "header_body_len": header.body_len,
                "header_flags": header.flags,
                "header_event_seq": int(header.event_seq),
                "header_t0_ms": int(header.t0_ms),
                "header_sensor_model_id": int(getattr(header, 'sensor_model_id', 0)),
                "header_accel_ug_per_lsb": int(getattr(header, 'accel_ug_per_lsb', 0)),
                "magic_ok": True,
                "samples": header.body_len // BYTES_PER_SAMPLE if header.body_len else 0,
            }
            self._reset_rx_state()
            if self._swing_callback:
                self._swing_callback(header, body, meta)

    async def start_swing_listener(self, callback: Any, notify_callback: Any = None, bad_magic_callback: Any = None) -> None:
        if not self.client or not self.client.is_connected:
            raise RuntimeError("Not connected")
        if self._listening:
            return

        self._swing_callback = callback
        self._notify_callback = notify_callback
        self._bad_magic_callback = bad_magic_callback
        self._notify_char_uuid = None
        self._reset_rx_state()
        # Try to start notify on the expected NUS_TX_UUID; if not present, pick any notify-capable characteristic.
        try:
            services = await self._get_services_compat()
            chosen_uuid: str | None = None

            # Log available services/characteristics for debugging
            for service in services:
                logger.debug("Service %s: %s", service.uuid, service.description if hasattr(service, 'description') else '')
                for ch in service.characteristics:
                    props = getattr(ch, 'properties', None)
                    logger.debug("  Char %s props=%s", ch.uuid, props)

            # First try canonical NUS_TX_UUID
            for service in services:
                for ch in service.characteristics:
                    if ch.uuid.lower() == NUS_TX_UUID:
                        chosen_uuid = ch.uuid
                        break
                if chosen_uuid:
                    break

            # Fallback: pick first notify-capable characteristic
            if not chosen_uuid:
                for service in services:
                    for ch in service.characteristics:
                        props = getattr(ch, "properties", [])
                        if "notify" in props or "indicate" in props:
                            chosen_uuid = ch.uuid
                            break
                    if chosen_uuid:
                        break

            if not chosen_uuid:
                logger.warning("No notify-capable characteristic found on device %s", self.client)
                raise RuntimeError("No notify-capable characteristic found")

            await self.client.start_notify(chosen_uuid, self._on_swing_notify)
            self._notify_char_uuid = chosen_uuid
            self._listening = True
            logger.info("Started notify on characteristic %s", chosen_uuid)
        except Exception as exc:
            logger.exception("Failed to start notify: %s", exc)
            raise

    async def stop_swing_listener(self) -> None:
        if self._listening and self.client and self.client.is_connected:
            stop_uuid = self._notify_char_uuid or NUS_TX_UUID
            try:
                await self.client.stop_notify(stop_uuid)
                logger.info("Stopped notify on characteristic %s", stop_uuid)
            except Exception as exc:
                logger.warning("Failed to stop notify on %s: %s", stop_uuid, exc)
        self._listening = False
        self._notify_char_uuid = None
        self._swing_callback = None
        self._notify_callback = None
        self._bad_magic_callback = None
        self._reset_rx_state()


class LocalPremoBridge:
    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_ready = threading.Event()
        self._state_lock = threading.Lock()
        self._worker_lock = threading.Lock()
        self._manager: PremoBleManager | None = None
        self._latest_swing_event: dict[str, Any] | None = None
        self._last_error: str | None = None
        self._connected = False
        self._connected_address: str | None = None
        self._rx_notify_packets = 0
        self._rx_bad_magic = 0
        self._rx_last_notify_at: str | None = None
        self._rx_last_event_at: str | None = None
        self._rx_event_counter = 0
        self._worker: threading.Thread | None = None
        self._start_worker_locked()

    def _start_worker_locked(self) -> None:
        self._loop = None
        self._manager = None
        self._loop_ready.clear()
        self._worker = threading.Thread(
            target=self._run_event_loop,
            name="PremoBleLoop",
            daemon=True,
        )
        self._worker.start()
        if not self._loop_ready.wait(timeout=8.0):
            raise RuntimeError("BLE event loop failed to initialize")

    def _is_worker_healthy(self) -> bool:
        worker = self._worker
        loop = self._loop
        return (
            worker is not None
            and worker.is_alive()
            and loop is not None
            and loop.is_running()
        )

    def _ensure_worker_ready(self) -> None:
        if self._is_worker_healthy():
            return

        with self._worker_lock:
            if self._is_worker_healthy():
                return
            logger.warning("BLE worker is not healthy; restarting loop thread")

            old_loop = self._loop
            self._loop = None
            self._manager = None
            if old_loop is not None:
                try:
                    if old_loop.is_running():
                        old_loop.call_soon_threadsafe(old_loop.stop)
                except Exception:
                    pass

            self._start_worker_locked()
            self._store_error("BLE event loop restarted")

    def _run_event_loop(self) -> None:
        loop = asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(loop)
            self._loop = loop
            self._manager = PremoBleManager()
            self._loop_ready.set()
            loop.run_forever()
        except Exception:
            logger.exception("BLE event loop thread crashed")
            self._store_error("BLE event loop crashed")
        finally:
            try:
                pending = asyncio.all_tasks()
            except Exception:
                pending = set()
            for task in pending:
                try:
                    task.cancel()
                except Exception:
                    pass
            if pending:
                try:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                except Exception:
                    pass
            try:
                loop.close()
            except Exception:
                pass

            self._loop = None
            self._manager = None
            if not self._loop_ready.is_set():
                self._loop_ready.set()

            with self._state_lock:
                self._connected = False
                self._connected_address = None
                if self._last_error is None:
                    self._last_error = "BLE event loop stopped"

    def _call(self, coroutine: Any, timeout: float = 30.0) -> Any:
        self._ensure_worker_ready()
        loop = self._loop
        if loop is None:
            raise RuntimeError("BLE event loop is not ready")

        try:
            future = asyncio.run_coroutine_threadsafe(coroutine, loop)
        except Exception:
            try:
                close_fn = getattr(coroutine, "close", None)
                if callable(close_fn):
                    close_fn()
            except Exception:
                pass
            raise

        try:
            return future.result(timeout=timeout)
        except Exception as exc:
            self._store_error(f"BLE call failed: {exc}")
            raise

    def _store_error(self, message: str | None) -> None:
        with self._state_lock:
            self._last_error = message

    def _on_swing_event(self, header: Header, body: bytes, meta: dict[str, Any]) -> None:
        try:
            logger.info("Assembled swing event: samples=%s header_body_len=%s", meta.get("samples"), meta.get("header_body_len"))
            # Prefer firmware-provided accel scale when present (accel_ug_per_lsb in µg/LSB).
            preferred_accel_mg_per_lsb = None
            try:
                if getattr(header, "accel_ug_per_lsb", 0):
                    preferred_accel_mg_per_lsb = float(header.accel_ug_per_lsb) / 1000.0
                elif getattr(header, "sensor_model_id", 0):
                    preferred_accel_mg_per_lsb = SENSOR_MODEL_TO_MG_PER_LSB.get(header.sensor_model_id)
            except Exception:
                preferred_accel_mg_per_lsb = None

            ax_mg, ay_mg, az_mg, gx_dps, gy_dps, gz_dps, mx_ut, my_ut, mz_ut, detected_accel_mg_per_lsb = decode_block(body, preferred_accel_mg_per_lsb)

            def _axis_diag(values: list[float]) -> dict[str, Any]:
                if not values:
                    return {"min": None, "max": None, "unique": 0}
                return {
                    "min": float(min(values)),
                    "max": float(max(values)),
                    "unique": int(len(set(values))),
                }

            ax_diag = _axis_diag(ax_mg)
            ay_diag = _axis_diag(ay_mg)
            az_diag = _axis_diag(az_mg)

            accel_all_axes_flat = (
                ax_diag["unique"] == 1 and
                ay_diag["unique"] == 1 and
                az_diag["unique"] == 1
            )

            accel_flat_hint = None
            if accel_all_axes_flat:
                if ax_diag["min"] == -98.0 and ay_diag["min"] == -98.0 and az_diag["min"] == -98.0:
                    accel_flat_hint = "accel all -98mg (raw -1 LSB equivalent): H3LIS SPI read all-0xFF likely"
                else:
                    accel_flat_hint = "accel all axes are flat"

            with self._state_lock:
                connected_address = self._connected_address
                seq = int(self._rx_event_counter)
                self._rx_event_counter = seq + 1
            actual_samples = meta.get("samples") or SWING_SAMPLES
            actual_window_ms = int(round(1000.0 * actual_samples / SWING_HZ))
            result = {
                "meta": {
                    **meta,
                    "hz_nominal": SWING_HZ,
                    "window_ms": actual_window_ms,
                    "received_at": datetime.now().isoformat(timespec="seconds"),
                    "connected_address": connected_address,
                    "source": "ble",
                    "header_flags": header.flags,
                    "diag_accel_flat": accel_all_axes_flat,
                    "diag_accel_ax": ax_diag,
                    "diag_accel_ay": ay_diag,
                    "diag_accel_az": az_diag,
                    "diag_accel_hint": accel_flat_hint,
                    "detected_accel_mg_per_lsb": float(detected_accel_mg_per_lsb),
                    "preferred_accel_mg_per_lsb": float(preferred_accel_mg_per_lsb) if preferred_accel_mg_per_lsb is not None else None,
                    "host_rx_seq": seq,
                },
                "raw": {
                    "ax_mg": ax_mg,
                    "ay_mg": ay_mg,
                    "az_mg": az_mg,
                    "gx_dps": gx_dps,
                    "gy_dps": gy_dps,
                    "gz_dps": gz_dps,
                    "mx_ut": mx_ut,
                    "my_ut": my_ut,
                    "mz_ut": mz_ut,
                },
            }
            with self._state_lock:
                self._latest_swing_event = result
                self._last_error = None
                self._rx_last_event_at = datetime.now().isoformat(timespec="seconds")
            logger.info("Stored latest swing event (address=%s) samples=%s", connected_address, len(result.get('raw', {}).get('ax_mg', [])))
        except Exception as exc:
            self._store_error(f"swing event processing error: {exc}")

    def _on_notify_packet(self, size: int) -> None:
        _ = size
        with self._state_lock:
            self._rx_notify_packets += 1
            self._rx_last_notify_at = datetime.now().isoformat(timespec="seconds")

    def _on_bad_magic(self, magic: int) -> None:
        with self._state_lock:
            self._rx_bad_magic += 1
            self._last_error = f"rx bad magic: 0x{magic:08X}"

    async def _scan_devices(self, timeout: float, premo_only: bool) -> list[dict[str, Any]]:
        if self._manager is None:
            raise RuntimeError("BLE manager is not ready")
        devices = await self._manager.scan_devices(timeout=timeout, premo_only=premo_only)
        return [asdict(device) for device in devices]

    def scan_devices(self, timeout: float = 5.0, premo_only: bool = True) -> list[dict[str, Any]]:
        try:
            devices = self._call(self._scan_devices(timeout, premo_only), timeout=max(timeout + 5.0, 10.0))
            self._store_error(None)
            return devices
        except Exception as exc:
            self._store_error(f"scan failed: {exc}")
            raise

    async def _connect(self, address: str) -> None:
        if self._manager is None:
            raise RuntimeError("BLE manager is not ready")
        await self._manager.connect(address)
        try:
            await self._manager.start_swing_listener(
                self._on_swing_event,
                notify_callback=self._on_notify_packet,
                bad_magic_callback=self._on_bad_magic,
            )
        except Exception:
            # Roll back connection if listener setup fails.
            await self._manager.disconnect()
            raise

    def connect(self, address: str) -> None:
        logger.info("Connecting to BLE device %s", address)
        try:
            self._call(self._connect(address), timeout=20.0)
            logger.info("Connected to BLE device %s", address)
            with self._state_lock:
                self._connected = True
                self._connected_address = address
                self._last_error = None
                self._rx_notify_packets = 0
                self._rx_bad_magic = 0
                self._rx_last_notify_at = None
                self._rx_last_event_at = None
        except Exception as exc:
            with self._state_lock:
                self._connected = False
                self._connected_address = None
            self._store_error(f"connect failed: {exc}")
            raise

    async def _disconnect(self) -> None:
        if self._manager is None:
            return
        await self._manager.disconnect()

    def disconnect(self) -> None:
        try:
            self._call(self._disconnect(), timeout=15.0)
        finally:
            with self._state_lock:
                self._connected = False
                self._connected_address = None

    def health(self) -> dict[str, Any]:
        with self._state_lock:
            return {
                "ok": True,
                "connected": self._connected,
                "address": self._connected_address,
                "last_error": self._last_error,
                "has_buffered_swing": self._latest_swing_event is not None,
                "rx_notify_packets": self._rx_notify_packets,
                "rx_bad_magic": self._rx_bad_magic,
                "rx_last_notify_at": self._rx_last_notify_at,
                "rx_last_event_at": self._rx_last_event_at,
                "ble_loop_alive": self._is_worker_healthy(),
            }

    def latest_swing(self) -> dict[str, Any] | None:
        with self._state_lock:
            if self._latest_swing_event is None:
                return None
            return copy.deepcopy(self._latest_swing_event)

    def clear_latest_swing(self) -> None:
        with self._state_lock:
            self._latest_swing_event = None


_bridge_singleton: LocalPremoBridge | None = None
_bridge_singleton_lock = threading.Lock()


def get_local_bridge() -> LocalPremoBridge:
    global _bridge_singleton
    with _bridge_singleton_lock:
        if _bridge_singleton is None:
            _bridge_singleton = LocalPremoBridge()
        return _bridge_singleton