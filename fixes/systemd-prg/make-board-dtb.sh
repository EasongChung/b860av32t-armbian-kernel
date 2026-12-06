#!/bin/bash
# Derive a patched board DTB for the B860AV3.2-T (Amlogic S905L3SB / GXLX3).
#
# The stock DTB makes the driver reset the MAC during probe (reset-names =
# "stmmaceth"), and that reset leaves the DMA soft-reset bit latched, so the
# on-board RMII PHY never moves a frame.  We work around it by:
#
#   reset-names = "none"        -> probe does not touch the reset line at all
#   drop phy-handle             -> phylink stops validating phy->supported
#   fixed-link {100, full}      -> MAC runs as 100M full duplex without a PHY
#   amlogic,rmii-mc-val=<v>     -> only used if the kernel carries the ethfix patch
#
# Usage: ./make-board-dtb.sh [stock.dtb] [output.dtb]

set -euo pipefail

SRC="${1:-/boot/dtb/amlogic/m302a-g12a.dtb}"
DST="${2:-/boot/ethfix/board.dtb}"
NODE="/soc/ethernet@c9410000"
MCVAL="0x4be04"

[ "$(id -u)" -eq 0 ] || { echo "must run as root" >&2; exit 1; }
for t in fdtget fdtput dtc; do
	command -v "$t" >/dev/null || { echo "missing tool: $t" >&2; exit 1; }
done
[ -f "$SRC" ] || { echo "stock DTB not found: $SRC" >&2; exit 1; }

install -d "$(dirname "$DST")"
cp -f "$SRC" "$DST"

fdtput -t s "$DST" "$NODE" reset-names none
if fdtget "$DST" "$NODE" phy-handle >/dev/null 2>&1; then
	fdtput -d "$DST" "$NODE" phy-handle
fi
fdtput -c "$DST" "$NODE/fixed-link"
fdtput -t i "$DST" "$NODE/fixed-link" speed 100
fdtput -t i "$DST" "$NODE/fixed-link" full-duplex 1
fdtput -t x "$DST" "$NODE" amlogic,rmii-mc-val "$MCVAL"

dtc -I dtb -O dts -o /dev/null "$DST" 2>&1 | grep -vi warning >&2 || true
sync

echo "wrote $DST"
echo -n "  reset-names      = "; fdtget "$DST" "$NODE" reset-names
echo -n "  fixed-link speed = "; fdtget "$DST" "$NODE/fixed-link" speed
echo -n "  rmii-mc-val      = "; fdtget -t x "$DST" "$NODE" amlogic,rmii-mc-val
echo
echo "Make sure your boot.scr points FDT at this file, e.g.:"
echo "  if test -e \${devtype} \${devnum} /ethfix/board.dtb; then setenv FDT /ethfix/board.dtb; fi"
