#!/bin/bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run with sudo bash install-hotspot.sh'; exit 1; }
cd -- "$(dirname -- "$0")"
for tool in /usr/sbin/iw /usr/sbin/dnsmasq /usr/bin/nmcli /usr/bin/python3; do
    [[ -x "$tool" ]] || { echo "Missing dependency: $tool"; exit 1; }
done
python3 - <<'PY'
import json, urllib.request
with urllib.request.urlopen('http://127.0.0.1:8080/api/status', timeout=3) as response:
    if json.load(response)['active']:
        raise SystemExit('Stop the exposure before changing network settings.')
PY
if nmcli -g connection.id connection show dlp-concurrent-ap >/dev/null 2>&1; then
    echo 'Profile already exists. Use uninstall-hotspot.sh before reinstalling.'
    exit 1
fi
rollback() {
    systemctl disable --now dlp-hotspot.service 2>/dev/null || true
    nmcli connection delete dlp-concurrent-ap >/dev/null 2>&1 || true
    /usr/sbin/iw dev ap0 del 2>/dev/null || true
}
trap rollback ERR
nmcli connection add type wifi ifname ap0 con-name dlp-concurrent-ap ssid DLP-Control \
    802-11-wireless.mode ap 802-11-wireless.band bg \
    802-11-wireless.cloned-mac-address random \
    ipv4.method shared ipv4.addresses 192.168.50.1/24 \
    ipv6.method disabled connection.autoconnect no
install -m 755 dlp-hotspot.py /usr/local/lib/dlp-hotspot.py
install -m 644 dlp-hotspot.service /etc/systemd/system/dlp-hotspot.service
systemctl daemon-reload
systemctl enable --now dlp-hotspot.service
trap - ERR
echo 'Installed. Wait about 20 seconds, then connect to DLP-Control (no password).'
echo 'Open http://192.168.50.1:8080/ and verify the console.'
echo 'Check: sudo journalctl -u dlp-hotspot -n 30 --no-pager'
