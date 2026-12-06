# Betafly — оптична стабілізація позиції

Утримання позиції дрона без GPS за оптичним потоком. Працює на Raspberry Pi Zero: датчик дивиться вниз, Pi рахує зміщення і або коригує нахил, або видає себе польотному контролеру за GPS-модуль.

> ⚠️ Експериментальна система. Тестуйте в безпечному місці, з ручним керуванням напоготові й низькими коефіцієнтами PID.

## Можливості

- датчики: PMW3901 (SPI), Caddx Infra 256 (I2C), аналогова Caddx Infra 256CA або USB/CSI-камера;
- режими: вимкнено, гасіння швидкості, утримання позиції;
- емуляція GPS (NMEA або MAVLink) — FC тримає позицію своїми GPS-режимами;
- висота з барометра FC (MAVLink), адаптація фільтрів і коефіцієнтів до висоти (30 м+);
- вебпанель на порту 8080: позиція, швидкість, вихід регулятора, редагування налаштувань;
- стіки з приймача (SBUS/PWM), журнал польоту в CSV.

## Обладнання

Raspberry Pi Zero W або Zero 2 W, один із датчиків, польотний контролер (Betaflight, iNav, ArduPilot), живлення 5 В від BEC.

| Датчик | Підключення до Pi |
|---|---|
| PMW3901 | SPI: 3.3V→1, GND→6, MOSI→19, MISO→21, SCLK→23, CS→24 |
| Caddx Infra 256 ⭐ | I2C: 3.3V→1, GND→6, SDA→3, SCL→5 |
| Caddx Infra 256CA | аналогове відео → USB-карта захоплення → Pi; у конфігу `"type": "analog_usb"` |

Повні схеми: [WIRING_GUIDE.md](WIRING_GUIDE.md).

## Встановлення

```bash
sudo raspi-config            # Interface Options → SPI / I2C → Enable
git clone https://github.com/T1m3rlan/OpticalFlow.git && cd OpticalFlow
pip3 install -r requirements.txt   # або ./setup.sh
python3 test_sensor.py
```

## Запуск

```bash
./betafly_stabilizer_advanced.py              # вебпанель: http://raspberrypi.local:8080
./betafly_stabilizer_advanced.py --mode position_hold --log
./betafly_stabilizer_advanced.py --config my_config.json --no-web
```

Опції: `-c` конфіг, `-m` режим (`off`, `velocity_damping`, `position_hold`), `-l` журнал CSV, `-v` докладний лог.

## Налаштування (`config.json`)

- `sensor.type`, `sensor.rotation` — датчик і як він встановлений;
- `tracker.initial_height` — висота польоту, м;
- `gps_emulation` — `enabled`, `protocol` (`nmea`/`mavlink`), `port`, `baudrate` (як у GPS-порту FC);
- `pid.position_x/y` — `kp`, `ki`, `kd`; `stabilizer.max_tilt_angle`, `velocity_damping`;
- `control.update_rate_hz` — 30–40 Гц для Pi Zero, до 100 Гц для Zero 2 W.

**Налаштування PID:** спершу перевірте якість поверхні (`squal` > 50), потім гасіння швидкості (0,1–0,5), далі підніміть Kp до утримання, Kd проти коливань, трохи Ki проти залишкової похибки.

## Зв'язок із FC

- **Емуляція GPS** — найпростіше: Pi на GPS-порт FC, див. [GPS_EMULATION_GUIDE.md](GPS_EMULATION_GUIDE.md).
- **MAVLink** (ArduPilot/PX4) — `SET_POSITION_TARGET_LOCAL_NED` через порт телеметрії.
- **MSP** (Betaflight/iNav) і **PWM** — заготовки, потребують доробки.

## Якщо щось не так

- датчик не знайдено — увімкнений SPI/I2C, перевірте проводку;
- погане відстеження — потрібне освітлення і текстура під дроном, чистий датчик, правильна висота;
- дрейф — перевірте `rotation`, вібрації, збільште гасіння швидкості;
- повільно — знизьте частоту, вимкніть журнал.

## Документація

[FEATURES.md](FEATURES.md) · [INSTALL.md](INSTALL.md) · [CADDX_INFRA256_GUIDE.md](CADDX_INFRA256_GUIDE.md) · [VISUAL_COORDINATES_GUIDE.md](VISUAL_COORDINATES_GUIDE.md) · [HIGH_ALTITUDE_GUIDE.md](HIGH_ALTITUDE_GUIDE.md)

Ліцензія MIT.
