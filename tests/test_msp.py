import struct

import pytest

from opticalflow.msp import (MSP_ALTITUDE, MSP_ATTITUDE, AttitudeHistory, MspParser,
                             decode_altitude, decode_attitude, encode_request)
from opticalflow.navigator import Attitude


def response(cmd, payload, direction=b">"):
    c = len(payload) ^ cmd
    for b in payload:
        c ^= b
    return b"$M" + direction + bytes([len(payload), cmd]) + payload + bytes([c])


def test_encode_request():
    assert encode_request(MSP_ATTITUDE) == b"$M<\x00\x6c\x6c"


def test_parser_handles_junk_and_split():
    p = MspParser()
    att = struct.pack("<3h", -15, 32, 270)
    data = b"\x00junk$" + response(MSP_ATTITUDE, att) + response(MSP_ALTITUDE, struct.pack("<ih", 12345, 7))
    out = []
    for i in range(0, len(data), 3):
        out += p.feed(data[i : i + 3])
    assert [o[0] for o in out] == [MSP_ATTITUDE, MSP_ALTITUDE]
    a = decode_attitude(out[0][1])
    assert (a.roll_deg, a.pitch_deg, a.yaw_deg) == (-1.5, 3.2, 270.0)
    assert decode_altitude(out[1][1]) == pytest.approx(123.45)


def test_parser_rejects_bad_checksum_and_reports_error():
    p = MspParser()
    bad = bytearray(response(MSP_ATTITUDE, b"\x01\x02\x03\x04\x05\x06"))
    bad[-1] ^= 0xFF
    assert p.feed(bytes(bad)) == []
    assert p.feed(response(MSP_ALTITUDE, b"", b"!")) == [(MSP_ALTITUDE, b"", True)]


def test_attitude_history_interpolates_with_yaw_wrap():
    h = AttitudeHistory()
    h.add(1.0, Attitude(0.0, 10.0, 350.0))
    h.add(2.0, Attitude(4.0, 20.0, 10.0))
    a = h.at(1.5)
    assert a.roll_deg == pytest.approx(2.0)
    assert a.pitch_deg == pytest.approx(15.0)
    assert a.yaw_deg == pytest.approx(0.0, abs=1e-9) or a.yaw_deg == pytest.approx(360.0)
    assert h.at(5.0).roll_deg == 4.0
