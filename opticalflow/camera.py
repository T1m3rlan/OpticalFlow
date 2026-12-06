"""Джерела кадрів: CSI-камера через picamera2 або відеофайл (стенд)."""

from __future__ import annotations

import logging
import math

import numpy as np

from .config import CameraConfig

log = logging.getLogger(__name__)


def focal_from_hfov(width_px: int, hfov_deg: float) -> float:
    return width_px / (2.0 * math.tan(math.radians(hfov_deg) / 2.0))


def effective_hfov(sensor_hfov_deg: float, crop_frac: float) -> float:
    """Кут огляду, коли використовується лише crop_frac ширини сенсора."""
    return math.degrees(2.0 * math.atan(math.tan(math.radians(sensor_hfov_deg) / 2.0) * crop_frac))


def pick_sensor_mode(modes: list[dict], fps: float) -> dict | None:
    """Режим сенсора з найширшим полем зору, що тягне потрібну частоту;
    серед рівних — найменший (бінінг, швидше)."""
    if not modes:
        return None
    fast = [m for m in modes if m.get("fps", 0) >= fps] or modes
    widest = max(m["crop_limits"][2] for m in fast)
    full = [m for m in fast if m["crop_limits"][2] >= widest * 0.98]
    return min(full, key=lambda m: m["size"][0] * m["size"][1])


class PiCamera:
    """CSI-камера (OV5647, IMX219, IMX708…). Повертає яскравість (Y) і час кадру."""

    def __init__(self, cfg: CameraConfig):
        from picamera2 import Picamera2  # з apt: python3-picamera2

        self.cfg = cfg
        self.size = (cfg.width, cfg.height)
        self.cam = Picamera2()
        mode = pick_sensor_mode(self.cam.sensor_modes, cfg.fps)
        sensor = {}
        if mode:
            sensor = {"output_size": mode["size"], "bit_depth": mode["bit_depth"]}
            log.info("Режим сенсора: %s, до %.0f fps", mode["size"], mode["fps"])
        frame_us = int(1_000_000 / cfg.fps)
        controls = {"FrameDurationLimits": (frame_us, frame_us)}
        if cfg.exposure_us > 0:
            controls["ExposureTime"] = cfg.exposure_us
        if "AfMode" in self.cam.camera_controls:
            controls["AfMode"] = 0  # ручний фокус
            controls["LensPosition"] = cfg.lens_position
        config = self.cam.create_video_configuration(
            main={"size": (cfg.width, cfg.height), "format": "YUV420"},
            sensor=sensor, controls=controls, buffer_count=4)
        self.cam.configure(config)
        self.cam.start()
        self.focal_px = cfg.focal_px or self._focal_from_crop()

    def _focal_from_crop(self) -> float:
        md = self.cam.capture_metadata()
        full_w = self.cam.camera_properties["PixelArraySize"][0]
        crop_w = md.get("ScalerCrop", (0, 0, full_w, 0))[2]
        hfov = effective_hfov(self.cfg.sensor_hfov_deg, crop_w / full_w)
        log.info("Кроп %d/%d px → кут огляду %.1f°", crop_w, full_w, hfov)
        return focal_from_hfov(self.cfg.width, hfov)

    def read(self) -> tuple[np.ndarray, float]:
        req = self.cam.capture_request()
        try:
            yuv = req.make_array("main")
            t = req.get_metadata()["SensorTimestamp"] / 1e9
        finally:
            req.release()
        return yuv[: self.cfg.height, : self.cfg.width], t

    def close(self) -> None:
        self.cam.stop()
        self.cam.close()


class VideoFile:
    """Відео з диска замість камери (перевірка на стенді). Час — за номером кадру."""

    def __init__(self, path: str, cfg: CameraConfig):
        import cv2

        self._cv2 = cv2
        self.cap = cv2.VideoCapture(path)
        if not self.cap.isOpened():
            raise RuntimeError(f"Не вдалося відкрити {path}")
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or cfg.fps
        w = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.size = (w, int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        self.focal_px = cfg.focal_px * w / cfg.width if cfg.focal_px else focal_from_hfov(w, cfg.sensor_hfov_deg)
        self._n = 0

    def read(self) -> tuple[np.ndarray, float]:
        ok, frame = self.cap.read()
        if not ok:
            raise EOFError
        self._n += 1
        return self._cv2.cvtColor(frame, self._cv2.COLOR_BGR2GRAY), self._n / self.fps

    def close(self) -> None:
        self.cap.release()
