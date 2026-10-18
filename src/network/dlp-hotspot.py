#!/usr/bin/env python3
"""Keep a virtual AP on the station's channel; never change wlan0's profile."""
import json
import re
import signal
import subprocess
import time
import urllib.request

PROFILE = 'dlp-concurrent-ap'
IW = '/usr/sbin/iw'


def command(*args, check=True):
    return subprocess.run(args, check=check, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=25).stdout.strip()


def idle():
    try:
        with urllib.request.urlopen('http://127.0.0.1:8080/api/status', timeout=3) as response:
            return not json.load(response)['active']
    except Exception:
        return False  # Do not change networking when exposure state is unknown.


def stop(signum, frame):
    raise SystemExit(0)


def main():
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    channel = None
    try:
        while True:
            try:
                info = command(IW, 'dev', 'wlan0', 'info')
                match = re.search(r'\bchannel (\d+) ', info)
                target = int(match.group(1)) if match else (channel or 6)
                state = command('nmcli', '-g', 'GENERAL.STATE', 'device', 'show', 'ap0', check=False)
                if (channel != target or not state.startswith('100')) and idle():
                    if not command(IW, 'dev', 'ap0', 'info', check=False):
                        command(IW, 'dev', 'wlan0', 'interface', 'add', 'ap0', 'type', '__ap')
                    command('nmcli', 'device', 'set', 'ap0', 'managed', 'yes')
                    command('nmcli', 'connection', 'down', PROFILE, check=False)
                    command('nmcli', 'connection', 'modify', PROFILE, '802-11-wireless.channel', str(target))
                    command('nmcli', '--wait', '20', 'connection', 'up', PROFILE, 'ifname', 'ap0')
                    channel = target
                    print(f'DLP-Control active on channel {channel}', flush=True)
            except (subprocess.SubprocessError, OSError) as error:
                print(f'Hotspot retry: {error}', flush=True)
            time.sleep(10)
    finally:
        command('nmcli', 'connection', 'down', PROFILE, check=False)
        command(IW, 'dev', 'ap0', 'del', check=False)


if __name__ == '__main__':
    main()
