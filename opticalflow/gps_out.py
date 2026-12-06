"""Емуляція GPS для польотного контролера: MSP2_SENSOR_GPS (основний) або NMEA.

Betaflight отримує «координати» і сам тримає позицію / повертає додому.
Коли трекінг втрачено, фікс пропадає (0 супутників, тип фіксу 0) — FC не
літає за хибними даними.
"""

from __future__ import annotations

import math
import struct
from datetime import datetime, timedelta, timezone
from typing import Callable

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


def _hdop(valid: bool, quality: float) -> float:
    """Гірша кореляція → більший HDOP: FC бачить, що точність падає."""
    return max(0.7, min(5.0, 0.3 / max(quality, 0.06))) if valid else 99.9


def build_nmea(lat: float, lon: float, alt_msl: float, v_north: float, v_east: float,
               valid: bool, quality: float, when: datetime | None = None) -> bytes:
    when = when or datetime.now(timezone.utc)
    hhmmss = when.strftime("%H%M%S") + f".{when.microsecond // 10000:02d}"
    ddmmyy = when.strftime("%d%m%y")
    la, ns = _lat(lat)
    lo, ew = _lon(lon)
    hdop = _hdop(valid, quality)
    if valid:
        sats, fix, status, mode = 12, 1, "A", 3
    else:
        sats, fix, status, mode = 0, 0, "V", 1
    speed = math.hypot(v_north, v_east)
    course = math.degrees(math.atan2(v_east, v_north)) % 360.0
    sat_ids = ",".join(f"{i:02d}" for i in range(1, sats + 1)) + "," * (12 - sats)
    gga = (f"GPGGA,{hhmmss},{la},{ns},{lo},{ew},{fix},{sats:02d},{hdop:.1f},"
           f"{alt_msl:.1f},M,0.0,M,,")
    rmc = (f"GPRMC,{hhmmss},{status},{la},{ns},{lo},{ew},{speed * MS_TO_KNOTS:.2f},"
           f"{course:.1f},{ddmmyy},,,{'A' if valid else 'N'}")
    gsa = f"GPGSA,A,{mode},{sat_ids},{hdop:.1f},{hdop:.1f},{hdop:.1f}"
    return sentence(gga) + sentence(rmc) + sentence(gsa)


GPS_EPOCH = datetime(1980, 1, 6, tzinfo=timezone.utc)
SENSOR_GPS_FORMAT = "<BHIBBHHHHiiiiiiHHHBBBBB"   # 52 байти, порядок полів як у Betaflight/INAV


def build_msp_sensor_gps(lat: float, lon: float, alt_msl: float, v_north: float, v_east: float,
                         valid: bool, quality: float, when: datetime | None = None) -> bytes:
    """Дані MSP2_SENSOR_GPS: координати ·1e7, висота й швидкості в см, курс у сотих градуса."""
    when = when or datetime.now(timezone.utc)
    since = when - GPS_EPOCH
    week = since.days // 7
    tow_ms = int((since - timedelta(weeks=week)).total_seconds() * 1000)
    hdop = _hdop(valid, quality)
    course = math.degrees(math.atan2(v_east, v_north)) % 360.0
    return struct.pack(
        SENSOR_GPS_FORMAT,
        0, week, tow_ms,
        3 if valid else 0, 12 if valid else 0,
        int(min(hdop * 250, 65535)), int(min(hdop * 400, 65535)), 50,   # точності, см і см/с
        int(min(hdop * 100, 65535)),
        round(lon * 1e7), round(lat * 1e7), round(alt_msl * 100),
        round(v_north * 100), round(v_east * 100), 0,
        int(course * 100) % 36000, 65535,                                   # 65535 — курсу корпусу немає
        when.year, when.month, when.day, when.hour, when.minute, when.second)


class GpsOutput:
    """protocol "msp": write — MspLink.send_gps; "nmea": write — запис у послідовний порт."""

    def __init__(self, write: Callable[[bytes], None], protocol: str,
                 home_lat: float, home_lon: float, home_alt_m: float):
        self._write = write
        self.protocol = protocol
        self.home_lat, self.home_lon, self.home_alt = home_lat, home_lon, home_alt_m

    def send(self, north: float, east: float, height_m: float, v_north: float, v_east: float,
             valid: bool, quality: float) -> None:
        lat, lon = local_to_latlon(north, east, self.home_lat, self.home_lon)
        build = build_msp_sensor_gps if self.protocol == "msp" else build_nmea
        data = build(lat, lon, self.home_alt + height_m, v_north, v_east, valid, quality)
        try:
            self._write(data)
        except Exception:  # переповнений буфер — пропускаємо цей пакет
            pass
