"""Startup regression tests: all GPIO and I2C access is simulated."""
import errno
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import MagicMock, patch


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.gpio = MagicMock(IN=0, OUT=1, HIGH=1, LOW=0)
        self.gpio.input.return_value = True
        modules = {'RPi': types.ModuleType('RPi'), 'RPi.GPIO': self.gpio}
        spec = importlib.util.spec_from_file_location(
            'startup_driver_under_test', Path(__file__).parent / 'UV_projector/controller.py')
        self.driver = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(self.driver)
        self.bus = MagicMock()
        self.bus.read_i2c_block_data.return_value = [0]
        self.now = 0.0
        self.clock = patch.object(self.driver.time, 'monotonic', side_effect=lambda: self.now)
        self.sleep = patch.object(self.driver.time, 'sleep', side_effect=self.advance)
        self.clock.start()
        self.sleep_mock = self.sleep.start()
        self.addCleanup(self.clock.stop)
        self.addCleanup(self.sleep.stop)

    def advance(self, duration):
        self.now += duration

    def start(self, **kwargs):
        return self.driver.DLPC1438(self.bus, MagicMock(), **kwargs)

    def test_warm_start_accepts_zero_without_reset_or_sleep(self):
        dmd = self.start()
        self.assertEqual(dmd.SPI_BUFFER_INDEX, 0)
        self.gpio.setup.assert_any_call(dmd.PROJ_ON, self.gpio.OUT, initial=self.gpio.HIGH)
        self.gpio.output.assert_not_called()
        self.sleep_mock.assert_not_called()

    def test_cold_start_retries_transient_i2c_with_irq_low(self):
        self.bus.read_i2c_block_data.side_effect = [OSError('off'), OSError('booting'), [1]]
        self.gpio.input.return_value = False
        dmd = self.start()
        self.assertEqual(dmd.SPI_BUFFER_INDEX, 1)
        self.assertGreaterEqual(self.now, 1.05)
        self.gpio.output.assert_called_once_with(5, 1)

    def test_stuck_irq_times_out_and_powers_off(self):
        self.bus.read_i2c_block_data.side_effect = OSError('off')
        self.gpio.input.return_value = False
        with self.assertRaisesRegex(TimeoutError, 'HOST_IRQ=False'):
            self.start(startup_timeout=0.2)
        self.assertAlmostEqual(self.now, 1.2)
        self.gpio.output.assert_called_with(5, 0)

    def test_stuck_i2c_includes_last_error(self):
        self.bus.read_i2c_block_data.side_effect = OSError(getattr(errno, 'EREMOTEIO', errno.EIO), 'no response')
        with self.assertRaisesRegex(TimeoutError, 'last I2C error:.*no response'):
            self.start(startup_timeout=0.2)
        self.gpio.output.assert_called_with(5, 0)

    def test_permission_error_fails_without_power_change(self):
        self.bus.read_i2c_block_data.side_effect = PermissionError(errno.EACCES, 'denied')
        with self.assertRaises(PermissionError):
            self.start()
        self.gpio.output.assert_not_called()
        self.assertFalse(any(c.args[0] == 5 for c in self.gpio.setup.call_args_list))
        self.sleep_mock.assert_not_called()

    def test_invalid_buffer_is_retried(self):
        self.bus.read_i2c_block_data.side_effect = [[255], [], [1]]
        self.assertEqual(self.start().SPI_BUFFER_INDEX, 1)
        self.assertGreater(self.now, 0)

    def test_external_mode_waits_for_register_and_sys_ready(self):
        dmd = self.start()
        self.bus.read_i2c_block_data.side_effect = [[255], [255], [6], [6]]
        self.gpio.input.side_effect = lambda pin: self.now >= 0.1
        dmd.switch_mode(self.driver.Mode.EXTERNALPRINT)
        self.assertAlmostEqual(self.now, 0.1)

    def test_external_mode_sys_ready_timeout(self):
        dmd = self.start(mode_timeout=0.2)
        self.bus.read_i2c_block_data.return_value = [6]
        self.gpio.input.return_value = False
        with self.assertRaisesRegex(TimeoutError, 'EXTERNALPRINT and SYS_RDY high'):
            dmd.switch_mode(self.driver.Mode.EXTERNALPRINT)
        self.assertAlmostEqual(self.now, 0.2)

    def test_wrong_mode_times_out(self):
        dmd = self.start(mode_timeout=0.2)
        with self.assertRaisesRegex(TimeoutError, 'mode STANDBY'):
            dmd.switch_mode(self.driver.Mode.STANDBY)

    def test_standby_does_not_require_sys_ready(self):
        dmd = self.start()
        self.bus.read_i2c_block_data.return_value = [255]
        self.gpio.input.return_value = False
        dmd.switch_mode(self.driver.Mode.STANDBY)
        self.sleep_mock.assert_not_called()

    def test_invalid_timeouts(self):
        for name in ('startup_timeout', 'mode_timeout'):
            for value in (0, -1, float('nan'), float('inf')):
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    self.start(**{name: value})
        self.bus.read_i2c_block_data.assert_not_called()


if __name__ == '__main__':
    unittest.main()
