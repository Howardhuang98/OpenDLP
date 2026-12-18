#!/usr/bin/env python3
"""Apply saved network intent while idle; keep the AP on the station's channel."""
import json
import re
import signal
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path

PROFILE = 'dlp-concurrent-ap'
IW = '/usr/sbin/iw'
STATE_FILE = Path('/run/dlp-network-state.json')


def command(*args, check=True):
    return subprocess.run(args, check=check, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=25).stdout.strip()


def control_status():
    try:
        with urllib.request.urlopen('http://127.0.0.1/api/status', timeout=3) as response:
            return json.load(response)
    except Exception:
        return None  # Never change networking while task state is unknown.


def preference(state):
    p = state.get('network_preferences', dict(revision=0, hotspot_enabled=True, wifi_enabled=True, default_uuid=None))
    if not isinstance(p, dict) or p.get('error') or type(p.get('revision')) is not int or p['revision'] < 0:
        raise ValueError('网络配置不可用；保留现状')
    for key in ('hotspot_enabled', 'wifi_enabled'):
        if type(p.get(key)) is not bool:
            raise ValueError('网络开关配置无效')
    if p.get('default_uuid') is not None:
        if not isinstance(p['default_uuid'], str):
            raise ValueError('无效的默认网络标识')
        uuid.UUID(p['default_uuid'])
    return p


def active(interface):
    output = command('nmcli', '-g', 'GENERAL.STATE', 'device', 'show', interface, check=False)
    if not output:
        return None
    return output.startswith('100')


class NetworkController:
    def __init__(self):
        self.channel = None
        self.client_settings = None
        self.applied_revision = -1
        self.error = ''
        self.client_error = ''
        self.attempted_revision = None

    def step(self, state):
        if not isinstance(state, dict) or state.get('active') is not False or state.get('maintenance'):
            return
        p = preference(state)
        if self.attempted_revision != p['revision']:
            self.attempted_revision = p['revision']
            try:
                self.apply_client(p)
                self.client_error = ''
            except (subprocess.SubprocessError, OSError, ValueError):
                # One attempt per saved revision. Always reconcile the AP even
                # when the preferred Wi-Fi is unreachable; do not strand users.
                self.client_error = 'Wi-Fi 设置应用失败；请检查默认网络、密码或服务权限，修改设置或点击重试。'
        try:
            self.apply_hotspot(p)
        except (subprocess.SubprocessError, OSError, ValueError):
            self.error = '热点设置应用失败；请检查 ap0、热点配置和服务日志。'
            return
        self.error = self.client_error
        if not self.error:
            self.applied_revision = p['revision']

    def apply_client(self, p):
        client = (p['wifi_enabled'], p.get('default_uuid'))
        if client != self.client_settings:
            if not client[0]:
                # Do not use `nmcli radio wifi off`: that also kills ap0.
                command('nmcli', 'device', 'set', 'wlan0', 'autoconnect', 'no')
                if active('wlan0') is not False:
                    command('nmcli', 'device', 'disconnect', 'wlan0')
            elif p['revision'] > 0:
                identity = p.get('default_uuid')
                if identity:
                    # Revalidate at the privileged boundary; never activate an
                    # AP, other interface, or arbitrary user-supplied command.
                    details = command('nmcli', '-g', 'connection.type,802-11-wireless.mode,connection.interface-name',
                                      'connection', 'show', 'uuid', identity).splitlines()
                    details += [''] * (3 - len(details))
                    if len(details) != 3 or details[0] != '802-11-wireless' or details[1] not in ('', 'infrastructure') or details[2] not in ('', '--', 'wlan0'):
                        raise ValueError('默认 Wi-Fi 不再是有效的 wlan0 客户端配置')
                    command('nmcli', 'connection', 'modify', 'uuid', identity,
                            'connection.autoconnect', 'yes', 'connection.autoconnect-priority', '999')
                command('nmcli', 'device', 'set', 'wlan0', 'autoconnect', 'yes')
                if identity:
                    command('nmcli', '--wait', '20', 'connection', 'up', 'uuid', identity, 'ifname', 'wlan0')
            self.client_settings = client

    def apply_hotspot(self, p):
        if not p['hotspot_enabled']:
            if command(IW, 'dev', 'ap0', 'info', check=False):
                command('nmcli', 'device', 'set', 'ap0', 'autoconnect', 'no')
                if active('ap0') is not False:
                    command('nmcli', 'device', 'disconnect', 'ap0')
            self.channel = None
        else:
            info = command(IW, 'dev', 'wlan0', 'info')
            match = re.search(r'\bchannel (\d+) ', info)
            target = int(match.group(1)) if match else (self.channel or 6)
            if self.channel != target or not active('ap0'):
                if not command(IW, 'dev', 'ap0', 'info', check=False):
                    command(IW, 'dev', 'wlan0', 'interface', 'add', 'ap0', 'type', '__ap')
                command('nmcli', 'device', 'set', 'ap0', 'managed', 'yes')
                command('nmcli', 'connection', 'down', PROFILE, check=False)
                command('nmcli', 'connection', 'modify', PROFILE, '802-11-wireless.channel', str(target))
                command('nmcli', '--wait', '20', 'connection', 'up', PROFILE, 'ifname', 'ap0')
                self.channel = target

    def heartbeat(self):
        data = dict(version=2, updated_at=time.time(), applied_revision=self.applied_revision,
                    hotspot_active=active('ap0'), wifi_active=active('wlan0'), error=self.error)
        temporary = STATE_FILE.with_suffix('.tmp')
        temporary.write_text(json.dumps(data), encoding='utf-8')
        temporary.chmod(0o644)
        temporary.replace(STATE_FILE)


def stop(signum, frame):
    raise SystemExit(0)


def main():
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    controller = NetworkController()
    try:
        # Invalidate a previous process's applied revision before reconciling.
        # A restarted service must not advertise stale success during activation.
        try:
            controller.heartbeat()
        except (subprocess.SubprocessError, OSError):
            print('网络状态暂时无法写入', flush=True)
        while True:
            try:
                controller.step(control_status())
            except (subprocess.SubprocessError, OSError, ValueError, TypeError):
                controller.error = '网络设置应用失败；请检查默认 Wi-Fi、热点配置和服务日志，再刷新状态。'
                print(controller.error, flush=True)
            try:
                controller.heartbeat()
            except (subprocess.SubprocessError, OSError):
                print('网络状态暂时无法写入', flush=True)
            time.sleep(10)
    finally:
        command('nmcli', 'connection', 'down', PROFILE, check=False)
        command(IW, 'dev', 'ap0', 'del', check=False)


if __name__ == '__main__':
    main()
