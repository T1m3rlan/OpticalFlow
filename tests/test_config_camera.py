import pytest

from opticalflow.camera import effective_hfov, focal_from_hfov, pick_sensor_mode
from opticalflow.config import load_config


def test_defaults_without_file():
    cfg = load_config(None)
    assert cfg.camera.width == 640


def test_load_and_validate(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('[camera]\nfocal_px = 512\nrotation = 90\n[nav]\nheight_source = "fixed"\n')
    cfg = load_config(p)
    assert cfg.camera.focal_px == 512.0 and cfg.camera.rotation == 90
    p.write_text("[camera]\nwidht = 1\n")
    with pytest.raises(ValueError, match="widht"):
        load_config(p)
    p.write_text("[camera]\nrotation = 45\n")
    with pytest.raises(ValueError):
        load_config(p)


def test_project_config_is_valid():
    from pathlib import Path

    load_config(Path(__file__).resolve().parents[1] / "config.toml")


def test_focal_and_crop():
    assert focal_from_hfov(640, 90.0) == pytest.approx(320.0)
    assert effective_hfov(90.0, 1.0) == pytest.approx(90.0)
    assert effective_hfov(90.0, 0.5) == pytest.approx(53.13, abs=0.01)


def test_pick_sensor_mode_prefers_full_fov():
    modes = [  # як у IMX219
        {"size": (640, 480), "fps": 103, "crop_limits": (1000, 752, 1280, 960), "bit_depth": 10},
        {"size": (1640, 1232), "fps": 41, "crop_limits": (0, 0, 3280, 2464), "bit_depth": 10},
        {"size": (3280, 2464), "fps": 21, "crop_limits": (0, 0, 3280, 2464), "bit_depth": 10},
    ]
    assert pick_sensor_mode(modes, 30)["size"] == (1640, 1232)
    assert pick_sensor_mode(modes, 60)["size"] == (640, 480)


def test_gps_protocol_validation(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('[gps]\nprotocol = "ubx"\n')
    with pytest.raises(ValueError):
        load_config(p)
    p.write_text('[gps]\nprotocol = "msp"\n[msp]\nenabled = false\n')
    with pytest.raises(ValueError):
        load_config(p)
    p.write_text('[gps]\nprotocol = "nmea"\n[msp]\nenabled = false\n')
    assert load_config(p).gps.protocol == "nmea"
