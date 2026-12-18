"""Persistent network intent, separate from credentials and observed device state."""
import json
import time
import uuid
from pathlib import Path

STATE_FILE = Path('/run/dlp-network-state.json')


class NetworkPreferences:
    def __init__(self, path=None, simulated=False):
        self.path = Path(path) if path else None
        self.simulated = simulated
        self.error = None
        self.data = dict(revision=0, hotspot_enabled=True, wifi_enabled=True, default_uuid=None)
        if self.path and self.path.exists():
            try:
                value = json.loads(self.path.read_text(encoding='utf-8'))
                if not isinstance(value, dict):
                    raise ValueError()
                schema = value.pop('schema')
                if type(schema) is not int or schema != 1 or set(value) != set(self.data):
                    raise ValueError()
                if type(value['revision']) is not int or value['revision'] < 0:
                    raise ValueError()
                for key in ('hotspot_enabled', 'wifi_enabled'):
                    if type(value[key]) is not bool:
                        raise ValueError()
                if value['default_uuid'] is not None:
                    self.identity(value['default_uuid'])
                self.data = value
            except (ValueError, KeyError, TypeError, OSError):
                self.error = '网络开关配置损坏；保留当前网络，不自动覆盖。请检查配置文件。'

    def identity(self, value):
        if not isinstance(value, str):
            raise ValueError('请选择默认 Wi-Fi')
        if self.simulated and value.startswith('demo-') and len(value) < 80:
            return value
        try:
            return str(uuid.UUID(value))
        except ValueError:
            raise ValueError('无效的网络标识') from None

    def public(self):
        return dict(self.data, error=self.error)

    def update(self, payload):
        if self.error:
            raise ValueError(self.error)
        if not isinstance(payload, dict) or payload.get('confirm') is not True:
            raise ValueError('请确认网络变化可能导致断线')
        kind = payload.get('kind')
        value_key = 'uuid' if kind == 'default' else 'enabled'
        if kind not in ('hotspot', 'wifi', 'default') or set(payload) != {'kind', value_key, 'revision', 'confirm'}:
            raise ValueError('无效的网络设置请求')
        if type(payload['revision']) is not int or payload['revision'] != self.data['revision']:
            raise RuntimeError('网络设置已变化，请刷新后重试')
        updated = dict(self.data)
        if kind == 'default':
            updated['default_uuid'] = self.identity(payload['uuid'])
        else:
            if type(payload['enabled']) is not bool:
                raise ValueError('网络开关必须为布尔值')
            updated[kind+'_enabled'] = payload['enabled']
        updated['revision'] += 1
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix('.tmp')
            temporary.write_text(json.dumps(dict(schema=1, **updated)), encoding='utf-8')
            temporary.replace(self.path)
        self.data = updated
        return self.public()


def controller_state(path=STATE_FILE, now=None):
    """Only a recent v2 daemon heartbeat is evidence that switches can apply."""
    fallback = dict(available=False, applied_revision=None, hotspot_active=None, wifi_active=None,
                    error='网络开关服务未就绪；请更新并启动 dlp-hotspot.service。')
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        if not isinstance(data, dict) or type(data.get('updated_at')) not in (int, float):
            return fallback
        age = (time.time() if now is None else now) - data['updated_at']
        if type(data['version']) is not int or data['version'] != 2 or not 0 <= age < 90:
            return fallback
        if type(data['applied_revision']) is not int:
            return fallback
        for key in ('hotspot_active', 'wifi_active'):
            if data[key] is not None and type(data[key]) is not bool:
                return fallback
        return dict(available=True, applied_revision=data['applied_revision'],
                    hotspot_active=data['hotspot_active'], wifi_active=data['wifi_active'],
                    error=str(data.get('error', ''))[:300])
    except (OSError, ValueError, KeyError, TypeError):
        return fallback
