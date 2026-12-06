"""MSP (Betaflight): один UART між Pi і польотним контролером.

Pi опитує кути й висоту (MSP v1) і тим самим каналом надсилає «GPS»
(MSP v2, MSP2_SENSOR_GPS; у Betaflight — gps_provider = MSP).
"""

from __future__ import annotations

import bisect
import struct
import threading
import time
from collections import deque

from .navigator import Attitude
from .timebase import now

MSP_ATTITUDE = 108
MSP_ALTITUDE = 109
MSP2_SENSOR_GPS = 0x1F03


def encode_request(cmd: int, payload: bytes = b"") -> bytes:
    if len(payload) > 255 or not 0 <= cmd <= 255:
        raise ValueError("MSP v1: команда і довжина мають уміщатися в байт")
    checksum = len(payload) ^ cmd
    for b in payload:
        checksum ^= b
    return b"$M<" + bytes([len(payload), cmd]) + payload + bytes([checksum])


def crc8_dvb_s2(data: bytes, crc: int = 0) -> int:
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0xD5) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def encode_v2(cmd: int, payload: bytes = b"") -> bytes:
    """Кадр MSP v2 від Pi до FC: $X< прапорець, команда, довжина, дані, CRC8 DVB-S2."""
    head = struct.pack("<BHH", 0, cmd, len(payload))
    return b"$X<" + head + payload + bytes([crc8_dvb_s2(head + payload)])


class MspParser:
    """Потоковий розбір відповідей `$M>` / `$M!`. Сміття між кадрами пропускається."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[tuple[int, bytes, bool]]:
        """Повертає список (команда, дані, це_помилка)."""
        self._buf += data
        out = []
        while True:
            start = self._buf.find(b"$M")
            if start < 0:
                # Останній байт може бути початком "$M".
                keep = 1 if self._buf.endswith(b"$") else 0
                del self._buf[: len(self._buf) - keep]
                return out
            del self._buf[:start]
            if len(self._buf) < 5:
                return out
            if self._buf[2] not in (ord(">"), ord("!")):
                del self._buf[:2]
                continue
            size, cmd = self._buf[3], self._buf[4]
            total = 6 + size
            if len(self._buf) < total:
                return out
            payload = bytes(self._buf[5 : 5 + size])
            checksum = size ^ cmd
            for b in payload:
                checksum ^= b
            if checksum == self._buf[5 + size]:
                out.append((cmd, payload, self._buf[2] == ord("!")))
                del self._buf[:total]
            else:
                del self._buf[:2]


def decode_attitude(payload: bytes) -> Attitude:
    """MSP_ATTITUDE: roll, pitch (0.1°), yaw (°)."""
    roll, pitch, yaw = struct.unpack_from("<3h", payload)
    return Attitude(roll / 10.0, pitch / 10.0, float(yaw))


def decode_altitude(payload: bytes) -> float:
    """MSP_ALTITUDE: висота від точки армінгу, см (int32). Повертає метри."""
    (alt_cm,) = struct.unpack_from("<i", payload)
    return alt_cm / 100.0


class AttitudeHistory:
    """Кути з мітками часу; інтерполяція на момент кадру."""

    def __init__(self, maxlen: int = 400):
        self._t: deque[float] = deque(maxlen=maxlen)
        self._a: deque[Attitude] = deque(maxlen=maxlen)

    def add(self, t: float, att: Attitude) -> None:
        self._t.append(t)
        self._a.append(att)

    def latest_time(self) -> float | None:
        return self._t[-1] if self._t else None

    def at(self, t: float) -> Attitude | None:
        if not self._t:
            return None
        times = list(self._t)
        i = bisect.bisect_left(times, t)
        if i <= 0:
            return self._a[0]
        if i >= len(times):
            return self._a[-1]
        t0, t1 = times[i - 1], times[i]
        a0, a1 = self._a[i - 1], self._a[i]
        k = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
        dyaw = (a1.yaw_deg - a0.yaw_deg + 180.0) % 360.0 - 180.0
        return Attitude(a0.roll_deg + k * (a1.roll_deg - a0.roll_deg),
                        a0.pitch_deg + k * (a1.pitch_deg - a0.pitch_deg),
                        (a0.yaw_deg + k * dyaw) % 360.0)


class MspLink(threading.Thread):
    """Фоновий потік: опитує FC і зберігає кути та висоту."""

    def __init__(self, port: str, baudrate: int = 115200, slow_poll_every: int = 3,
                 reply_timeout: float = 0.05):
        super().__init__(daemon=True, name="msp")
        import serial  # pyserial

        self._ser = serial.Serial(port, baudrate, timeout=0)
        self._parser = MspParser()
        self._slow_every = max(1, slow_poll_every)
        self._timeout = reply_timeout
        self._lock = threading.Lock()
        self._history = AttitudeHistory()
        self._alt: tuple[float, float] | None = None
        self._pending_gps: bytes | None = None
        self._running = threading.Event()
        self.timeouts = 0

    def attitude_at(self, t: float, max_age: float) -> Attitude | None:
        with self._lock:
            last = self._history.latest_time()
            if last is None or t - last > max_age:
                return None
            return self._history.at(t)

    def altitude(self, t: float, max_age: float) -> float | None:
        with self._lock:
            if self._alt is None or t - self._alt[0] > max_age:
                return None
            return self._alt[1]

    def send_gps(self, payload: bytes) -> None:
        """Дані MSP2_SENSOR_GPS; відправляються з потоку обміну (порт — один)."""
        with self._lock:
            self._pending_gps = payload

    def stop(self) -> None:
        self._running.clear()
        self.join(timeout=1.0)
        self._ser.close()

    def _request(self, cmd: int) -> bytes | None:
        self._ser.write(encode_request(cmd))
        deadline = time.monotonic() + self._timeout
        while time.monotonic() < deadline:
            data = self._ser.read(self._ser.in_waiting or 1)
            if not data:
                time.sleep(0.0005)
                continue
            for rcmd, payload, is_err in self._parser.feed(data):
                if rcmd == cmd:
                    return None if is_err else payload
        self.timeouts += 1
        return None

    def run(self) -> None:
        self._running.set()
        i = 0
        while self._running.is_set():
            with self._lock:
                gps, self._pending_gps = self._pending_gps, None
            if gps is not None:
                # Відповіді не чекаємо; підтвердження FC ($X>) парсер пропустить.
                self._ser.write(encode_v2(MSP2_SENSOR_GPS, gps))
            t_req = now()
            p = self._request(MSP_ATTITUDE)
            if p is not None and len(p) >= 6:
                # Мітка — середина запиту: так менше похибка від затримки обміну.
                t = (t_req + now()) / 2
                with self._lock:
                    self._history.add(t, decode_attitude(p))
            if i % self._slow_every == 0:
                p = self._request(MSP_ALTITUDE)
                if p is not None and len(p) >= 4:
                    with self._lock:
                        self._alt = (now(), decode_altitude(p))
            i += 1
            time.sleep(0.002)
