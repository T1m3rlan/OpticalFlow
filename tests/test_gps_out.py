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
