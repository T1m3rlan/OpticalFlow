#!/usr/bin/env bash
# Встановлення на Raspberry Pi Zero 2 W (Raspberry Pi OS Bookworm або новіша).
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "Запустіть через sudo: sudo ./install.sh" >&2
  exit 1
fi

DIR="$(cd "$(dirname "$0")" && pwd)"
RUN_USER="${SUDO_USER:-pi}"
CONFIG_TXT=/boot/firmware/config.txt
[[ -f $CONFIG_TXT ]] || CONFIG_TXT=/boot/config.txt

echo "== Пакети"
apt-get update
apt-get install -y --no-install-recommends \
  python3-picamera2 python3-opencv python3-numpy python3-serial

echo "== UART на GPIO14/15 без консолі"
raspi-config nonint do_serial_cons 1
raspi-config nonint do_serial_hw 0
cp -n "$CONFIG_TXT" "$CONFIG_TXT.bak-opticalflow" || true
add_line() { grep -qxF "$1" "$CONFIG_TXT" || echo "$1" >> "$CONFIG_TXT"; }
add_line "enable_uart=1"
add_line "dtoverlay=disable-bt"

echo "== Камера"
echo "Оригінальні модулі Raspberry Pi визначаються автоматично."
echo "Для клонів потрібно вказати сенсор явно:"
echo "  1) автоматично (нічого не міняти)"
echo "  2) OV5647 (OV5647-72, OV5647-120…)"
echo "  3) IMX219 (IMX219-120…)"
read -r -p "Вибір [1]: " cam || cam=1
case "${cam:-1}" in
  2|3)
    sensor=$([[ $cam == 2 ]] && echo ov5647 || echo imx219)
    sed -i 's/^camera_auto_detect=1/camera_auto_detect=0/' "$CONFIG_TXT"
    add_line "camera_auto_detect=0"
    add_line "dtoverlay=$sensor"
    ;;
esac
usermod -aG video,dialout "$RUN_USER"

echo "== Служба opticalflow"
cat > /etc/systemd/system/opticalflow.service <<EOF
[Unit]
Description=Optical navigation (GPS emulation for Betaflight)
After=multi-user.target

[Service]
User=$RUN_USER
WorkingDirectory=$DIR
ExecStart=/usr/bin/python3 -m opticalflow -c $DIR/config.toml
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload

echo
echo "Готово. Перезавантажте Pi: sudo reboot"
echo "Після калібрування увімкніть автозапуск: sudo systemctl enable --now opticalflow"
