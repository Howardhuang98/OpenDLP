import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock

from app_settings import Settings, SimulatedNetwork, DEFAULTS
from network_settings import SavedWifi, fields


def measurement():
    return dict(name='Test calibration', plane='Test plane', date='2026-12-18',
                x_px=1000, x_mm=50, y_px=500, y_mm=30, measured=True)


class SettingsTests(unittest.TestCase):
    def test_unmeasured_by_default(self):
        s = Settings(simulated=True).public()
        self.assertIsNone(s['calibration'])
        self.assertTrue(s['simulation'])
        self.assertEqual(s['defaults'], DEFAULTS)

    def test_save_reload_and_clear(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'settings.json'
            settings = Settings(path)
            saved = settings.update(dict(revision=0, section='calibration', value=measurement()))
            self.assertEqual(saved['calibration']['sx'], 0.05)
            self.assertEqual(saved['calibration']['sy'], 0.06)
            self.assertEqual(Settings(path).public()['calibration'], saved['calibration'])
            self.assertNotIn('sx', json.loads(path.read_text())['calibration'])
            settings.update(dict(revision=1, section='calibration', value=None))
            self.assertIsNone(Settings(path).public()['calibration'])

    def test_invalid_calibration_never_saved(self):
        for key, value in [('x_px', 0), ('x_px', 2560), ('x_px', 1.2), ('y_px', 1440),
                           ('x_mm', float('nan')), ('y_mm', -1), ('measured', False),
                           ('date', 'bad'), ('plane', ''), ('name', 'x'*81)]:
            s = Settings()
            c = measurement()
            c[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                s.update(dict(revision=0, section='calibration', value=c))
            self.assertEqual(s.public()['revision'], 0)

    def test_defaults_validation_and_conflict(self):
        s = Settings()
        value = dict(DEFAULTS, seconds=600, pwm=50, poll_ms=2000)
        s.update(dict(revision=0, section='defaults', value=value))
        with self.assertRaises(RuntimeError):
            s.update(dict(revision=0, section='defaults', value=value))
        for bad in (dict(value, pwm=1024), dict(value, seconds=600.1), dict(value, poll_ms=10),
                    dict(value, auto_preview='yes'), dict(value, password='secret')):
            with self.assertRaises(ValueError):
                s.update(dict(revision=1, section='defaults', value=bad))

    def test_corrupt_file_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'settings.json'
            path.write_text('broken', encoding='utf-8')
            s = Settings(path)
            self.assertTrue(s.public()['error'])
            self.assertIsNone(s.public()['calibration'])
            with self.assertRaises(ValueError):
                s.update(dict(revision=0, section='calibration', value=None))
            self.assertEqual(path.read_text(), 'broken')

    def test_simulation_network_no_credentials(self):
        network = SimulatedNetwork()
        self.assertTrue(network.connect(dict(uuid='demo-lab', confirm=True))['simulation'])
        for bad in (dict(uuid='demo-home', confirm=False), dict(uuid='other', confirm=True),
                    dict(uuid='demo-lab', confirm=True, password='secret')):
            with self.assertRaises(ValueError):
                network.connect(bad)

    def test_simulated_addresses_follow_independent_switches(self):
        network = SimulatedNetwork()
        network.connect(dict(uuid='demo-lab', confirm=True))
        network.configure(dict(kind='hotspot', enabled=False, revision=0, confirm=True))
        state = network.access_addresses()
        self.assertTrue(state['simulation'])
        self.assertEqual(state['interfaces']['hotspot']['addresses'], [])
        self.assertEqual(state['interfaces']['wifi']['addresses'], ['192.0.2.20'])
        network.configure(dict(kind='wifi', enabled=False, revision=1, confirm=True))
        self.assertEqual(network.access_addresses()['interfaces']['wifi']['addresses'], [])


class WifiTests(unittest.TestCase):
    identity = '11111111-1111-1111-1111-111111111111'

    def test_disabled_never_executes(self):
        runner = Mock()
        with self.assertRaises(PermissionError):
            SavedWifi(runner=runner).connect(dict(uuid=self.identity, confirm=True))
        runner.assert_not_called()

    def test_escaped_colons(self):
        self.assertEqual(fields(r'a:b\:c:d\\e'), ['a', 'b:c', 'd\\e'])

    def test_only_saved_client_networks(self):
        network = SavedWifi(True)
        network.command = Mock(side_effect=[
            self.identity+':802-11-wireless:Lab\\: Test\n22222222-2222-2222-2222-222222222222:802-11-wireless:dlp-concurrent-ap',
            'infrastructure\nwlan0'])
        self.assertEqual(network.profiles(), [dict(uuid=self.identity, name='Lab: Test')])
        network.command = Mock(side_effect=[self.identity+':802-11-wireless:Other AP', 'ap\nap0'])
        self.assertEqual(network.profiles(), [])

    def test_activation_arguments_no_shell_or_secrets(self):
        runner = Mock(return_value=Mock(stdout=''))
        network = SavedWifi(True, runner)
        network.profiles = Mock(return_value=[dict(uuid=self.identity, name='Lab')])
        network.status = Mock(return_value={})
        network.connect(dict(uuid=self.identity, confirm=True))
        args, kwargs = runner.call_args
        self.assertEqual(args[0][-6:], ['connection', 'up', 'uuid', self.identity, 'ifname', 'wlan0'])
        self.assertNotIn('shell', kwargs)
        self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
        runner.reset_mock()
        with self.assertRaises(ValueError):
            network.connect(dict(uuid=self.identity, confirm=True, password='secret'))
        runner.assert_not_called()

    def test_failure_redacts_command_details(self):
        runner = Mock(side_effect=subprocess.CalledProcessError(1, ['private-data'], stderr='secret'))
        with self.assertRaises(ValueError) as error:
            SavedWifi(runner=runner).command('device', 'show', 'wlan0')
        self.assertNotIn('secret', str(error.exception))
        self.assertNotIn('private-data', str(error.exception))

    def test_expired_budget_never_starts_command(self):
        runner = Mock()
        with self.assertRaises(ValueError):
            SavedWifi(runner=runner).command('device', 'show', deadline=time.monotonic()-1)
        runner.assert_not_called()

    def test_profile_inspections_are_bounded(self):
        network = SavedWifi(True)
        rows = '\n'.join(f'{n:08x}-1111-1111-1111-111111111111:802-11-wireless:AP' for n in range(30))
        network.command = Mock(side_effect=[rows] + ['ap\nap0']*20)
        self.assertEqual(network.profiles(), [])
        self.assertEqual(network.command.call_count, 21)


if __name__ == '__main__':
    unittest.main()
