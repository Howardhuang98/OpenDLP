"""NetworkManager D-Bus onboarding. Secrets never go through argv or temp files.

Requires python3-dbus on Raspberry Pi; imported lazily, never by the simulator.
The caller checks request token, transport, opt-in and the task lock first.
"""
import uuid

from wifi_config import wifi_config

SERVICE = 'org.freedesktop.NetworkManager'
ROOT = '/org/freedesktop/NetworkManager'


def add_wifi(payload, dbus_module=None):
    config = wifi_config(payload)
    if dbus_module is None:
        try:
            import dbus as dbus_module
        except ImportError:
            raise ValueError('树莓派缺少 python3-dbus，请完成一次性部署后再添加网络') from None
    dbus = dbus_module
    bus = None
    try:
        bus = dbus.SystemBus(private=True)
        manager = dbus.Interface(bus.get_object(SERVICE, ROOT, introspect=False), SERVICE)
        # Do not trigger an interactive PolicyKit dialog in a headless service.
        permissions = manager.GetPermissions(timeout=5)
        if any(permissions.get(p) != 'yes' for p in (
                SERVICE+'.settings.modify.system', SERVICE+'.network-control')):
            raise PermissionError('网页服务用户没有 NetworkManager 保存／连接权限；请由管理员完成一次性授权配置')
        device = manager.GetDeviceByIpIface(dbus.String('wlan0'), timeout=5)
        identity = str(uuid.uuid4())
        profile = {
            'connection': {'type': dbus.String('802-11-wireless'),
                           'id': dbus.String('DLP Wi-Fi · '+config['ssid']),
                           'uuid': dbus.String(identity), 'interface-name': dbus.String('wlan0'),
                           'autoconnect': dbus.Boolean(config['autoconnect'])},
            '802-11-wireless': {'ssid': dbus.ByteArray(config['ssid'].encode('utf-8')),
                                'mode': dbus.String('infrastructure'),
                                'hidden': dbus.Boolean(config['hidden'])},
            'ipv4': {'method': dbus.String('auto')},
            'ipv6': {'method': dbus.String('auto')},
        }
        if config['security'] != 'open':
            profile['802-11-wireless-security'] = {
                'key-mgmt': dbus.String(config['security']),
                'psk': dbus.String(config['password']), 'psk-flags': dbus.UInt32(0),
            }
        settings = dbus.Dictionary({name: dbus.Dictionary(values, signature='sv')
                                    for name, values in profile.items()}, signature='sa{sv}')
        manager.AddAndActivateConnection2(
            settings, dbus.ObjectPath(device), dbus.ObjectPath('/'),
            dbus.Dictionary({'persist': dbus.String('disk'), 'bind-activation': dbus.String('none')}, signature='sv'),
            timeout=15)
        return dict(simulation=False, submitted=True, uuid=identity,
                    message='网络已保存并提交连接请求，尚未确认联网。请读取网络查看状态和 IP；断线后通过新 IP 或恢复入口访问。')
    except dbus.DBusException:
        # D-Bus error strings may include supplied data. Never expose them.
        raise ValueError('添加网络失败或超时，结果可能未知。请读取网络核对是否已保存，勿连续重复提交；检查密码、信号、权限与 NetworkManager。') from None
    finally:
        if bus is not None:
            bus.close()
