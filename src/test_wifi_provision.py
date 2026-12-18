import json
import unittest
from unittest.mock import Mock

from app_settings import SimulatedNetwork
from network_settings import SavedWifi
from wifi_config import wifi_config
from wifi_provision import add_wifi, SERVICE


def sample(**changes):
    return dict(dict(ssid='Lab WiFi', password='DemoOnly123!', security='wpa-psk',
                     hidden=False, autoconnect=True, confirm=True), **changes)


class WifiValidationTests(unittest.TestCase):
    def test_valid_modes_and_whitespace_preserved(self):
        for data in (sample(), sample(ssid=' Lab ', password=' leading space '),
                     sample(security='sae'), sample(security='open', password=''),
                     sample(password='a'*64), sample(ssid='实验室网络')):
            self.assertEqual(wifi_config(data), data)

    def test_invalid_inputs_do_not_echo_credentials(self):
        for data in (sample(password='Secret'), sample(ssid='汉'*11), sample(ssid=''),
                     sample(ssid='a\n'), sample(password='a\n'*8), sample(password='g'*64),
                     sample(password='a'*64, security='sae'), sample(hidden='yes'),
                     sample(autoconnect=1), sample(confirm=False), sample(security='enterprise'),
                     sample(security='open'), dict(sample(), command='ignored'),
                     sample(ssid='\ud800'), []):
            with self.subTest(data_type=type(data).__name__), self.assertRaises(ValueError) as error:
                wifi_config(data)
            self.assertNotIn('DemoOnly123!', str(error.exception))

    def test_simulation_forgets_password(self):
        network = SimulatedNetwork()
        result = network.add(sample())
        self.assertTrue(result['submitted'])
        self.assertNotIn('DemoOnly123!', repr(vars(network))+json.dumps(result))
        self.assertIn('Lab WiFi', network.status()['current'])

    def test_disabled_provisioning_never_calls_backend(self):
        provisioner = Mock()
        network = SavedWifi(enabled=False, provisioner=provisioner)
        with self.assertRaises(PermissionError):
            network.add(sample())
        provisioner.assert_not_called()


class DbusProvisionTests(unittest.TestCase):
    def setUp(self):
        self.manager = Mock()
        self.manager.GetPermissions.return_value = {
            SERVICE+'.settings.modify.system': 'yes', SERVICE+'.network-control': 'yes'}
        self.manager.GetDeviceByIpIface.return_value = '/devices/wlan0'
        self.bus = Mock()
        self.dbus = Mock()
        self.dbus.SystemBus.return_value = self.bus
        self.dbus.Interface.return_value = self.manager
        self.dbus.String = str
        self.dbus.Boolean = bool
        self.dbus.UInt32 = int
        self.dbus.ObjectPath = str
        self.dbus.ByteArray = bytes
        self.dbus.Dictionary = lambda values, signature: dict(values)
        self.dbus.DBusException = type('FakeDbusException', (Exception,), {})

    def test_exact_wlan0_profile_and_system_secret_storage(self):
        result = add_wifi(sample(ssid='测试 SSID', hidden=True), self.dbus)
        self.assertTrue(result['submitted'])
        self.assertNotIn('DemoOnly123!', json.dumps(result))
        args, kwargs = self.manager.AddAndActivateConnection2.call_args
        profile, device, ap, options = args
        self.assertEqual(profile['802-11-wireless']['ssid'], '测试 SSID'.encode())
        self.assertEqual(profile['802-11-wireless']['mode'], 'infrastructure')
        self.assertTrue(profile['802-11-wireless']['hidden'])
        self.assertEqual(profile['connection']['interface-name'], 'wlan0')
        self.assertTrue(profile['connection']['autoconnect'])
        self.assertEqual(profile['802-11-wireless-security']['psk'], 'DemoOnly123!')
        self.assertEqual(profile['802-11-wireless-security']['psk-flags'], 0)
        self.assertEqual((device, ap), ('/devices/wlan0', '/'))
        self.assertEqual(options, {'persist': 'disk', 'bind-activation': 'none'})
        self.assertEqual(kwargs['timeout'], 15)
        self.bus.close.assert_called_once()

    def test_open_network_has_no_security_or_secret(self):
        add_wifi(sample(security='open', password='', autoconnect=False), self.dbus)
        profile = self.manager.AddAndActivateConnection2.call_args.args[0]
        self.assertNotIn('802-11-wireless-security', profile)
        self.assertFalse(profile['connection']['autoconnect'])

    def test_sae_network(self):
        add_wifi(sample(security='sae'), self.dbus)
        profile = self.manager.AddAndActivateConnection2.call_args.args[0]
        self.assertEqual(profile['802-11-wireless-security']['key-mgmt'], 'sae')

    def test_permission_requirement_does_not_prompt_or_escalate(self):
        self.manager.GetPermissions.return_value = {SERVICE+'.settings.modify.system': 'auth'}
        with self.assertRaises(PermissionError):
            add_wifi(sample(), self.dbus)
        self.manager.AddAndActivateConnection2.assert_not_called()
        self.manager.GetDeviceByIpIface.assert_not_called()
        self.bus.close.assert_called_once()

    def test_error_redaction_and_no_automatic_retry(self):
        self.manager.AddAndActivateConnection2.side_effect = self.dbus.DBusException('DemoOnly123! private data')
        with self.assertRaises(ValueError) as error:
            add_wifi(sample(), self.dbus)
        self.assertNotIn('DemoOnly123!', str(error.exception))
        self.manager.AddAndActivateConnection2.assert_called_once()
        self.bus.close.assert_called_once()

    def test_invalid_data_cannot_reach_dbus(self):
        with self.assertRaises(ValueError):
            add_wifi(sample(password='short'), self.dbus)
        self.dbus.SystemBus.assert_not_called()


if __name__ == '__main__':
    unittest.main()
