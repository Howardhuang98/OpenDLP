from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from machine_status import MachineStatus


class MachineTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.tick = 0
        self.metrics = MachineStatus(self.root, self.root, self.root, clock=lambda: self.tick)

    def test_linux_metrics_cache_and_cpu_delta(self):
        (self.root/'meminfo').write_text('MemTotal: 1000 kB\nMemAvailable: 400 kB\n')
        (self.root/'uptime').write_text('120.0 42.0')
        (self.root/'stat').write_text('cpu 100 0 50 850 0 0 0 0 0 0\n')
        zone = self.root/'thermal_zone0'
        zone.mkdir()
        (zone/'type').write_text('cpu-thermal')
        (zone/'temp').write_text('45500')
        with patch.object(MachineStatus, '_windows'):
            first = self.metrics.read()
            self.assertEqual(first['memory_used'], 600*1024)
            self.assertEqual(first['temperature_c'], 45.5)
            self.assertEqual(first['uptime_seconds'], 120)
            self.assertIsNone(first['cpu_percent'])
            (self.root/'stat').write_text('cpu 150 0 50 900 0 0 0 0 0 0\n')
            self.assertIsNone(self.metrics.read()['cpu_percent'])
            self.tick = 5
            self.assertEqual(self.metrics.read()['cpu_percent'], 50)

    def test_missing_sensors_do_not_break_disk_status(self):
        with patch.object(MachineStatus, '_windows'):
            state = self.metrics.read()
        self.assertIsNone(state['memory_used'])
        self.assertIsNone(state['temperature_c'])
        self.assertGreater(state['disk_total'], 0)

    def test_invalid_memory_and_temperature_are_not_displayed(self):
        (self.root/'meminfo').write_text('MemTotal: 100 kB\nMemAvailable: 900 kB\n')
        zone = self.root/'thermal_zone0'
        zone.mkdir()
        (zone/'type').write_text('cpu-thermal')
        (zone/'temp').write_text('999999')
        with patch.object(MachineStatus, '_windows'):
            state = self.metrics.read()
        self.assertIsNone(state['memory_total'])
        self.assertIsNone(state['temperature_c'])


if __name__ == '__main__':
    unittest.main()
