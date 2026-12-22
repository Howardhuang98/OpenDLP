"""Exercise exposure cleanup without touching GPIO or emitting UV."""
import importlib
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
import weakref
from unittest.mock import MagicMock, patch
import numpy  # Load extension modules before patch.dict restores sys.modules.
from PIL import Image


class WorkerTests(unittest.TestCase):
    def exercise(self, failure=None, samples=None, matrix=False):
        gpio = MagicMock()
        gpio.input.return_value = True
        controller = MagicMock()
        dmd = controller.DLPC1438.return_value
        uploaded = []
        def receive_pixels(pixels, x, y):
            self.assertEqual(pixels.shape, (2560, 1440))
            self.assertEqual(pixels.dtype, numpy.uint8)
            self.assertEqual((x, y), (0, 0))
            uploaded.append(weakref.ref(pixels))
        # A Mock would retain its call arguments and hide the real lifetime.
        dmd.send_pixeldata_to_buffer = receive_pixels
        def expose(**kwargs):
            self.assertEqual(len(uploaded), 1)
            self.assertIsNone(uploaded[0](), 'uploaded image retained during exposure')
            if failure:
                raise failure
        dmd.expose_pattern.side_effect = expose
        modules = {'RPi': types.ModuleType('RPi'), 'RPi.GPIO': gpio,
                   'smbus': MagicMock(), 'spidev': MagicMock(),
                   'UV_projector.controller': controller}
        with tempfile.TemporaryDirectory() as folder, patch.dict(sys.modules, modules):
            sys.modules.pop('exposure_worker', None)
            worker = importlib.import_module('exposure_worker')
            image = Path(folder)/'pattern.png'
            Image.new('L',(2560,1440)).save(image)
            job = Path(folder)/'job.json'
            config = dict(seconds=1,frames=60,pwm=100,image=str(image))
            if matrix:
                from exposure_matrix import plan
                from test_exposure_matrix import options
                payload = options()
                payload['matrix'].update(rows=1,columns=1,first=1,step=0)
                spec = plan(payload)
                config.update(matrix=dict(id='test-batch',plan=spec,group=spec['groups'][0]),
                              matrix_progress=str(Path(folder)/'progress.json'))
            job.write_text(json.dumps(config))
            args = ['worker',str(job)]
            ticks = [0,0.1,2]
            if samples:
                args.append('42')
                gpio.input.side_effect = samples
                ticks = [0]+[i*.02 for i in range(len(samples))]+[2]
            with patch.object(worker.os,'write') as notify, patch.object(sys,'argv',args), \
                 patch('matrix_projection.project_group') as project, \
                 patch.object(worker.signal,'signal'), patch.object(worker.signal,'alarm',create=True), \
                 patch.object(worker.signal,'SIGALRM',14,create=True), \
                 patch.object(worker.time,'sleep'), \
                 patch.object(worker.time,'monotonic',side_effect=ticks):
                def project_matrix(controller, labels, group, read, report):
                    self.assertIs(controller,dmd)
                    self.assertEqual(labels.size,(2560,1440))
                    self.assertEqual(group['frames'],60)
                    self.assertTrue(read())
                    report(dict(phase='active',started_at=0,completed=[]))
                    if failure:
                        raise failure
                    report(dict(phase='completed',completed=[1]))
                project.side_effect = project_matrix
                if failure:
                    with self.assertRaises(type(failure)):
                        worker.main()
                else:
                    worker.main()
                if matrix:
                    project.assert_called_once()
                    state=json.loads(Path(config['matrix_progress']).read_text())
                    self.assertEqual(state['id'],'test-batch')
                    self.assertEqual(state['group'],1)
                    self.assertEqual(state['phase'],'failed' if failure else 'completed')
                    if failure:
                        self.assertEqual(state['error'],str(failure))
                else:
                    project.assert_not_called()
            self.assertEqual(dmd.stop_exposure.call_count,2 if matrix and failure else 1)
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

    def test_matrix_worker_reports_and_cleans_up_on_success_failure_and_stop(self):
        self.exercise(matrix=True)
        self.exercise(OSError('matrix transfer failed'),matrix=True)
        self.exercise(InterruptedError('matrix stopped'),matrix=True)


if __name__ == '__main__':
    unittest.main()
