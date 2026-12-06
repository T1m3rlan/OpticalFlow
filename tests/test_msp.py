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


from opticalflow.msp import MSP2_SENSOR_GPS, crc8_dvb_s2, encode_v2


def test_crc8_dvb_s2_check_value():
    assert crc8_dvb_s2(b"123456789") == 0xBC   # стандартний контрольний вектор CRC-8/DVB-S2


def test_encode_v2_layout():
    f = encode_v2(MSP2_SENSOR_GPS, b"\x01\x02")
    assert f[:3] == b"$X<"
    flag, cmd, size = struct.unpack_from("<BHH", f, 3)
    assert (flag, cmd, size) == (0, 0x1F03, 2)
    assert f[8:10] == b"\x01\x02"
    assert f[10] == crc8_dvb_s2(f[3:10])


def test_parser_skips_v2_acks():
    p = MspParser()
    ack = b"$X>" + struct.pack("<BHH", 0, MSP2_SENSOR_GPS, 0)
    ack += bytes([crc8_dvb_s2(ack[3:])])
    out = p.feed(ack + response(MSP_ATTITUDE, struct.pack("<3h", 1, 2, 3)) + ack)
    assert [o[0] for o in out] == [MSP_ATTITUDE]


class FakeFC:
    """Польотний контролер на тому боці UART: відповідає на MSP v1, збирає кадри v2."""

    def __init__(self, *args, **kwargs):
        self.rx = bytearray()
        self.tx = bytearray()
        self.gps_frames = []
        self.t0 = __import__("time").monotonic()

    @property
    def in_waiting(self):
        return len(self.tx)

    def write(self, data):
        self.rx += data
        while True:
            if self.rx[:3] == b"$M<" and len(self.rx) >= 6:
                size, cmd = self.rx[3], self.rx[4]
                del self.rx[: 6 + size]
                if cmd == MSP_ATTITUDE:
                    self.tx += response(cmd, struct.pack("<3h", 52, -31, 271))
                elif cmd == MSP_ALTITUDE:
                    self.tx += response(cmd, struct.pack("<ih", 4321, 0))
                elif cmd == 2:   # MSP_FC_VARIANT
                    self.tx += response(cmd, b"BTFL")
                elif cmd == 3:   # MSP_FC_VERSION
                    self.tx += response(cmd, bytes([2025, 12, 0][i] % 256 for i in range(3)))
            elif self.rx[:3] == b"$X<" and len(self.rx) >= 9:
                flag, cmd, size = struct.unpack_from("<BHH", self.rx, 3)
                if len(self.rx) < 9 + size:
                    return
                payload, crc = bytes(self.rx[8 : 8 + size]), self.rx[8 + size]
                assert crc == crc8_dvb_s2(bytes(self.rx[3 : 8 + size]))
                self.gps_frames.append((cmd, payload))
                del self.rx[: 9 + size]
                ack = b"$X>" + struct.pack("<BHH", 0, cmd, 0)
                self.tx += ack + bytes([crc8_dvb_s2(ack[3:])])
            else:
                return

    def read(self, n):
        out = bytes(self.tx[:n])
        del self.tx[:n]
        return out

    def close(self):
        pass


def test_msp_link_polls_and_sends_gps(monkeypatch):
    import time

    import serial

    from opticalflow.msp import MspLink
    from opticalflow.timebase import now

    fc = FakeFC()
    monkeypatch.setattr(serial, "Serial", lambda *a, **k: fc)
    link = MspLink("/dev/null")
    link.start()
    try:
        link.send_gps(b"\xAA" * 52)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and not (fc.gps_frames and link.altitude(now(), 1.0)):
            time.sleep(0.01)
        att = link.attitude_at(now(), 1.0)
        assert (att.roll_deg, att.pitch_deg, att.yaw_deg) == (5.2, -3.1, 271.0)
        assert link.altitude(now(), 1.0) == pytest.approx(43.21)
        assert fc.gps_frames == [(MSP2_SENSOR_GPS, b"\xAA" * 52)]
    finally:
        link.stop()


def test_check_fc_reports_ok(monkeypatch, capsys):
    import serial

    from opticalflow.check import check_fc
    from opticalflow.config import Config

    monkeypatch.setattr(serial, "Serial", lambda *a, **k: FakeFC())
    assert check_fc(Config())
    out = capsys.readouterr().out
    assert "BTFL" in out and "43.21 м" in out and "крен 5.2°" in out


def test_check_fc_reports_silent_fc(monkeypatch, capsys):
    import serial

    from opticalflow.check import check_fc
    from opticalflow.config import Config

    class Silent(FakeFC):
        def write(self, data):
            pass

    monkeypatch.setattr(serial, "Serial", lambda *a, **k: Silent())
    assert not check_fc(Config())
    assert "не відповідає" in capsys.readouterr().out
