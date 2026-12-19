"""Opt-in activation and onboarding of infrastructure Wi-Fi on wlan0 only.

Credentials go through D-Bus, never subprocess arguments. Switch intent is
applied by the separately installed, fixed-interface hotspot service.
"""
import ipaddress
import os
import re
import subprocess
import time
import uuid
from wifi_provision import add_wifi
from network_preferences import NetworkPreferences, controller_state


def fields(line):
    parts, current, escape = [], '', False
    for char in line:
        if escape:
            current += char
            escape = False
        elif char == '\\':
            escape = True
        elif char == ':':
            parts.append(current)
            current = ''
        else:
            current += char
    parts.append(current)
    return parts


class SavedWifi:
    def __init__(self, enabled=False, runner=subprocess.run, provisioner=add_wifi, preferences=None, observer=controller_state):
        self.enabled = enabled
        self.runner = runner
        self.provisioner = provisioner
        self.preferences = preferences if preferences is not None else NetworkPreferences()
        self.observer = observer

    def configuration_pending(self):
        revision = self.preferences.data['revision']
        observed = self.observer()
        return revision > 0 and (not observed['available'] or observed['applied_revision'] != revision)

    def configure(self, payload):
        if not self.enabled:
            raise PermissionError('请先启用 DLP_ALLOW_WIFI_SWITCH=1')
        if not self.observer()['available']:
            raise ValueError('请先更新并启动网络开关服务，再使用开关或修改默认 Wi-Fi')
        if not isinstance(payload, dict):
            raise ValueError('请求必须为 JSON 对象')
        if payload.get('kind') == 'default':
            if payload.get('uuid') not in {p['uuid'] for p in self.profiles()}:
                raise ValueError('只能选择已保存的 wlan0 客户端 Wi-Fi')
        self.preferences.update(payload)
        return self.status()

    def scan(self, payload):
        if not self.enabled:
            raise PermissionError('请先启用 DLP_ALLOW_WIFI_SWITCH=1')
        if not isinstance(payload, dict) or payload:
            raise ValueError('搜索请求不接受额外参数')
        if not self.preferences.data['wifi_enabled']:
            raise ValueError('请先打开“连接 Wi-Fi”开关')
        if self.configuration_pending():
            raise RuntimeError('网络设置正在应用，请稍后刷新再搜索')
        output = self.command('-t', '-f', 'SSID,SIGNAL,SECURITY', 'device', 'wifi', 'list',
                              'ifname', 'wlan0', '--rescan', 'yes', deadline=time.monotonic()+18)
        networks = {}
        for line in output.splitlines()[:300]:
            row = fields(line)
            if len(row) != 3 or not row[0].strip() or any(ord(c) < 32 for c in row[0]):
                continue
            ssid, signal, security = row
            if len(ssid.encode('utf-8')) > 32:
                continue
            try:
                signal = max(0, min(100, int(signal)))
            except ValueError:
                continue
            supported = not any(s in security.upper() for s in ('802.1X', 'EAP', 'WEP'))
            mode = 'open' if security in ('', '--') else 'wpa-psk' if 'WPA2' in security else 'sae' if 'WPA3' in security else None
            key = (ssid, security)
            if key not in networks or signal > networks[key]['signal']:
                networks[key] = dict(ssid=ssid, signal=signal, security=security or '开放',
                                     mode=mode, supported=supported and mode is not None)
        return dict(simulation=False, networks=sorted(networks.values(), key=lambda n: -n['signal'])[:40],
                    message='搜索完成；隐藏网络可手动输入名称。')

    def command(self, *args, deadline=None):
        timeout = 20 if deadline is None else min(20, deadline - time.monotonic())
        if timeout <= 0:
            raise ValueError('网络查询时间已用尽；状态未知，请稍后手动刷新。')
        try:
            result = self.runner(['nmcli', '--colors', 'no', '--wait', '15', *args],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, encoding='utf-8', timeout=timeout, check=True,
                                 env={**os.environ, 'LC_ALL': 'C.UTF-8'})
            return result.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            raise ValueError('NetworkManager 操作失败或超时：请通过 SSH 检查 nmcli、权限与已保存的凭据；网络状态未知，不会自动重试。') from None

    def profiles(self, deadline=None):
        deadline = deadline if deadline is not None else time.monotonic() + 8
        output = self.command('-t', '-f', 'UUID,TYPE,NAME', 'connection', 'show', deadline=deadline)
        profiles = []
        inspected = 0
        for line in output.splitlines():
            row = fields(line)
            if len(row) != 3 or row[1] != '802-11-wireless':
                continue
            try:
                identity = str(uuid.UUID(row[0]))
            except ValueError:
                continue
            if row[2] == 'dlp-concurrent-ap':
                continue
            if inspected >= 20:
                break
            inspected += 1
            detail = self.command('-g', '802-11-wireless.mode,connection.interface-name',
                                  'connection', 'show', 'uuid', identity, deadline=deadline).splitlines()
            if not detail or detail[0] not in ('infrastructure', ''):
                continue
            if len(detail) > 1 and detail[1] not in ('', '--', 'wlan0'):
                continue
            profiles.append(dict(uuid=identity, name=row[2]))
            if len(profiles) >= 20:
                break
        return profiles

    def access_addresses(self, deadline=None):
        # Read actual device addresses, never saved profiles, gateway addresses
        # or a hard-coded AP default. Bound each interface independently.
        deadline = deadline if deadline is not None else time.monotonic() + 4
        result = dict(simulation=False, interfaces={})
        for kind, interface in (('wifi', 'wlan0'), ('hotspot', 'ap0')):
            device = dict(interface=interface, connected=None, connection='未知',
                          state='未知', addresses=[], error='')
            try:
                output = self.command('-t', '-f', 'GENERAL.CONNECTION,GENERAL.STATE,IP4.ADDRESS',
                                      'device', 'show', interface,
                                      deadline=min(deadline, time.monotonic() + 2))
                addresses = []
                for line in output.splitlines():
                    row = fields(line)
                    if len(row) < 2:
                        continue
                    value = ':'.join(row[1:])
                    if row[0] == 'GENERAL.CONNECTION':
                        device['connection'] = value or '—'
                    elif row[0] == 'GENERAL.STATE':
                        device['state'] = value
                        state = re.match(r'^(\d+)(?:\s|$)', value)
                        if state:
                            device['connected'] = int(state[1]) == 100
                    elif row[0].startswith('IP4.ADDRESS'):
                        try:
                            address = ipaddress.IPv4Interface(value).ip
                        except ValueError:
                            continue
                        if not (address.is_unspecified or address.is_loopback or address.is_multicast
                                or str(address) == '255.255.255.255') and str(address) not in addresses:
                            addresses.append(str(address))
                if device['connected'] is True:
                    device['addresses'] = addresses
                elif device['connected'] is None:
                    device['error'] = '接口状态未知，请稍后刷新。'
            except ValueError:
                device['error'] = f'无法读取 {interface}：接口可能未创建，或 NetworkManager 查询失败／超时。'
            result['interfaces'][kind] = device
        return result

    def status(self, deadline=None):
        deadline = deadline if deadline is not None else time.monotonic() + 8
        result = dict(simulation=False, can_connect=False, can_add=self.enabled, profiles=[], current='未知', address='未知',
                      interface='wlan0', state='未知', message='网页联网默认关闭，请完成一次性部署配置。')
        access = self.access_addresses(deadline=deadline)
        wifi = access['interfaces']['wifi']
        result.update(access=access, current=wifi['connection'], state=wifi['state'],
                      address=', '.join(wifi['addresses']) or '—')
        try:
            result['profiles'] = self.profiles(deadline=deadline)
            result['can_connect'] = self.enabled
            if self.enabled:
                result['message'] = '网页联网已启用。可能改变 IP、短暂中断热点或断开网页；无自动回退，请准备恢复入口。'
        except ValueError as exc:
            result['message'] = str(exc)
        observed = self.observer()
        result.update(preferences=self.preferences.public(), controller=observed,
                      can_configure=self.enabled and observed['available'] and not self.preferences.error,
                      can_scan=self.enabled and self.preferences.data['wifi_enabled'])
        if not self.preferences.data['wifi_enabled'] or self.configuration_pending():
            result.update(can_add=False, can_connect=False, can_scan=False)
        return result

    def connect(self, payload):
        if not self.enabled:
            raise PermissionError('真实 Wi-Fi 切换未启用；请在树莓派上明确配置 DLP_ALLOW_WIFI_SWITCH=1')
        if not self.preferences.data['wifi_enabled'] or self.configuration_pending():
            raise RuntimeError('请先打开 Wi-Fi，并等待网络设置应用完成')
        if set(payload) != {'uuid', 'confirm'} or payload.get('confirm') is not True:
            raise ValueError('请确认网络切换可能导致断线')
        try:
            identity = str(uuid.UUID(payload.get('uuid', '')))
        except (ValueError, TypeError, AttributeError):
            raise ValueError('无效的网络标识') from None
        deadline = time.monotonic() + 25
        if identity not in {p['uuid'] for p in self.profiles(deadline=deadline)}:
            raise ValueError('只能连接已保存的 wlan0 客户端 Wi-Fi，不能修改热点')
        self.command('connection', 'up', 'uuid', identity, 'ifname', 'wlan0', deadline=deadline)
        return self.status(deadline=deadline)

    def add(self, payload):
        if not self.enabled:
            raise PermissionError('网页联网未启用，请在树莓派配置 DLP_ALLOW_WIFI_SWITCH=1')
        if not self.preferences.data['wifi_enabled'] or self.configuration_pending():
            raise RuntimeError('请先打开 Wi-Fi，并等待网络设置应用完成')
        return self.provisioner(payload)
