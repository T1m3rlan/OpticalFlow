"""Головний цикл: камера → опорний кадр → позиція → «GPS» для FC.

  python3 -m opticalflow                       # політ (config.toml поруч)
  python3 -m opticalflow --bench               # без FC: стала висота, без кутів
  python3 -m opticalflow --video test.mp4 --bench
"""

from __future__ import annotations

import argparse
import csv
import logging
import signal
import time

from .config import Config, load_config
from .navigator import Attitude, Navigator, NavState
from .tracker import KeyframeTracker, TrackResult

log = logging.getLogger("opticalflow")


class Pipeline:
    """Обробка одного кадру. Без заліза — зручно тестувати."""

    def __init__(self, cfg: Config, focal_px: float, input_size: tuple[int, int]):
        tc, nc = cfg.tracker, cfg.nav
        self.cfg = cfg
        self.tracker = KeyframeTracker(
            focal_px, input_size, tc.work_width, tc.work_height,
            cfg.camera.rotation, cfg.camera.flip, nc.attitude_sign_roll, nc.attitude_sign_pitch,
            tc.min_quality, tc.max_shift_frac, tc.max_yaw_deg)
        self.nav = Navigator(nc, tc.min_quality)

    def process(self, gray, t: float, att: Attitude | None,
                height_m: float | None) -> tuple[NavState, TrackResult | None]:
        if att is None:
            # Без кутів кадр не вирівняти: вимірів немає, а після повернення
            # телеметрії починаємо з нового опорного кадру.
            self.tracker.reset()
            return self.nav.update(t, 0.0, 0.0, 0.0, height_m, attitude_ok=False), None
        r = self.tracker.update(gray, att)
        if r.keyframe:
            self.nav.on_keyframe(self.tracker.keyframe_yaw)
        state = self.nav.update(t, r.ux, r.uy, r.quality, height_m)
        if not state.measured or self.tracker.needs_new_keyframe(r):
            # Позиція збережена за останнім вдалим виміром — переходимо на новий опорний.
            self.tracker.set_keyframe(gray, att)
            self.nav.on_keyframe(self.tracker.keyframe_yaw)
        return state, r


def run(cfg: Config, bench: bool, video: str | None) -> None:
    from .camera import PiCamera, VideoFile

    cam = VideoFile(video, cfg.camera) if video else PiCamera(cfg.camera)
    log.info("Фокусна відстань: %.1f px", cam.focal_px)
    pipe = Pipeline(cfg, cam.focal_px, cam.size)

    link = gps = None
    if not bench and cfg.msp.enabled:
        from .msp import MspLink

        link = MspLink(cfg.msp.port, cfg.msp.baudrate, cfg.msp.slow_poll_every)
        link.start()
    gps_serial = None
    if not bench and cfg.gps.enabled:
        from .gps_out import GpsOutput

        g = cfg.gps
        if g.protocol == "msp":
            write = link.send_gps
        else:
            import serial

            gps_serial = serial.Serial(g.port, g.baudrate, timeout=0, write_timeout=0)
            write = gps_serial.write
        gps = GpsOutput(write, g.protocol, g.home_lat, g.home_lon, g.home_alt_m)

    log_file = writer = None
    if cfg.log.csv_path:
        log_file = open(cfg.log.csv_path, "a", newline="")
        writer = csv.writer(log_file)
        writer.writerow(["t", "ux", "uy", "quality", "roll", "pitch", "yaw", "height",
                         "north", "east", "v_north", "v_east", "valid", "keyframes"])

    stop = False

    def _stop(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    next_gps = next_status = 0.0
    frames, t_fps = 0, time.monotonic()
    try:
        while not stop:
            try:
                gray, t = cam.read()
            except EOFError:
                break
            if link:
                att = link.attitude_at(t + cfg.nav.attitude_offset_s, cfg.msp.max_age_s)
                height = (link.altitude(t, cfg.msp.max_age_s) if cfg.nav.height_source == "fc"
                          else cfg.nav.fixed_height_m)
            else:
                att, height = Attitude(0.0, 0.0, 0.0), cfg.nav.fixed_height_m

            s, r = pipe.process(gray, t, att, height)
            frames += 1

            if gps and t >= next_gps:
                gps.send(s.north, s.east, s.height_m, s.v_north, s.v_east, s.valid, s.quality)
                next_gps = t + 1.0 / cfg.gps.rate_hz
            if writer:
                ux, uy = (r.ux, r.uy) if r else (0.0, 0.0)
                writer.writerow([f"{t:.4f}", f"{ux:.5f}", f"{uy:.5f}", f"{s.quality:.3f}",
                                 *(f"{v:.2f}" for v in ((att.roll_deg, att.pitch_deg, att.yaw_deg) if att else (0, 0, 0))),
                                 f"{s.height_m:.2f}", f"{s.north:.3f}", f"{s.east:.3f}",
                                 f"{s.v_north:.3f}", f"{s.v_east:.3f}", int(s.valid), s.keyframes])
            now_m = time.monotonic()
            if now_m >= next_status:
                fps = frames / max(1e-3, now_m - t_fps)
                frames, t_fps = 0, now_m
                log.info("%4.1f fps | Q %.2f | h %5.1f м | N %7.2f E %7.2f м | v %4.1f м/с | %s | опорних %d",
                         fps, s.quality, s.height_m, s.north, s.east,
                         (s.v_north ** 2 + s.v_east ** 2) ** 0.5,
                         "OK" if s.valid else "НЕМАЄ ФІКСУ", s.keyframes)
                next_status = now_m + 1.0 / cfg.log.status_hz
    finally:
        cam.close()
        if link:
            link.stop()
        if gps_serial:
            gps_serial.close()
        if log_file:
            log_file.close()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="opticalflow", description="Оптична навігація для Betaflight")
    ap.add_argument("-c", "--config", default="config.toml", help="файл налаштувань (TOML)")
    ap.add_argument("--bench", action="store_true", help="без польотного контролера")
    ap.add_argument("--video", help="відеофайл замість камери")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    import os

    cfg = load_config(args.config if os.path.exists(args.config) else None)
    run(cfg, args.bench, args.video)


if __name__ == "__main__":
    main()
