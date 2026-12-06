#!/bin/bash
# Install the userspace (systemd oneshot) fix for the B860AV3.2-T on-board
# RMII ethernet.  Use this when you want to keep the stock Armbian kernel
# instead of flashing a kernel built with the ethfix patch.
#
# What it does:
#   /usr/local/sbin/eth-rmii-fix.py      writes PRG_ETH0 = 0x4BE04 via /dev/mem
#   eth-rmii-fix.service                 oneshot, runs before NetworkManager
#
# Prerequisite: /boot/ethfix/board.dtb must exist and boot.scr must point FDT
# at it.  Run ./make-board-dtb.sh first if you have not.

set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
NODE="/soc/ethernet@c9410000"

[ "$(id -u)" -eq 0 ] || { echo "must run as root" >&2; exit 1; }
[ -r /dev/mem ] || { echo "/dev/mem not readable" >&2; exit 1; }

if [ ! -f /boot/ethfix/board.dtb ]; then
	echo "warning: /boot/ethfix/board.dtb is missing." >&2
	echo "         run ./make-board-dtb.sh and make sure boot.scr sets FDT to it," >&2
	echo "         otherwise the driver will still latch the DMA reset bit." >&2
else
	echo -n "board.dtb reset-names = "
	fdtget /boot/ethfix/board.dtb "$NODE" reset-names || true
fi

install -m 755 "$HERE/eth-rmii-fix.py" /usr/local/sbin/eth-rmii-fix.py
install -m 644 "$HERE/eth-rmii-fix.service" /etc/systemd/system/eth-rmii-fix.service

systemctl daemon-reload
systemctl enable --now eth-rmii-fix.service

echo
echo "installed."
echo "  verify : systemctl status eth-rmii-fix.service --no-pager"
echo "  journal: journalctl -u eth-rmii-fix.service -b --no-pager"
echo "  expect : PRG_ETH0 0x00000000 -> 0x0004be04"
echo
echo "  runtime readback after the link is up is normally 0x4ba04:"
echo "  the clk framework clears bit 10, which is harmless."
