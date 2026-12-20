"""Validated application preferences, separate from OS/network configuration."""
import copy
from datetime import date, datetime, timezone
import json
import math
import uuid
from pathlib import Path
from wifi_config import wifi_config
from network_preferences import NetworkPreferences
from calibration_workflow import validate_manual_record, evaluate_manual

MAX_EXPOSURE_SECONDS = 600
DEFAULTS = dict(seconds=10, pwm=100, auto_preview=True, show_grid=False, poll_ms=1000,
                record_before=5, record_after=5)


def bounded(data, key, low, high, integer=False):
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f'{key} 必须为有限数值')
    if not low <= value <= high or (integer and int(value) != value):
        raise ValueError(f'{key} 超出范围 {low}–{high}')
    return value


def calibration(data):
    if data is None:
        return None
    keys = {'name', 'plane', 'date', 'x_px', 'x_mm', 'y_px', 'y_mm', 'measured'}
    if not isinstance(data, dict) or set(data) not in (keys, keys | {'workflow'}) or data.get('measured') is not True:
        raise ValueError('请完整填写标定数据，并确认来自该曝光平面的实测值')
    result = {}
    for key, maximum in (('name', 80), ('plane', 240)):
        text = data[key]
        if not isinstance(text, str) or not text.strip() or len(text) > maximum:
            raise ValueError(f'{key} 不能为空且不能超过 {maximum} 字符')
        result[key] = text.strip()
    try:
        result['date'] = date.fromisoformat(data['date']).isoformat()
    except (TypeError, ValueError):
        raise ValueError('标定日期必须为 YYYY-MM-DD') from None
    for key, limit in (('x_px', 2559), ('y_px', 1439)):
        result[key] = bounded(data, key, 1, limit, True)
    for key in ('x_mm', 'y_mm'):
        result[key] = bounded(data, key, 0.000001, 10000)
    result['measured'] = True
    if 'workflow' in data:
        result['workflow'] = validate_manual_record(data['workflow'], result['x_px'], result['y_px'], result['x_mm'], result['y_mm'])
    return result


def defaults(data):
    if isinstance(data, dict):
        data = {'record_before': 5, 'record_after': 5, **data}
    if not isinstance(data, dict) or set(data) != set(DEFAULTS):
        raise ValueError('默认参数字段不完整或包含未知设置')
    result = dict(seconds=bounded(data, 'seconds', 0.1, MAX_EXPOSURE_SECONDS),
                  pwm=bounded(data, 'pwm', 0, 1023, True),
                  poll_ms=bounded(data, 'poll_ms', 1000, 5000, True))
    for key in ('auto_preview', 'show_grid'):
        if not isinstance(data[key], bool):
            raise ValueError(f'{key} 必须为布尔值')
        result[key] = data[key]
    for key in ('record_before', 'record_after'):
        result[key] = bounded(data, key, 0, 30)
    return result


