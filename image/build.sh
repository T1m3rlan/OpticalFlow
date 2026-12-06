#!/usr/bin/env bash
# Готовий образ microSD для Pi Zero 2 W: Raspberry Pi OS Lite (64-bit) + opticalflow.
#
#   sudo CAMERA=ov5647 ./image/build.sh        # результат: opticalflow-ov5647.img.xz
#
# Потрібно: Linux x86_64 або arm64, root, curl, xz-utils, parted, e2fsprogs, rsync,
# а на x86_64 ще qemu-user-static + binfmt-support (запуск arm64-програм у chroot).
# Так само збирає GitHub Actions (.github/workflows/image.yml).
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "Потрібен root: sudo $0" >&2; exit 1; }

REPO="$(cd "$(dirname "$0")/.." && pwd)"
CAMERA="${CAMERA:-ov5647}"
BASE_URL="${BASE_URL:-https://downloads.raspberrypi.com/raspios_lite_arm64_latest}"
WORK="${WORK:-$REPO/image/work}"
OUT="${OUT:-$REPO/image/opticalflow-$CAMERA.img}"
EXTRA_MB="${EXTRA_MB:-1024}"   # місце під пакети

mkdir -p "$WORK"
ROOT="$WORK/root"
LOOP=""

cleanup() {
  set +e
  for m in boot/firmware dev/pts dev proc sys run; do
    mountpoint -q "$ROOT/$m" && umount -l "$ROOT/$m"
  done
  mountpoint -q "$ROOT" && umount -l "$ROOT"
  [[ -n $LOOP ]] && losetup -d "$LOOP"
}
trap cleanup EXIT

echo "== Базовий образ"
BASE="$WORK/base.img.xz"
[[ -f $BASE ]] || curl -fL --retry 3 -o "$BASE" "$BASE_URL"
xz -dc "$BASE" > "$OUT"

echo "== Збільшення кореневого розділу на $EXTRA_MB МБ"
truncate -s "+${EXTRA_MB}M" "$OUT"
parted -s "$OUT" resizepart 2 100%
LOOP="$(losetup -fP --show "$OUT")"
e2fsck -fy "${LOOP}p2" || true
resize2fs "${LOOP}p2"

echo "== Монтування"
mkdir -p "$ROOT"
mount "${LOOP}p2" "$ROOT"
mount "${LOOP}p1" "$ROOT/boot/firmware"
for m in dev dev/pts proc sys run; do mount --bind "/$m" "$ROOT/$m"; done
# У chroot служби не запускаються.
printf '#!/bin/sh\nexit 101\n' > "$ROOT/usr/sbin/policy-rc.d"
chmod +x "$ROOT/usr/sbin/policy-rc.d"
[[ -f $ROOT/etc/ld.so.preload ]] && mv "$ROOT/etc/ld.so.preload" "$ROOT/etc/ld.so.preload.off"

echo "== Копіювання програми в /opt/opticalflow"
rsync -a --delete \
  --exclude .git --exclude image --exclude tests --exclude __pycache__ \
  --exclude .pytest_cache --exclude '*.csv' --exclude '*.mp4' --exclude '*.h264' \
  "$REPO/" "$ROOT/opt/opticalflow/"

echo "== Встановлення (камера: $CAMERA)"
chroot "$ROOT" /usr/bin/env CAMERA="$CAMERA" RUN_USER=opticalflow DEBIAN_FRONTEND=noninteractive \
  bash /opt/opticalflow/install.sh
chroot "$ROOT" apt-get clean
rm -rf "$ROOT/var/lib/apt/lists/"*

rm -f "$ROOT/usr/sbin/policy-rc.d"
[[ -f $ROOT/etc/ld.so.preload.off ]] && mv "$ROOT/etc/ld.so.preload.off" "$ROOT/etc/ld.so.preload"
# Порожнє місце нулями — образ краще стискається.
dd if=/dev/zero of="$ROOT/zero.fill" bs=4M status=none 2>/dev/null || true
rm -f "$ROOT/zero.fill"

cleanup
LOOP=""
trap - EXIT

echo "== Стиснення"
xz -T0 -6 -f "$OUT"
sha256sum "$OUT.xz" > "$OUT.xz.sha256"
echo "Готово: $OUT.xz"
