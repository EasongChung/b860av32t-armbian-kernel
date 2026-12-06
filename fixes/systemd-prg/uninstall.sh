#!/bin/bash
# Remove the userspace (systemd oneshot) fix.

set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "must run as root" >&2; exit 1; }

systemctl disable --now eth-rmii-fix.service 2>/dev/null || true
rm -f /etc/systemd/system/eth-rmii-fix.service
rm -f /usr/local/sbin/eth-rmii-fix.py
systemctl daemon-reload
systemctl reset-failed eth-rmii-fix.service 2>/dev/null || true

echo "removed. /boot/ethfix/board.dtb is left in place - delete it yourself if"
echo "you also want to stop overriding the DTB in boot.scr."
