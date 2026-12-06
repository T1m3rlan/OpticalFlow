from datetime import datetime, timezone

import pytest

from opticalflow.gps_out import build_nmea, local_to_latlon, nmea_checksum


def test_checksum_known_example():
    assert nmea_checksum("GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,") == "47"


def test_local_to_latlon():
    lat, lon = local_to_latlon(1000.0, 1000.0, 50.0, 30.0)
    assert (lat - 50.0) * 111_320 == pytest.approx(1000, rel=0.01)
    assert (lon - 30.0) * 111_320 * 0.6428 == pytest.approx(1000, rel=0.01)


def _sentences(data):
    lines = data.decode().strip().split("\r\n")
    for line in lines:
        body, cs = line[1:].split("*")
        assert nmea_checksum(body) == cs
    return [l[1:].split("*")[0].split(",") for l in lines]


def test_valid_fix():
    when = datetime(2026, 12, 6, 10, 20, 30, 450000, tzinfo=timezone.utc)
    gga, rmc, gsa = _sentences(build_nmea(50.5, 30.25, 200.0, 1.0, 1.0, True, 0.5, when))
    assert gga[0] == "GPGGA" and gga[1] == "102030.45"
    assert gga[2] == "5030.00000" and gga[3] == "N"
    assert gga[4] == "03015.00000" and gga[5] == "E"
    assert gga[6] == "1" and gga[7] == "12"
    assert rmc[2] == "A" and rmc[9] == "061226"
    assert float(rmc[8]) == pytest.approx(45.0)
    assert len(gsa) == 18 and gsa[2] == "3"


def test_lost_tracking_means_no_fix():
    gga, rmc, gsa = _sentences(build_nmea(50.0, 30.0, 0, 0, 0, False, 0.0))
    assert gga[6] == "0" and gga[7] == "00"
    assert rmc[2] == "V"
    assert gsa[2] == "1"


def test_southern_western():
    gga, _, _ = _sentences(build_nmea(-10.5, -20.25, 0, 0, 0, True, 0.5))
    assert gga[3] == "S" and gga[5] == "W"


import struct

from opticalflow.gps_out import GpsOutput, build_msp_sensor_gps


def _unpack_like_betaflight(p):
    """Порядок читання полів у Betaflight (msp.c, MSP2_SENSOR_GPS)."""
    assert len(p) == 52
    names = ["instance", "week", "tow", "fix", "sats", "hacc", "vacc", "sacc", "pdop",
             "lon", "lat", "alt_cm", "vn", "ve", "vd", "course", "true_yaw",
             "year", "month", "day", "hour", "min", "sec"]
    return dict(zip(names, struct.unpack("<BHIBBHHHHiiiiiiHHHBBBBB", p)))


def test_msp_sensor_gps_fields():
    when = datetime(2026, 12, 6, 10, 20, 30, 450000, tzinfo=timezone.utc)
    d = _unpack_like_betaflight(build_msp_sensor_gps(50.4501, 30.5234, 212.34, 3.0, -4.0, True, 0.5, when))
    assert d["fix"] == 3 and d["sats"] == 12
    assert d["lat"] == 504501000 and d["lon"] == 305234000
    assert d["alt_cm"] == 21234
    assert (d["vn"], d["ve"], d["vd"]) == (300, -400, 0)
    assert d["course"] == pytest.approx(30687, abs=1)          # 306.87° — на північний захід
    assert d["true_yaw"] == 65535
    assert (d["year"], d["month"], d["day"], d["hour"], d["min"], d["sec"]) == (2026, 12, 6, 10, 20, 30)
    # 6.12.2026 — неділя, тож час тижня — 10:20:30.45 від початку тижня.
    assert d["tow"] == ((10 * 60 + 20) * 60 + 30) * 1000 + 450


def test_msp_sensor_gps_no_fix_and_tow_advances():
    t1 = datetime(2026, 12, 6, 10, 0, 0, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 12, 6, 10, 0, 0, 100000, tzinfo=timezone.utc)
    a = _unpack_like_betaflight(build_msp_sensor_gps(50, 30, 0, 0, 0, False, 0.0, t1))
    b = _unpack_like_betaflight(build_msp_sensor_gps(50, 30, 0, 0, 0, True, 0.5, t2))
    assert a["fix"] == 0 and a["sats"] == 0
    assert b["tow"] - a["tow"] == 100      # Betaflight рахує з цього інтервал навігації


def test_gps_output_routes_by_protocol():
    sent = []
    GpsOutput(sent.append, "msp", 50, 30, 100).send(10, 0, 5, 0, 0, True, 0.5)
    GpsOutput(sent.append, "nmea", 50, 30, 100).send(10, 0, 5, 0, 0, True, 0.5)
    assert len(sent[0]) == 52
    assert sent[1].startswith(b"$GPGGA")
