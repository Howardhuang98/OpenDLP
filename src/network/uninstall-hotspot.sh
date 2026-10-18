#!/bin/bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run with sudo bash uninstall-hotspot.sh'; exit 1; }
systemctl disable --now dlp-hotspot.service || true
nmcli connection delete dlp-concurrent-ap || true
/usr/sbin/iw dev ap0 del 2>/dev/null || true
rm -f /etc/systemd/system/dlp-hotspot.service /usr/local/lib/dlp-hotspot.py
systemctl daemon-reload
echo 'Hotspot removed. Existing wlan0 Wi-Fi profiles were preserved.'