class Settings:
    """Caller serializes operations with its task lock. No password fields."""
    def __init__(self, path=None, simulated=False):
        self.path = Path(path) if path is not None else None
        self.simulated = simulated
        self.error = None
        self.data = dict(revision=0, calibration=None, defaults=DEFAULTS.copy(), updated_at=None)
        if self.path and self.path.exists():
            try:
                saved = json.loads(self.path.read_text(encoding='utf-8'))
                if not isinstance(saved, dict) or saved.get('schema') != 1:
                    raise ValueError('设置文件格式不兼容')
                rev = saved['revision']
                if type(rev) is not int or rev < 0:
                    raise ValueError('无效版本号')
                self.data = dict(revision=rev, calibration=calibration(saved['calibration']),
                                 defaults=defaults(saved['defaults']), updated_at=saved.get('updated_at'))
            except (ValueError, KeyError, TypeError, OSError):
                self.error = '设置文件无法读取；已使用未标定和安全默认值。请检查或备份设置文件后重启，当前禁止覆盖。'

    def public(self):
        result = copy.deepcopy(self.data)
        result.update(simulation=self.simulated, storage='file' if self.path else 'memory', error=self.error)
        c = result['calibration']
        if c:
            c['sx'] = c['x_mm'] / c['x_px']
            c['sy'] = c['y_mm'] / c['y_px']
            if 'workflow' in c:
                v = c['workflow']['verification']
                c['verification_report'] = evaluate_manual(c['x_mm'], c['y_mm'], v['x_mm'], v['y_mm'], v['tolerance_percent'])
        return result

    def update(self, payload):
        if self.error:
            raise ValueError(self.error)
        if set(payload) != {'revision', 'section', 'value'}:
            raise ValueError('设置请求包含未知字段或字段缺失')
        if type(payload['revision']) is not int or payload['revision'] != self.data['revision']:
            raise RuntimeError('设置已被其他页面修改，请重新加载设置后再保存')
        section = payload['section']
        if section not in ('calibration', 'defaults'):
            raise ValueError('不支持修改此系统参数')
        value = calibration(payload['value']) if section == 'calibration' else defaults(payload['value'])
        updated = copy.deepcopy(self.data)
        updated.update(revision=self.data['revision'] + 1, updated_at=datetime.now(timezone.utc).isoformat())
        updated[section] = value
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix('.tmp')
            temp.write_text(json.dumps(dict(schema=1, **updated), ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(self.path)
        self.data = updated
        return self.public()


class SimulatedNetwork:
    """Demonstration profiles only; never accesses the host network."""
    PROFILES = [dict(uuid='demo-lab', name='示例：实验室 Wi-Fi'), dict(uuid='demo-home', name='示例：家庭 Wi-Fi')]

    def __init__(self, preferences=None):
        self.current = None
        self.profiles = copy.deepcopy(self.PROFILES)
        self.preferences = preferences if preferences is not None else NetworkPreferences(simulated=True)

    def configure(self, payload):
        if not isinstance(payload, dict):
            raise ValueError('请求必须为 JSON 对象')
        if payload.get('kind') == 'default' and payload.get('uuid') not in {p['uuid'] for p in self.profiles}:
            raise ValueError('请选择已保存的模拟 Wi-Fi')
        self.preferences.update(payload)
        p = self.preferences.data
        if not p['wifi_enabled']:
            self.current = None
        elif p['default_uuid'] and payload['kind'] in ('wifi', 'default'):
            self.current = next((p1['name'] for p1 in self.profiles if p1['uuid'] == p['default_uuid']), None)
        return self.status()

    def scan(self, payload):
        if not isinstance(payload, dict) or payload or not self.preferences.data['wifi_enabled']:
            raise ValueError('请先打开 Wi-Fi；搜索请求无需额外参数')
        return dict(simulation=True, networks=[
            dict(ssid='Lab WiFi', signal=92, security='WPA2', mode='wpa-psk', supported=True),
            dict(ssid='DLP Studio', signal=73, security='WPA3', mode='sae', supported=True),
            dict(ssid='Guest', signal=55, security='开放', mode='open', supported=True),
            dict(ssid='Campus Enterprise', signal=42, security='WPA2 802.1X', mode=None, supported=False)],
            message='找到示例网络。')

    def access_addresses(self):
        p = self.preferences.data
        wifi = bool(self.current) and p['wifi_enabled']
        hotspot = p['hotspot_enabled']
        return dict(simulation=True, interfaces=dict(
            wifi=dict(interface='wlan0', connected=wifi, connection=self.current or '模拟未连接',
                      addresses=['192.0.2.20'] if wifi else [], error=''),
            hotspot=dict(interface='ap0', connected=hotspot, connection='DLP-Control（模拟）',
                         addresses=['192.0.2.1'] if hotspot else [], error='')))

    def status(self):
        p = self.preferences.public()
        return dict(simulation=True, can_connect=p['wifi_enabled'], can_add=p['wifi_enabled'],
                    can_scan=p['wifi_enabled'], can_configure=not p['error'], preferences=p,
                    controller=dict(available=True, applied_revision=p['revision'],
                                    hotspot_active=p['hotspot_enabled'], wifi_active=bool(self.current), error=''),
                    profiles=copy.deepcopy(self.profiles), access=self.access_addresses(),
                    current=self.current or '模拟未连接', address='—', interface='wlan0（模拟）',
                    message='')

    def connect(self, payload):
        if not self.preferences.data['wifi_enabled']:
            raise ValueError('请先打开 Wi-Fi')
        if set(payload) != {'uuid', 'confirm'} or payload.get('confirm') is not True:
            raise ValueError('请确认网络切换可能导致断线')
        for profile in self.profiles:
            if profile['uuid'] == payload['uuid']:
                self.current = profile['name']
                return self.status()
        raise ValueError('请选择已列出的模拟网络')

    def add(self, payload):
        if not self.preferences.data['wifi_enabled']:
            raise ValueError('请先打开 Wi-Fi')
        config = wifi_config(payload)
        identity = 'demo-'+str(uuid.uuid4())
        name = '模拟新增：'+config['ssid']
        self.profiles.append(dict(uuid=identity, name=name))
        self.current = name
        return dict(simulation=True, submitted=True, uuid=identity,
                    message='模拟连接成功。')
