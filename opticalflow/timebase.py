"""Єдиний годинник для кадрів камери і телеметрії.

libcamera ставить SensorTimestamp за CLOCK_BOOTTIME, тому й телеметрію
позначаємо тим самим годинником, щоб зіставляти гіроскоп із кадрами.
"""

import time

_CLOCK = getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC)


def now() -> float:
    return time.clock_gettime(_CLOCK)
