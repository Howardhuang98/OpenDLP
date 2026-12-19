"""Exercise exposure cleanup without touching GPIO or emitting UV."""
import importlib
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, patch
import numpy  # Load extension modules before patch.dict restores sys.modules.
from PIL import Image


class WorkerTests(unittest.TestCase):
    def exercise(self, failure=None, samples=None):
        gpio = MagicMock()
        gpio.input.return_value = True
        controller = MagicMock()
        dmd = controller.DLPC1438.return_value
        if failure:
            dmd.expose_pattern.side_effect = failure
        modules = {'RPi': types.ModuleType('RPi'), 'RPi.GPIO': gpio,
                   'smbus': MagicMock(), 'spidev': MagicMock(),
                   'UV_projector.controller': controller}
        with tempfile.TemporaryDirectory() as folder, patch.dict(sys.modules, modules):
            sys.modules.pop('exposure_worker', None)
            worker = importlib.import_module('exposure_worker')
            image = Path(folder)/'pattern.png'
            Image.new('L',(2560,1440)).save(image)
            job = Path(folder)/'job.json'
            job.write_text(json.dumps(dict(seconds=1,frames=60,pwm=100,image=str(image))))
            args = ['worker',str(job)]
            ticks = [0,0.1,2]
            if samples:
                args.append('42')
                gpio.input.side_effect = samples
                ticks = [0]+[i*.02 for i in range(len(samples))]+[2]
            with patch.object(worker.os,'write') as notify, patch.object(sys,'argv',args), \
                 patch.object(worker.signal,'signal'), patch.object(worker.signal,'alarm'), \
                 patch.object(worker.time,'sleep'), \
                 patch.object(worker.time,'monotonic',side_effect=ticks):
                if failure:
                    with self.assertRaises(type(failure)):
                        worker.main()
                else:
                    worker.main()
            dmd.stop_exposure.assert_called_once()
            dmd.switch_mode.assert_any_call(controller.Mode.STANDBY)
            gpio.output.assert_called_with(controller.DLPC1438.PROJ_ON,gpio.LOW)
            gpio.cleanup.assert_called_once()
            return [c.args for c in notify.call_args_list]

    def test_observer_only_notified_after_stable_signal(self):
        self.assertEqual(self.exercise(samples=[True,False,True,True,True,False,True,True]),
                         [(42,b'H'),(42,b'L')])
        self.assertEqual(self.exercise(samples=[False,True,False]), [(42,b'L')])
        self.assertEqual(self.exercise(), [])

    def test_completed_exposure_cleanup(self):
        self.exercise()

    def test_hardware_failure_cleanup(self):
        self.exercise(OSError('simulated I2C error'))

    def test_stop_cleanup(self):
        self.exercise(InterruptedError('stop requested'))


if __name__ == '__main__':
    unittest.main()
