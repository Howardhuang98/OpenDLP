"""Virtual clock and double-buffer model: no GPIO, SPI, UV or real sleeps."""
import unittest

from PIL import Image

from exposure_matrix import group_schedule
from matrix_projection import project_group


class Clock:
    def __init__(self):
        self.now = 0
    def __call__(self):
        return self.now
    def sleep(self, seconds):
        self.now += seconds


class Projector:
    def __init__(self, clock, transfer=.01):
        self.clock, self.transfer = clock, transfer
        self.active, self.inactive = None, None
        self.started = self.end = None
        self.events = []
        self.uploads = 0
        self.preflight_uploads = 0
        self.delayed_transfer = None
        self.swap_delay = 0
    def send_pixeldata_to_buffer(self, pixels, x, y):
        self.uploads += 1
        self.clock.sleep(self.delayed_transfer if self.started is not None and self.delayed_transfer else self.transfer)
        self.inactive = tuple(pixels[:,0])
    def swap_buffer(self):
        self.clock.sleep(self.swap_delay if self.started is not None else 0)
        self.active, self.inactive = self.inactive, self.active
        self.events.append((self.clock(), self.active))
    def expose_pattern(self, *, exposed_frames):
        self.preflight_uploads = self.uploads
        self.started = self.clock()
        self.end = self.started+exposed_frames/60
    def high(self):
        return self.started is not None and self.clock()<self.end


class TimingTests(unittest.TestCase):
    def setup_group(self, seconds, **kwargs):
        clock = Clock()
        dmd = Projector(clock, **kwargs)
        labels = Image.new('L',(len(seconds)+1,1))
        labels.putdata(list(range(len(seconds)+1)))
        self.addCleanup(labels.close)
        group = group_schedule([dict(index=i+1,frames=round(s*60),pwm=100)
                                for i,s in enumerate(seconds)])[0]
        events = []
        def run(read=None):
            project_group(dmd,labels,group,read or dmd.high,events.append,
                          clock=clock,sleep=clock.sleep)
        return clock,dmd,events,run

    def test_all_start_together_then_only_expired_cells_go_dark(self):
        clock,dmd,events,run = self.setup_group([8,2,4,4,6])
        run()
        self.assertEqual(dmd.preflight_uploads,2)
        self.assertEqual(dmd.uploads,4)
        self.assertEqual([e[1] for e in dmd.events],[
            (0,255,255,255,255,255),(0,255,0,255,255,255),
            (0,255,0,0,0,255),(0,255,0,0,0,0)])
        for (tick,_),seconds in zip(dmd.events[1:],[2,4,6]):
            self.assertAlmostEqual(tick-dmd.started,seconds,delta=.0051)
        self.assertAlmostEqual(clock()-dmd.started,8,delta=.0051)
        self.assertEqual(events[-1]['completed'],[2,3,4,5,1])
        self.assertEqual(events[-1]['phase'],'completed')

    def test_equal_times_have_no_live_swaps(self):
        clock,dmd,events,run = self.setup_group([.1,.1,.1])
        run()
        self.assertEqual(len(dmd.events),1)
        self.assertEqual(events[-1]['completed'],[1,2,3])

    def test_first_cutoff_preloaded_even_if_upload_slower_than_first_time(self):
        clock,dmd,events,run = self.setup_group([.1,2],transfer=.4)
        run()
        self.assertAlmostEqual(dmd.events[1][0]-dmd.started,.1,delta=.0051)

    def test_impossible_cadence_fails_before_light(self):
        clock,dmd,events,run = self.setup_group([.1,.2,.3],transfer=.4)
        with self.assertRaisesRegex(RuntimeError,'增大曝光时间间隔'):
            run()
        self.assertIsNone(dmd.started)

    def test_slow_live_upload_and_swap_do_not_report_success(self):
        for kind in ('transfer','swap'):
            with self.subTest(kind=kind):
                clock,dmd,events,run = self.setup_group([1,2,3])
                if kind=='transfer':
                    dmd.delayed_transfer=1.2
                else:
                    dmd.swap_delay=.1
                with self.assertRaisesRegex(RuntimeError,'已停止本组'):
                    run()
                self.assertNotEqual(events[-1]['phase'],'completed')

    def test_missing_early_and_stuck_signal_fail(self):
        for mode in ('missing','early','stuck'):
            with self.subTest(mode=mode):
                clock,dmd,events,run = self.setup_group([1,2])
                def read():
                    if mode=='missing':
                        return False
                    if mode=='stuck':
                        return True
                    return clock()<dmd.started+.5
                with self.assertRaisesRegex(RuntimeError,'信号|提前结束'):
                    run(read)
                self.assertNotEqual(events[-1]['phase'],'completed')


if __name__ == '__main__':
    unittest.main()
