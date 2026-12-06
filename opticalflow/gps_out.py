"""Емуляція GPS-модуля (NMEA) для польотного контролера.

Betaflight отримує «координати» на GPS-порт і сам тримає позицію / повертає
додому. Коли трекінг втрачено, фікс пропадає (якість 0, 0 супутників,
RMC статус V) — FC не літає за хибними даними.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone

EARTH_R = 6_378_137.0
MS_TO_KNOTS = 1.943844


def local_to_latlon(north: float, east: float, home_lat: float, home_lon: float) -> tuple[float, float]:
    lat = home_lat + math.degrees(north / EARTH_R)
    lon = home_lon + math.degrees(east / (EARTH_R * math.cos(math.radians(home_lat))))
    return lat, lon


def nmea_checksum(body: str) -> str:
    c = 0
    for ch in body.encode("ascii"):
        c ^= ch
    return f"{c:02X}"


def sentence(body: str) -> bytes:
    return f"${body}*{nmea_checksum(body)}\r\n".encode("ascii")


def _lat(lat: float) -> tuple[str, str]:
    a = abs(lat)
    d = int(a)
    return f"{d:02d}{(a - d) * 60:08.5f}", "N" if lat >= 0 else "S"


def _lon(lon: float) -> tuple[str, str]:
    a = abs(lon)
    d = int(a)
    return f"{d:03d}{(a - d) * 60:08.5f}", "E" if lon >= 0 else "W"


def build_nmea(lat: float, lon: float, alt_msl: float, v_north: float, v_east: float,
               valid: bool, quality: float, when: datetime | None = None) -> bytes:
    when = when or datetime.now(timezone.utc)
    hhmmss = when.strftime("%H%M%S") + f".{when.microsecond // 10000:02d}"
    ddmmyy = when.strftime("%d%m%y")
    la, ns = _lat(lat)
    lo, ew = _lon(lon)
    if valid:
        sats = 12
        # Гірша кореляція → більший HDOP: FC бачить, що точність падає.
        hdop = max(0.7, min(5.0, 0.3 / max(quality, 0.06)))
        fix, status, mode = 1, "A", 3
    else:
        sats, hdop, fix, status, mode = 0, 99.9, 0, "V", 1
    speed = math.hypot(v_north, v_east)
    course = math.degrees(math.atan2(v_east, v_north)) % 360.0
    sat_ids = ",".join(f"{i:02d}" for i in range(1, sats + 1)) + "," * (12 - sats)
    gga = (f"GPGGA,{hhmmss},{la},{ns},{lo},{ew},{fix},{sats:02d},{hdop:.1f},"
           f"{alt_msl:.1f},M,0.0,M,,")
    rmc = (f"GPRMC,{hhmmss},{status},{la},{ns},{lo},{ew},{speed * MS_TO_KNOTS:.2f},"
           f"{course:.1f},{ddmmyy},,,{'A' if valid else 'N'}")
    gsa = f"GPGSA,A,{mode},{sat_ids},{hdop:.1f},{hdop:.1f},{hdop:.1f}"
    return sentence(gga) + sentence(rmc) + sentence(gsa)


class GpsOutput:
    def __init__(self, port: str, baudrate: int, home_lat: float, home_lon: float, home_alt_m: float):
        import serial  # pyserial

        self._ser = serial.Serial(port, baudrate, timeout=0, write_timeout=0)
        self.home_lat, self.home_lon, self.home_alt = home_lat, home_lon, home_alt_m

    def send(self, north: float, east: float, height_m: float, v_north: float, v_east: float,
             valid: bool, quality: float) -> None:
        lat, lon = local_to_latlon(north, east, self.home_lat, self.home_lon)
        data = build_nmea(lat, lon, self.home_alt + height_m, v_north, v_east, valid, quality)
        try:
            self._ser.write(data)
        except Exception:  # переповнений буфер — пропускаємо цей пакет
            pass

    def close(self) -> None:
        self._ser.close()
