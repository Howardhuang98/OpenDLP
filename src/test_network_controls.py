"""Network intent and fixed-interface controller tests; no real network commands."""
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from network_preferences import NetworkPreferences, controller_state
from network_settings import SavedWifi

IDENTITY = '11111111-1111-1111-1111-111111111111'


def observed(revision=0, **kwargs):
    return dict(available=True, applied_revision=revision, hotspot_active=True, wifi_active=False, error='', **kwargs)


def change(kind='wifi', enabled=False, revision=0):
    return dict(kind=kind, enabled=enabled, revision=revision, confirm=True)


class PreferencesTests(unittest.TestCase):
    def test_defaults_and_persistence_without_credentials(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'network.json'
            preferences = NetworkPreferences(path)
            self.assertTrue(preferences.data['hotspot_enabled'])
            self.assertTrue(preferences.data['wifi_enabled'])
            preferences.update(change())
            preferences.update(dict(kind='default', uuid=IDENTITY, revision=1, confirm=True))
            self.assertEqual(NetworkPreferences(path).data, preferences.data)
            self.assertEqual(set(json.loads(path.read_text())), {'schema', 'revision', 'hotspot_enabled', 'wifi_enabled', 'default_uuid'})

    def test_invalid_updates_and_conflicts_do_not_mutate(self):
        preferences = NetworkPreferences()
        for bad in [change(enabled='false'), change(revision=True), change() | {'confirm': False},
                    change() | {'password': 'never-save'}, [], dict(kind='default', uuid='bad', revision=0, confirm=True)]:
            with self.subTest(bad=bad), self.assertRaises((ValueError, RuntimeError)):
                preferences.update(bad)
            self.assertEqual(preferences.data['revision'], 0)
        preferences.update(change())
        with self.assertRaises(RuntimeError):
            preferences.update(change())

    def test_corrupt_configs_are_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'network.json'
            for raw in ['[]', 'null', '{}', 'broken']:
                path.write_text(raw)
                preferences = NetworkPreferences(path)
                self.assertTrue(preferences.error)
                with self.assertRaises(ValueError):
                    preferences.update(change())
                self.assertEqual(path.read_text(), raw)

    def test_heartbeat_requires_recent_valid_v2(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'state.json'
            self.assertFalse(controller_state(path)['available'])
            valid = dict(version=2, updated_at=100, applied_revision=3, hotspot_active=True, wifi_active=False)
            path.write_text(json.dumps(valid))
            self.assertTrue(controller_state(path, now=120)['available'])
            for value in [valid | {'version': 1}, valid | {'updated_at': 0}, valid | {'updated_at': 200},
                          valid | {'applied_revision': True}, valid | {'wifi_active': 'yes'}, [], None]:
                path.write_text(json.dumps(value))
                self.assertFalse(controller_state(path, now=120)['available'])


class NetworkTests(unittest.TestCase):
    def network(self, enabled=True):
        network = SavedWifi(enabled, observer=Mock(return_value=observed()))
        network.command = Mock(return_value='')
        return network

    def test_actual_addresses_are_separate_read_only_and_available_without_opt_in(self):
        network = self.network(False)
        network.command.side_effect = [
            'GENERAL.CONNECTION:Lab\\:WiFi\nGENERAL.STATE:100 (connected)\n'
            'IP4.ADDRESS[1]:10.10.2.8/24\nIP4.ADDRESS[2]:10.10.2.9/24\nIP4.ADDRESS[3]:10.10.2.8/24',
            'GENERAL.CONNECTION:dlp-concurrent-ap\nGENERAL.STATE:100 (connected)\nIP4.ADDRESS[1]:192.168.77.1/24']
        state = network.access_addresses()
        self.assertFalse(state['simulation'])
        self.assertEqual(state['interfaces']['wifi']['connection'], 'Lab:WiFi')
        self.assertEqual(state['interfaces']['wifi']['addresses'], ['10.10.2.8', '10.10.2.9'])
        self.assertEqual(state['interfaces']['hotspot']['addresses'], ['192.168.77.1'])
        self.assertEqual([c.args[-3:] for c in network.command.call_args_list],
                         [('device', 'show', 'wlan0'), ('device', 'show', 'ap0')])

    def test_disconnected_unknown_and_missing_interfaces_never_get_default_ip(self):
        network = self.network()
        network.command.side_effect = [
            'GENERAL.STATE:30 (disconnected)\nIP4.ADDRESS[1]:10.10.2.8/24', ValueError('private details')]
        interfaces = network.access_addresses()['interfaces']
        self.assertIs(interfaces['wifi']['connected'], False)
        self.assertEqual(interfaces['wifi']['addresses'], [])
        self.assertIsNone(interfaces['hotspot']['connected'])
        self.assertEqual(interfaces['hotspot']['addresses'], [])
        self.assertNotIn('private details', interfaces['hotspot']['error'])
        network.command.side_effect = ['IP4.ADDRESS[1]:10.10.2.8/24', 'GENERAL.STATE:100 (connected)']
        interfaces = network.access_addresses()['interfaces']
        self.assertIsNone(interfaces['wifi']['connected'])
        self.assertEqual(interfaces['wifi']['addresses'], [])
        self.assertIs(interfaces['hotspot']['connected'], True)
        self.assertEqual(interfaces['hotspot']['addresses'], [])

    def test_invalid_addresses_filtered_and_one_interface_failure_is_isolated(self):
        network = self.network()
        network.command.side_effect = [ValueError('timeout'), 'GENERAL.STATE:100 (connected)\n' + '\n'.join(
            f'IP4.ADDRESS[{n}]:{ip}' for n, ip in enumerate([
                'javascript:alert(1)', '999.1.1.1/24', '::1/128', '127.0.0.1/8', '0.0.0.0/0',
                '224.0.0.1/4', '255.255.255.255/32', '192.168.50.1/24']))]
        interfaces = network.access_addresses()['interfaces']
        self.assertIsNone(interfaces['wifi']['connected'])
        self.assertEqual(interfaces['hotspot']['addresses'], ['192.168.50.1'])

    def test_address_commands_have_independent_bounded_timeouts(self):
        runner = Mock(return_value=Mock(stdout='GENERAL.STATE:100 (connected)'))
        state = SavedWifi(runner=runner).access_addresses()
        self.assertEqual(runner.call_count, 2)
        for call in runner.call_args_list:
            self.assertGreater(call.kwargs['timeout'], 0)
            self.assertLessEqual(call.kwargs['timeout'], 2)
            self.assertNotIn('shell', call.kwargs)
        self.assertEqual(state['interfaces']['wifi']['addresses'], [])

    def test_profile_query_failure_does_not_hide_read_addresses(self):
        network = self.network(False)
        network.command.return_value = 'GENERAL.STATE:100 (connected)\nIP4.ADDRESS[1]:10.0.0.8/24'
        network.profiles = Mock(side_effect=ValueError('配置列表不可读'))
        state = network.status()
        self.assertEqual(state['access']['interfaces']['wifi']['addresses'], ['10.0.0.8'])
        self.assertFalse(state['can_connect'])
        self.assertEqual(state['message'], '配置列表不可读')

    def test_scan_is_explicit_bounded_fixed_interface_and_filters(self):
        network = self.network()
        network.command.return_value = 'Lab\\:Test:55:WPA2\nLab\\:Test:88:WPA2\nGuest:32:--\nCampus:60:WPA2 802.1X\nModern:78:WPA3\n:90:WPA2\nBad:no:WPA2'
        result = network.scan({})
        self.assertEqual([n['ssid'] for n in result['networks']], ['Lab:Test', 'Modern', 'Campus', 'Guest'])
        self.assertFalse(result['networks'][2]['supported'])
        self.assertEqual(result['networks'][3]['mode'], 'open')
        self.assertEqual(network.command.call_args.args[-5:], ('list', 'ifname', 'wlan0', '--rescan', 'yes'))
        network.command.return_value = '\n'.join(f'Network{n}:50:WPA2' for n in range(400))
        self.assertEqual(len(network.scan({})['networks']), 40)

    def test_opt_in_and_service_required(self):
        network = self.network(False)
        for method, payload in [(network.configure, change()), (network.scan, {})]:
            with self.assertRaises(PermissionError):
                method(payload)
        network.command.assert_not_called()
        network.enabled = True
        network.observer.return_value = dict(available=False, applied_revision=None)
        with self.assertRaises(ValueError):
            network.configure(change())
        self.assertEqual(network.preferences.data['revision'], 0)

    def test_only_saved_client_default_and_pending_locks(self):
        network = self.network()
        network.profiles = Mock(return_value=[dict(uuid=IDENTITY, name='Lab')])
        with self.assertRaises(ValueError):
            network.configure(dict(kind='default', uuid='other', revision=0, confirm=True))
        state = network.configure(dict(kind='default', uuid=IDENTITY, revision=0, confirm=True))
        self.assertEqual(state['preferences']['default_uuid'], IDENTITY)
        self.assertTrue(network.configuration_pending())
        self.assertFalse(state['can_scan'])
        with self.assertRaises(RuntimeError):
            network.scan({})
        network.observer.return_value = observed(1)
        self.assertFalse(network.configuration_pending())
        state = network.configure(change(revision=1))
        self.assertFalse(state['can_add'])
        self.assertTrue(state['can_configure'])  # Can turn it back on.
        with self.assertRaises(RuntimeError):
            network.connect(dict(uuid=IDENTITY, confirm=True))


class ControllerTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('hotspot_test', Path(__file__).parent/'network'/'dlp-hotspot.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.controller = self.module.NetworkController()
        self.command = patch.object(self.module, 'command', return_value='').start()
        self.active = patch.object(self.module, 'active', return_value=True).start()
        self.addCleanup(patch.stopall)

    def state(self, **kwargs):
        return dict(active=False, network_preferences=dict(revision=1, hotspot_enabled=True, wifi_enabled=True, default_uuid=None) | kwargs)

    def test_busy_or_unknown_state_never_changes_network(self):
        for state in [None, {}, dict(active=True), dict(active='false'), dict(active=False, maintenance=True)]:
            self.controller.step(state)
        self.command.assert_not_called()

    def test_hotspot_status_uses_default_http_port_and_fails_closed(self):
        with patch.object(self.module.urllib.request, 'urlopen', return_value=io.BytesIO(b'{"active": false}')) as request:
            self.assertEqual(self.module.control_status(), {'active': False})
            request.assert_called_once_with('http://127.0.0.1/api/status', timeout=3)
        with patch.object(self.module.urllib.request, 'urlopen', side_effect=OSError('unreachable')):
            self.assertIsNone(self.module.control_status())

    def test_fresh_default_keeps_existing_client_and_starts_ap(self):
        self.controller.step(self.state(revision=0))
        calls = [c.args for c in self.command.call_args_list]
        self.assertIn(('nmcli', '--wait', '20', 'connection', 'up', self.module.PROFILE, 'ifname', 'ap0'), calls)
        self.assertFalse(any(c[:4] == ('nmcli', 'device', 'set', 'wlan0') for c in calls))
        self.assertEqual(self.controller.applied_revision, 0)

    def test_client_failure_does_not_prevent_hotspot_and_needs_explicit_retry(self):
        with patch.object(self.controller, 'apply_client', side_effect=ValueError('secret details')) as client, patch.object(self.controller, 'apply_hotspot') as hotspot:
            self.controller.step(self.state(default_uuid=IDENTITY))
            self.controller.step(self.state(default_uuid=IDENTITY))
            self.assertEqual(client.call_count, 1)
            self.assertEqual(hotspot.call_count, 2)
            self.assertEqual(self.controller.applied_revision, -1)
            self.assertNotIn('secret', self.controller.error)
            self.controller.step(self.state(default_uuid=IDENTITY, revision=2))
            self.assertEqual(client.call_count, 2)

    def test_wifi_off_does_not_disable_radio_or_hotspot(self):
        self.controller.step(self.state(wifi_enabled=False))
        calls = [c.args for c in self.command.call_args_list]
        self.assertIn(('nmcli', 'device', 'set', 'wlan0', 'autoconnect', 'no'), calls)
        self.assertIn(('nmcli', 'device', 'disconnect', 'wlan0'), calls)
        self.assertFalse(any('radio' in c for c in calls))
        self.assertEqual(self.controller.applied_revision, 1)

    def test_default_profile_revalidated_at_root_boundary(self):
        for details in ['802-11-wireless\nap\nap0', '802-11-wireless\ninfrastructure\nwlan1', '802-3-ethernet']:
            self.command.return_value = details
            with self.assertRaises(ValueError):
                self.controller.apply_client(self.state(default_uuid=IDENTITY)['network_preferences'])
        self.command.return_value = '802-11-wireless\ninfrastructure'  # Unbound interface is allowed.
        self.controller.apply_client(self.state(default_uuid=IDENTITY)['network_preferences'])
        self.command.assert_any_call('nmcli', '--wait', '20', 'connection', 'up', 'uuid', IDENTITY, 'ifname', 'wlan0')

    def test_hotspot_off_only_disconnects_ap0(self):
        self.command.return_value = 'Interface ap0'
        self.controller.apply_hotspot(self.state(hotspot_enabled=False)['network_preferences'])
        self.command.assert_any_call('nmcli', 'device', 'disconnect', 'ap0')
        self.assertFalse(any('wlan0' in c.args for c in self.command.call_args_list))

    def test_heartbeat_round_trip(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(self.module, 'STATE_FILE', Path(folder)/'state.json'):
            self.controller.applied_revision = 3
            self.controller.heartbeat()
            state = controller_state(Path(folder)/'state.json')
            self.assertTrue(state['available'])
            self.assertEqual(state['applied_revision'], 3)


if __name__ == '__main__':
    unittest.main()
