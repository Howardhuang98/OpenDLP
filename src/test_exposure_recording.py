import json
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from PIL import Image
from app_settings import Settings, DEFAULTS
from exposure_history import ExposureHistory, history_response
from exposure_recording import RecordedJob, SimulatedProjection, recording_options, FrameRecorder


class Camera:
    def __init__(self, fail_at=None):
        self.calls, self.times = [], []
        self.fail_at, self.released = fail_at, False

    def capture(self, request, guard):
        if not guard():
            return None
        self.calls.append(request)
        if len(self.calls) == self.fail_at:
            raise RuntimeError('camera disconnected')
        self.times.append(time.monotonic())
        return {'frame': Image.new('L', (1280, 1024), len(self.calls)*10 % 255)}

    def release(self):
        self.released = True


class RecordingSettingsTests(unittest.TestCase):
    def test_frames_are_released_before_next_capture_and_on_save_failure(self):
        for fail in (False, True):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as folder:
                camera = Camera()
                recorder = FrameRecorder(camera, folder, None, 10)
                recorder.interval = 0
                frames = []
                def capture(request, guard):
                    if frames:
                        with self.assertRaises(ValueError):
                            frames[-1].getpixel((0, 0))
                        recorder.stop_event.set()
                    frame = Image.new('L', (1280, 1024), 80)
                    frames.append(frame)
                    return dict(frame=frame)
                camera.capture = capture
                if fail:
                    with patch.object(Image.Image, 'save', side_effect=OSError('disk full')):
                        recorder.run()
                    self.assertIn('disk full', recorder.error)
                else:
                    recorder.run()
                    self.assertEqual(len(recorder.frames), 2)
                    self.assertFalse(recorder.error)
                for frame in frames:
                    with self.assertRaises(ValueError):
                        frame.getpixel((0, 0))
                self.assertTrue(camera.released)

    def test_long_recording_covers_full_window_within_frame_budget(self):
        for window in (200, 10 + 30 + 600 + 65):
            recorder = FrameRecorder(Camera(), '.', None, window)
            self.assertLessEqual(1 + int(window / recorder.interval), 600)
            self.assertGreaterEqual(recorder.interval, .5)
            if window == 200:
                self.assertEqual(recorder.interval, .5)

    def test_old_preferences_load_with_five_second_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'settings.json'
            value = {k: v for k, v in DEFAULTS.items() if not k.startswith('record_')}
            path.write_text(json.dumps(dict(schema=1, revision=7, calibration=None, defaults=value)))
            settings = Settings(path)
            self.assertIsNone(settings.error)
            self.assertEqual(settings.public()['defaults']['record_before'], 5)
            self.assertEqual(settings.public()['defaults']['record_after'], 5)
            self.assertEqual(settings.public()['revision'], 7)

    def test_durations_are_bounded_finite_numbers(self):
        for key in ('record_before', 'record_after'):
            for value in (-1, 31, True, float('nan'), '5'):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    Settings().update(dict(revision=0, section='defaults', value=dict(DEFAULTS, **{key:value})))

    def test_options_are_opt_in_and_use_saved_durations(self):
        self.assertIsNone(recording_options({}, DEFAULTS))
        with patch('exposure_recording.shutil.which', return_value='ffmpeg'):
            payload = dict(source='test', expected_image_sha256='confirmed', record=dict(enabled=True))
            self.assertEqual(recording_options(payload, DEFAULTS), dict(before=5, after=5, manual=None))
            for record in (True, {}, {'enabled': False}, {'enabled':True, 'before':0},
                           {'enabled':True, 'manual':{'exposure_ms':501,'gain_db':0}}):
                with self.assertRaises(ValueError):
                    recording_options(dict(payload, record=record), DEFAULTS)
            with self.assertRaises(ValueError):
                recording_options(dict(payload, observe={}), DEFAULTS)
        with patch('exposure_recording.shutil.which', return_value=None), self.assertRaisesRegex(ValueError, 'FFmpeg'):
            recording_options(payload, DEFAULTS)


@unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg required for actual MP4 encoding')
class RecordingTests(unittest.TestCase):
    def setUp(self):
        self.history = ExposureHistory()
        self.addCleanup(self.history.close)
        self.identity = self.history.begin(Image.new('L', (8, 8)), dict(seconds=.1, pwm=5))

    def make_job(self, before=.1, after=.1, camera=None, seconds=.1, prepare=0):
        camera = camera or Camera()
        children = []
        def launch():
            children.append(SimulatedProjection(seconds, prepare=prepare, cleanup=.05))
            return children[0]
        job = RecordedJob(camera, dict(before=before, after=after, manual=None), launch,
                          lambda: children[0].phase(), self.history, self.identity, seconds)
        job.start()
        self.addCleanup(lambda: (job.terminate(), job.wait(timeout=75)))
        return job, camera, children

    def test_default_pre_and_post_roll_five_seconds_and_real_mp4(self):
        job, camera, children = self.make_job(before=5, after=5)
        self.assertIsNone(job.poll())
        with self.assertRaises(RuntimeError):
            self.history.delete(self.identity)
        self.assertEqual(job.wait(timeout=25), 0, job.error)
        self.assertGreaterEqual(children[0].started-camera.times[0], 5)
        self.assertGreaterEqual(time.monotonic()-children[0].started, 5.1)
        video, mime = history_response(self.history, '/api/history/'+self.identity+'/video')
        self.assertEqual(mime, 'video/mp4')
        self.assertIn(b'ftyp', video[:32])
        record = self.history.get(self.identity)['video']
        self.assertGreaterEqual(record['seconds'], 10)
        self.assertFalse(record['partial'])
        self.assertTrue(camera.released)

    def test_failed_start_never_launches_uv(self):
        job, camera, children = self.make_job(camera=Camera(fail_at=1))
        self.assertEqual(job.wait(timeout=10), 1)
        self.assertFalse(children)
        self.assertIn('camera disconnected', job.error)
        self.assertIsNone(self.history.get(self.identity)['video'])

    def test_stop_before_exposure_saves_partial_without_launch(self):
        job, camera, children = self.make_job(before=5)
        deadline = time.monotonic()+5
        while not camera.times and time.monotonic()<deadline:
            time.sleep(.01)
        job.terminate()
        self.assertEqual(job.wait(timeout=15), -15, job.error)
        self.assertFalse(children)
        self.assertTrue(self.history.get(self.identity)['video']['partial'])

    def test_stop_during_exposure_stops_child_and_skips_tail(self):
        job, camera, children = self.make_job(before=0, after=30, seconds=10)
        deadline = time.monotonic()+5
        while not children and time.monotonic()<deadline:
            time.sleep(.01)
        job.terminate()
        self.assertTrue(children[0].stopped)
        self.assertEqual(job.wait(timeout=15), -15, job.error)
        self.assertTrue(self.history.get(self.identity)['video']['partial'])

    def test_camera_failure_during_exposure_stops_child(self):
        job, camera, children = self.make_job(before=0, seconds=10, camera=Camera(fail_at=2))
        self.assertEqual(job.wait(timeout=15), 1)
        self.assertTrue(children[0].stopped)
        self.assertIn('camera disconnected', job.error)

    def test_stop_during_post_roll_does_not_wait_thirty_seconds(self):
        job, camera, children = self.make_job(before=0, after=30)
        deadline = time.monotonic()+5
        while job.phase != '曝光后录像' and time.monotonic()<deadline:
            time.sleep(.01)
        self.assertEqual(job.phase, '曝光后录像')
        job.terminate()
        self.assertEqual(job.wait(timeout=10), -15, job.error)
        self.assertTrue(self.history.get(self.identity)['video']['partial'])

    def test_encode_failure_is_reported_and_camera_released(self):
        with patch.object(FrameRecorder, 'encode', side_effect=RuntimeError('encoder unavailable')):
            job, camera, children = self.make_job()
            self.assertEqual(job.wait(timeout=10), 1)
            self.assertIn('encoder unavailable', job.error)
        self.assertTrue(camera.released)

    def test_video_is_removed_with_history(self):
        job, _, _ = self.make_job()
        self.assertEqual(job.wait(timeout=15), 0, job.error)
        self.history.finish('completed')
        self.history.delete(self.identity)
        with self.assertRaises(FileNotFoundError):
            self.history.get(self.identity, 'video')


if __name__ == '__main__':
    unittest.main()
