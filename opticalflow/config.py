"""Налаштування: значення за замовчуванням + файл TOML."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any


@dataclass
class CameraConfig:
    width: int = 640
    height: int = 480
    fps: int = 30
    # Горизонтальний кут огляду на повному кадрі сенсора, градуси (приблизно —
    # точне значення дає calibrate через focal_px).
    # OV5647-72 ≈ 60 (72° — це діагональ), IMX219-120 ≈ 100.
    sensor_hfov_deg: float = 60.0
    # Фокусна відстань у пікселях кадру width×height. 0 = рахувати з sensor_hfov_deg.
    focal_px: float = 0.0
    # Як камера встановлена: поворот кадру 0/90/180/270 і дзеркалення.
    # Правильно: верх кадру — ніс дрона, праворуч у кадрі — праве крило.
    rotation: int = 0
    flip: bool = False
    # Фіксована витримка, мкс (0 = автоматична). Коротка — менше змазу від вібрацій.
    exposure_us: int = 3000
    # Фокус для камер з автофокусом (діоптрії, 0 = нескінченність). Інші ігнорують.
    lens_position: float = 0.0


@dataclass
class TrackerConfig:
    # Розмір, до якого зменшується кадр перед кореляцією.
    work_width: int = 320
    work_height: int = 240
    # Нижче цього відгуку кореляції вимір недостовірний.
    min_quality: float = 0.08
    # Новий опорний кадр, коли зсув перевищив цю частку ширини кадру.
    max_shift_frac: float = 0.2
    # …або курс змінився більше ніж на стільки градусів.
    max_yaw_deg: float = 60.0


@dataclass
class NavConfig:
    # Знаки компенсації нахилу (див. calibrate): +1 або −1.
    # Крен Betaflight «праве крило вниз» > 0 → камера дивиться ліворуч → −1.
    attitude_sign_roll: float = -1.0
    attitude_sign_pitch: float = 1.0
    # Кути беруться на момент «мітка кадру + offset», с (дає calibrate).
    # Додатне: кадр відображає момент після мітки, а кути з FC приходять із запізненням.
    attitude_offset_s: float = 0.01
    # Діапазон висот, у якому оцінці можна вірити, м.
    min_height_m: float = 1.0
    max_height_m: float = 600.0
    # "fc" — висота з польотного контролера (барометр), "fixed" — стала (стенд).
    height_source: str = "fc"
    fixed_height_m: float = 2.0
    # Скільки секунд без достовірних вимірів до втрати «GPS-фіксу».
    lost_timeout_s: float = 0.5
    # Скільки секунд після втрати трекінгу в польоті продовжувати позицію за останньою
    # швидкістю (проліт над водою, однорідним полем). Фіксу в цей час немає. 0 = вимкнено.
    coast_max_s: float = 5.0
    # Стала часу фільтра швидкості, с.
    velocity_tau_s: float = 0.2


@dataclass
class GpsConfig:
    enabled: bool = True
    # "msp" — тим самим UART, що й телеметрія (Betaflight: gps_provider = MSP);
    # "nmea" — окремий порт з функцією GPS (тоді port/baudrate нижче).
    protocol: str = "msp"
    port: str = "/dev/ttyUSB0"
    baudrate: int = 115200
    rate_hz: float = 10.0
    # Точка відліку: «координати» місця, де увімкнули систему.
    home_lat: float = 50.0
    home_lon: float = 30.0
    home_alt_m: float = 150.0


@dataclass
class MspConfig:
    enabled: bool = True
    # UART Pi (GPIO14/15) → UART польотного контролера з увімкненим MSP.
    port: str = "/dev/serial0"
    baudrate: int = 115200
    # Висота опитується кожне N-те опитування, кути — щоразу.
    slow_poll_every: int = 3
    # Якщо телеметрія старша за це, виміри не приймаються, с.
    max_age_s: float = 0.3


@dataclass
class LogConfig:
    csv_path: str = ""   # порожньо = без журналу
    status_hz: float = 1.0


@dataclass
class Config:
    camera: CameraConfig = field(default_factory=CameraConfig)
    tracker: TrackerConfig = field(default_factory=TrackerConfig)
    nav: NavConfig = field(default_factory=NavConfig)
    gps: GpsConfig = field(default_factory=GpsConfig)
    msp: MspConfig = field(default_factory=MspConfig)
    log: LogConfig = field(default_factory=LogConfig)


def _apply(obj: Any, data: dict, path: str = "") -> None:
    known = {f.name for f in fields(obj)}
    for key, value in data.items():
        if key not in known:
            raise ValueError(f"Невідомий параметр: {path}{key}")
        current = getattr(obj, key)
        if is_dataclass(current):
            if not isinstance(value, dict):
                raise ValueError(f"{path}{key} має бути розділом")
            _apply(current, value, f"{path}{key}.")
            continue
        if isinstance(current, float) and isinstance(value, int) and not isinstance(value, bool):
            value = float(value)
        if type(value) is not type(current):
            raise ValueError(
                f"{path}{key}: очікується {type(current).__name__}, отримано {type(value).__name__}"
            )
        setattr(obj, key, value)


def load_config(path: str | Path | None = None) -> Config:
    cfg = Config()
    if path:
        with open(path, "rb") as f:
            _apply(cfg, tomllib.load(f))
    if cfg.camera.rotation not in (0, 90, 180, 270):
        raise ValueError("camera.rotation має бути 0, 90, 180 або 270")
    if cfg.gps.protocol not in ("msp", "nmea"):
        raise ValueError('gps.protocol має бути "msp" або "nmea"')
    if cfg.gps.enabled and cfg.gps.protocol == "msp" and not cfg.msp.enabled:
        raise ValueError('gps.protocol = "msp" потребує msp.enabled = true')
    if cfg.nav.height_source not in ("fc", "fixed"):
        raise ValueError('nav.height_source має бути "fc" або "fixed"')
    return cfg
