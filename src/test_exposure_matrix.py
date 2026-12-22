import base64
import io
import threading
import unittest
from unittest.mock import Mock

from PIL import Image, ImageChops
from exposure_history import ExposureHistory
from exposure_matrix import plan, preview_plan, confirmed_plan, cell_image, MatrixJob, layout, SHAPES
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
        labels = layout(p['parameters'], p['cells'])[0]
        for c in p['cells']:
            image = cell_image(c, labels)
            self.assertIsNone(ImageChops.multiply(union, image).getbbox())
            union = ImageChops.lighter(union, image)
            self.assertEqual(image.histogram()[255], 160*160)
            self.assertEqual(c['seconds'], c['frames']/60)
        preview = preview_plan(self.spec(first=.11, step=.07))
        shown = Image.open(io.BytesIO(base64.b64decode(preview['png'])))
        self.assertIsNone(ImageChops.difference(union, shown).getbbox())
        self.assertEqual(p['total_seconds'], max(c['frames'] for c in p['cells'])/60)

    def test_rotated_targets_remain_disjoint_and_match_preview(self):
        hashes = set()
        for shape in SHAPES:
            shown = preview_plan(self.spec(shape=shape,line_x=2,line_y=3,gap_y=17,
                                           rotation=31,flip_x=True,x=43,y=-25))
            p = shown['plan']
            labels = layout(p['parameters'],p['cells'])[0]
            union = Image.new('L', labels.size)
            for c in p['cells']:
                image = cell_image(c, labels)
                self.assertTrue(image.getbbox())
                self.assertIsNone(ImageChops.multiply(union, image).getbbox())
                union = ImageChops.lighter(union,image)
            self.assertIsNone(ImageChops.difference(union, Image.open(io.BytesIO(
                base64.b64decode(shown['png'])))).getbbox())
            hashes.add(shown['meta']['sha256'])
        self.assertEqual(len(hashes),len(SHAPES))
        self.assertEqual(preview_plan(self.spec(shape='dots'))['meta']['lit_pixels'], 6*80*80)

    def test_dual_custom_and_power_are_per_cell(self):
        cells = plan(self.spec(mode='dual',pwm_step=100))['cells']
        self.assertEqual([c['pwm'] for c in cells], [100]*3+[200]*3)
        self.assertEqual([c['frames'] for c in cells], [6,12,18]*2)
        cells = plan(self.spec(mode='power',pwm_step=10))['cells']
        self.assertEqual([c['pwm'] for c in cells], list(range(100,160,10)))
        self.assertEqual([c['frames'] for c in cells], [6]*6)
        custom = [dict(seconds=.3,pwm=333),dict(seconds=.1,pwm=23)]
        launch=Mock(side_effect=lambda *_: SimulatedProjection(0,0,0))
        job,_ = self.run_job(launch, mode='custom',rows=1,columns=2,custom=custom)
        self.assertEqual(job.wait(5),0)
        self.assertEqual([(c.args[1]['frames'],c.args[1]['pwm']) for c in launch.call_args_list],[(18,333),(6,23)])
        for bad in [dict(mode='custom',custom=[]),dict(mode='dual',pwm_step=1000),
                    dict(shape='resolution',line_x=12),dict(mode='custom',custom=[custom[0]]*5+[dict(seconds=.1,pwm=0)])]:
            with self.assertRaises(ValueError):
                plan(self.spec(**bad))

    def test_photo_peer_expiry_and_pitch_bound_to_confirmation(self):
        from vision_alignment import VisionAlignment
        v=VisionAlignment()
        v.saved=dict(region=[[0,0],[10,0],[10,10]],id='saved',max_px=.1)
        v.shot=('shot','owner',float('inf'))
        data=dict(self.spec(),vision_photo='shot')
        cal=dict(sx=.04,sy=.05)
        shown=preview_plan(data,v,'owner',cal)
        self.assertIn('vision_warning',shown['meta'])
        data.update(confirm=True,expected_plan_hash=shown['plan']['hash'])
        self.assertEqual(confirmed_plan(data,v,'owner',cal)['vision']['id'],'saved')
        for peer,pitch in [('wrong',cal),('owner',None)]:
            with self.assertRaises(ValueError):
                confirmed_plan(data,v,peer,pitch)
        v.shot=None
        with self.assertRaises(ValueError):
            confirmed_plan(data,v,'owner',cal)

    def test_ten_minute_limit_for_single_cell_and_frame_rounded_batch(self):
        single = dict(rows=1, columns=1, mode='custom')
        cell = plan(self.spec(**single, custom=[dict(seconds=600,pwm=100)]))
        self.assertEqual(cell['cells'][0]['frames'], 36000)
        with self.assertRaises(ValueError):
            plan(self.spec(**single, custom=[dict(seconds=600.001,pwm=100)]))
        self.assertEqual(plan(self.spec(mode='dual', first=100, step=0))['total_seconds'], 100)
        self.assertEqual(plan(self.spec(mode='dual', first=300, step=0, pwm_step=100))['total_seconds'], 600)
        with self.assertRaisesRegex(ValueError, '累计曝光不得超过 600 秒'):
            plan(self.spec(rows=1, columns=2, mode='power', first=300+1/60, pwm_step=100))

    def test_bad_inputs_bounds_budget_and_explicit_confirmation(self):
        for changes in ({'rows':5}, {'rows':True}, {'width':1}, {'gap':0}, {'first':float('nan')},
                        {'pwm':.5}, {'step':-1}, {'x':2500}, {'height':900}, {'first':600}):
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

    def test_complete_archives_group_with_all_cell_parameters(self):
        job, history = self.run_job(lambda image, config: SimulatedProjection(0, 0, 0))
        self.assertEqual(job.wait(5), 0)
        self.assertEqual(job.completed, 6)
        records = history.list()['records']
        self.assertEqual(len(records), 1)
        for r in records:
            detail = history.get(r['id'])
            self.assertEqual(detail['state'], 'completed')
            self.assertEqual(detail['config']['matrix']['id'], job.identity)
            self.assertEqual(detail['config']['pwm'], 100)
            self.assertEqual(detail['config']['matrix']['group']['cells'], [1,2,3,4,5,6])
            self.assertEqual(len(detail['config']['matrix']['plan']['cells']), 6)

    def test_group_schedule_repeated_unsorted_deadlines_and_pwm(self):
        custom = [dict(seconds=s,pwm=p) for s,p in [(8,100),(4,200),(2,100),(4,100),(4,100),(6,200)]]
        p = plan(self.spec(mode='custom',custom=custom))
        self.assertEqual(p['schema'], 3)
        self.assertEqual(p['total_seconds'], 14)
        self.assertEqual(p['groups'][0]['cells'], [1,3,4,5])
        self.assertEqual(p['groups'][0]['steps'], [dict(at_frame=120,off=[3]),
                         dict(at_frame=240,off=[4,5]),dict(at_frame=480,off=[1])])
        launch = Mock(side_effect=lambda *_: SimulatedProjection(0,0,0))
        job, history = self.run_job(launch,mode='custom',custom=custom)
        self.assertEqual(job.wait(5),0)
        self.assertEqual(launch.call_count,2)
        self.assertEqual(job.completed,6)
        self.assertEqual(len(history.list()['records']),2)
        self.assertEqual(job.progress()['remaining_seconds'],0)

    def test_simulated_progress_counts_deadlines_not_group_start(self):
        import time
        job = MatrixJob(plan(self.spec(first=2,step=2)),Mock(),Mock(),simulation=True)
        job.group = job.plan['groups'][0]
        job.child = SimulatedProjection(12,0,0)
        job.child.started = time.monotonic()-5
        status = job.progress()
        self.assertEqual(status['completed'],2)
        self.assertAlmostEqual(status['remaining_seconds'],7,delta=.05)

    def test_failure_stops_before_next_cell(self):
        launch = Mock(side_effect=OSError('fake hardware failed'))
        job, history = self.run_job(launch)
        self.assertEqual(job.wait(5), 1)
        self.assertEqual(launch.call_count, 1)
        self.assertEqual(history.list()['records'][0]['state'], 'failed')

    def test_worker_failure_keeps_reason_and_cancels_next_pwm_group(self):
        child = Mock(spec=['wait','poll','matrix_status'])
        child.wait.return_value = child.poll.return_value = 1
        child.matrix_status.return_value = dict(completed=[1],error='矩阵传图赶不上截止时间')
        launch = Mock(return_value=child)
        job, history = self.run_job(launch,mode='dual',pwm_step=100)
        self.assertEqual(job.wait(5),1)
        self.assertEqual(launch.call_count,1)
        self.assertEqual(job.progress()['completed'],1)
        self.assertIn('赶不上',job.error)
        self.assertEqual(history.list()['records'][0]['state'],'failed')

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
