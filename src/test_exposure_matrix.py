import base64
import io
import threading
import unittest
from unittest.mock import Mock

from PIL import Image, ImageChops
from exposure_history import ExposureHistory
from exposure_matrix import plan, preview_plan, confirmed_plan, cell_image, MatrixJob
from exposure_recording import SimulatedProjection


def options():
    return dict(matrix=dict(rows=2, columns=3, width=160, height=160, gap=40,
                            x=0, y=0, first=.1, step=.1, pwm=100))


class MatrixTests(unittest.TestCase):
    def spec(self, **changes):
        payload = options()
        payload['matrix'].update(changes)
        return payload

    def test_disjoint_exact_pixels_and_frame_rounded_times(self):
        p = plan(self.spec(first=.11, step=.07))
        union = Image.new('L', (2560, 1440))
        for c in p['cells']:
            image = cell_image(c)
            self.assertIsNone(ImageChops.multiply(union, image).getbbox())
            union = ImageChops.lighter(union, image)
            self.assertEqual(image.histogram()[255], 160*160)
            self.assertEqual(c['seconds'], c['frames']/60)
        preview = preview_plan(self.spec(first=.11, step=.07))
        shown = Image.open(io.BytesIO(base64.b64decode(preview['png'])))
        self.assertIsNone(ImageChops.difference(union, shown).getbbox())
        self.assertEqual(p['total_seconds'], sum(c['frames'] for c in p['cells'])/60)

    def test_bad_inputs_bounds_budget_and_explicit_confirmation(self):
        for changes in ({'rows':5}, {'rows':True}, {'width':1}, {'gap':0}, {'first':float('nan')},
                        {'pwm':.5}, {'step':-1}, {'x':2500}, {'height':900}, {'first':100}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                plan(self.spec(**changes))
        p = self.spec()
        with self.assertRaises(ValueError):
            confirmed_plan(p)
        p.update(confirm=True, expected_plan_hash=plan(p)['hash'])
        self.assertEqual(confirmed_plan(p)['hash'], p['expected_plan_hash'])
        p['matrix']['pwm'] = 101
        with self.assertRaisesRegex(ValueError, '重新预览'):
            confirmed_plan(p)

    def run_job(self, launch, **changes):
        history = ExposureHistory()
        self.addCleanup(history.close)
        job = MatrixJob(plan(self.spec(**changes)), launch, history, simulation=True)
        job.start()
        return job, history

    def test_complete_archives_every_cell_under_one_batch(self):
        job, history = self.run_job(lambda image, config: SimulatedProjection(0, 0, 0))
        self.assertEqual(job.wait(5), 0)
        self.assertEqual(job.completed, 6)
        records = history.list()['records']
        self.assertEqual(len(records), 6)
        for r in records:
            detail = history.get(r['id'])
            self.assertEqual(detail['state'], 'completed')
            self.assertEqual(detail['config']['matrix']['id'], job.identity)
            self.assertEqual(detail['config']['pwm'], 100)

    def test_failure_stops_before_next_cell(self):
        launch = Mock(side_effect=OSError('fake hardware failed'))
        job, history = self.run_job(launch)
        self.assertEqual(job.wait(5), 1)
        self.assertEqual(launch.call_count, 1)
        self.assertEqual(history.list()['records'][0]['state'], 'failed')

    def test_stop_current_cell_no_later_projection(self):
        launched = threading.Event()
        def launch(image, config):
            child = SimulatedProjection(30, 0, 0)
            launched.set()
            return child
        spawn = Mock(side_effect=launch)
        job, history = self.run_job(spawn)
        self.assertTrue(launched.wait(5))
        job.terminate()
        self.assertEqual(job.wait(5), -15)
        self.assertEqual(spawn.call_count, 1)
        self.assertEqual(history.list()['records'][0]['state'], 'stopped')

    def test_storage_failure_never_starts_projection(self):
        history, launch = Mock(), Mock()
        history.active_id = None
        history.begin.side_effect = OSError('disk full')
        job = MatrixJob(plan(self.spec()), launch, history)
        job.start()
        self.assertEqual(job.wait(5), 1)
        launch.assert_not_called()

    def test_cancel_before_start_has_no_history_or_light(self):
        history, launch = ExposureHistory(), Mock()
        self.addCleanup(history.close)
        job = MatrixJob(plan(self.spec()), launch, history)
        job.terminate(); job.start()
        self.assertEqual(job.wait(5), -15)
        launch.assert_not_called()
        self.assertEqual(history.list()['records'], [])


if __name__ == '__main__':
    unittest.main()
