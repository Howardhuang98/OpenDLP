"""Only synthetic images, fake hardware, and loopback HTTP."""
import base64
import io
import json
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import MagicMock, patch
from PIL import Image

from camera_session import CameraSession, observation_options
from camera_process import CameraProcess, check_camera_peak, resources
from camera_worker import Camera, thumbnail, manual_controls, worker_peak_kib
from camera_geometry import board, corrected, fit, locate, rehearsal, rigid, simulated_frame, DESIGN
from simulate_control import make_server
from simulated_camera import SimulatedCamera

SESSION, CAPTURE = '/api/camera/session', '/api/camera/capture'


class CameraMemoryTests(unittest.TestCase):
    def test_resource_errors_identify_each_limit_without_lowering_thresholds(self):
        for available, temp, warm, fragments in (
                (159, 45, False, ('159 MiB', '160 MiB')),
                (111, 45, True, ('111 MiB', '112 MiB')),
                (200, 75, False, ('75.0°C', '75°C')),
                (100, 80, False, ('100 MiB', '160 MiB', '80.0°C'))):
            with self.subTest(available=available, temp=temp, warm=warm):
                with (patch('camera_process.Path.read_text', side_effect=[
                        f'MemAvailable: {available*1024} kB\n', str(temp*1000)]),
                      patch('camera_process.subprocess.check_output') as throttle):
                    with self.assertRaises(RuntimeError) as error:
                        resources(warm)
                    for fragment in fragments:
                        self.assertIn(fragment, str(error.exception))
                    if temp < 75:
                        self.assertNotIn('温度', str(error.exception))
                    if available >= 160:
                        self.assertNotIn('内存', str(error.exception))
                    throttle.assert_not_called()
        for available, warm in ((160, False), (112, True)):
            with (patch('camera_process.Path.read_text', side_effect=[
                    f'MemAvailable: {available*1024} kB\n', '74000']),
                  patch('camera_process.subprocess.check_output', return_value='throttled=0x0')):
                self.assertEqual(resources(warm), (available, 74))

    def test_worker_uses_current_address_space_peak(self):
        with patch('builtins.open', return_value=io.StringIO(
                'VmPeak: 600000 kB\nVmHWM:\t 26940 kB\nVmRSS: 23040 kB\n')):
            self.assertEqual(worker_peak_kib(), 26940)
        for status in ('VmRSS: 50 kB', 'VmHWM: 0 kB', 'VmHWM: 80 MB', 'VmHWM: ? kB'):
            with patch('builtins.open', return_value=io.StringIO(status)):
                with self.assertRaisesRegex(ValueError, '内存峰值'):
                    worker_peak_kib()

    @unittest.skipIf(sys.platform == 'win32', 'POSIX pipe select is unavailable on Windows')
    def test_rejected_header_unblocks_real_pipe_without_killing_writer(self):
        worker = CameraProcess()
        script = """
import sys
sys.stdin.readline()
print('{"peak_kib":131073}', flush=True)
try:
    sys.stdout.buffer.write(bytes(1280*1024))
except BrokenPipeError:
    pass
"""
        with subprocess.Popen([sys.executable, '-u', '-c', script], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, bufsize=0) as child:
            worker.child = child
            with patch('camera_process.resources', return_value=(220, 50)):
                with self.assertRaisesRegex(RuntimeError, '131073 KiB.*128 MiB'):
                    worker.capture(dict(purpose='vision_dark'))
            self.assertEqual(child.poll(), 0)
            self.assertIsNone(worker.child)
            worker.release()

    def test_cleanup_timeout_preserves_capture_error_and_reaps_child(self):
        worker = CameraProcess()
        child = worker.child = MagicMock()
        child.wait.side_effect = [subprocess.TimeoutExpired('worker', 3), -9]
        with patch('camera_process.resources', side_effect=RuntimeError('温度过高')):
            with self.assertRaisesRegex(RuntimeError, '温度过高.*释放异常'):
                worker.capture(dict(purpose='vision_dark'))
        child.kill.assert_called_once()
        self.assertIsNone(worker.child)

    def test_vision_binary_keeps_newlines_and_rechecks_the_window(self):
        raw = bytes(range(256))*5120
        for end, truncated in ((True, False), (False, False), (True, True)):
            worker = CameraProcess()
            worker.child = MagicMock()
            worker.child.poll.return_value = None
            worker.child.stdin.write.side_effect = len
            stream = io.BytesIO(b'{"peak_kib":50000,"device":"test"}\n'+(raw[:-1] if truncated else raw))
            guard = MagicMock(side_effect=[True, end])
            with (patch('camera_process.resources',return_value=(200,55)),
                  patch('camera_process.select.select',return_value=([1],[],[])),
                  patch('camera_process.os.read',side_effect=lambda fd,n:stream.read(n))):
                if truncated:
                    with self.assertRaises(RuntimeError):
                        worker.capture(dict(purpose='vision_frame'),guard)
                else:
                    result = worker.capture(dict(purpose='vision_frame'),guard)
                    if end:
                        self.assertEqual(result['frame'].tobytes(), raw)
                    else:
                        self.assertIsNone(result)
                    self.assertEqual(guard.call_count,2)
                self.assertIsNone(worker.child)

    def test_worker_focus_has_no_extra_cooldown_and_uv_stays_slow(self):
        worker = CameraProcess()
        worker.child = MagicMock()
        worker.child.poll.return_value = None
        worker.child.stdin.write.side_effect = len
        request = dict(purpose='preview',fps=10,share=True)
        with (patch('camera_process.resources',return_value=(200,55)) as resources,
              patch('camera_process.select.select',return_value=([1],[],[])),
              patch('camera_process.os.read',return_value=b'{"peak_kib":12345}\n'),
              patch('camera_process.time.monotonic',return_value=1) as clock):
            self.assertEqual(worker.capture(request)['interval_ms'],100)
            clock.return_value=1.1
            self.assertEqual(worker.capture(request)['interval_ms'],100)
            resources.return_value=(200,70)
            clock.return_value=1.2
            self.assertEqual(worker.capture(request)['interval_ms'],1000)
            resources.return_value=(200,55)
            clock.return_value=3
            self.assertEqual(worker.capture(dict(request,fps=2),guard=lambda:True)['interval_ms'],500)
            self.assertGreater(worker.next_frame,3.4)

    def test_peak_threshold_in_kib(self):
        for peak in (65537, 98304, 131072):
            check_camera_peak(peak)
        with self.assertRaisesRegex(RuntimeError, '131073 KiB.*128 MiB'):
            check_camera_peak(131073)


class Geometry(unittest.TestCase):
    def test_two_distinct_targets_and_pose(self):
        r = rehearsal()
        self.assertTrue(r['scale']['passed'])
        self.assertLess(r['independent_mm'],0.1)
        for key,expected in [('dx',1.2), ('dy',-0.6), ('angle',1.5)]:
            self.assertAlmostEqual(r['pose'][key],expected,delta=0.05)

    def test_reject_bad_images(self):
        for image in [Image.new('L',(1280,1024)), simulated_frame('markers').rotate(180),
                      simulated_frame('markers').transpose(Image.Transpose.FLIP_LEFT_RIGHT)]:
            with self.assertRaises(ValueError):
                locate(image,'markers')
        occluded = simulated_frame('board')
        occluded.paste(225,(600,470,680,550))
        with self.assertRaises(ValueError):
            locate(occluded,'board')

    def test_invalid_correspondence(self):
        with self.assertRaises(ValueError):
            fit([(0,0)]*4, DESIGN)
        with self.assertRaises(ValueError):
            fit(DESIGN, [(-x,y) for x,y in DESIGN])
        with self.assertRaises(ValueError):
            rigid(DESIGN,[*DESIGN[:3],(36,20)],0.1)
        with self.assertRaises(ValueError):
            board(DESIGN,10,10)

    def test_inverse_warp_and_clipping(self):
        image = Image.new('L',(2560,1440))
        image.putpixel((10,10),255)
        hp = [[0.1,0,0],[0,0.1,0],[0,0,1]]
        pose = dict(dx=1.2,dy=-0.5,angle=0)
        self.assertEqual(corrected(image,hp,pose).getbbox(),(22,5,23,6))
        image.putpixel((2559,1439),255)
        with self.assertRaises(ValueError):
            corrected(image,hp,pose)

    def test_preview_size(self):
        jpeg = base64.b64decode(thumbnail(simulated_frame('board')))
        self.assertLessEqual(len(jpeg),65536)
        self.assertEqual(Image.open(io.BytesIO(jpeg)).size,(640,512))

    def test_restore_on_usb_failure(self):
        obj = Camera.__new__(Camera)
        obj.cam = MagicMock()
        obj.arv = MagicMock()
        mode = obj.arv.AcquisitionMode.SINGLE_FRAME
        obj.cam.get_acquisition_mode.side_effect = ['prior',mode,'prior']
        obj.cam.get_string.return_value = 'Off'
        obj.cam.acquisition.return_value = None
        with self.assertRaisesRegex(ValueError,'USB'):
            obj.capture()
        obj.cam.stop_acquisition.assert_called_once()
        obj.cam.set_acquisition_mode.assert_called_with('prior')


class ManualControls(unittest.TestCase):
    def setUp(self):
        self.cam = MagicMock()
        self.cam.get_string.side_effect = lambda k: 'Timed' if k=='ExposureMode' else 'Off'
        self.state = dict(exposure=5000, gain=0, limit=True)
        self.cam.get_boolean.side_effect = lambda k: self.state['limit']
        self.cam.set_boolean.side_effect = lambda k, v: self.state.update(limit=v)
        self.cam.get_exposure_time.side_effect = lambda: self.state['exposure']
        self.cam.set_exposure_time.side_effect = lambda v: self.state.update(exposure=v)
        self.cam.get_exposure_time_bounds.return_value = (9, 9998663)
        self.cam.get_gain.side_effect = lambda: self.state['gain']
        self.cam.set_gain.side_effect = lambda v: self.state.update(gain=v)
        self.cam.get_gain_bounds.return_value = (0,16.37)
        self.manual = dict(exposure_ms=50, gain_db=6)

    def test_no_manual_no_writes(self):
        with manual_controls(self.cam,None):
            pass
        self.assertEqual(self.cam.mock_calls,[])

    def test_restore_after_success_or_timeout(self):
        for timeout in (False,True):
            original = dict(self.state)
            try:
                with manual_controls(self.cam,self.manual):
                    self.assertEqual(self.state,dict(exposure=50000,gain=6,limit=False))
                    if timeout:
                        raise TimeoutError()
            except TimeoutError:
                self.assertTrue(timeout)
            self.assertEqual(self.state,original)

    def test_unsupported_or_automatic_mode(self):
        original = dict(self.state)
        self.cam.get_exposure_time_bounds.return_value = (9,10000)
        with self.assertRaisesRegex(ValueError,'范围'):
            with manual_controls(self.cam,self.manual):
                self.fail()
        self.assertEqual(self.state,original)
        self.cam.get_string.side_effect = lambda k:'Continuous'
        with self.assertRaisesRegex(ValueError,'自动'):
            with manual_controls(self.cam,self.manual):
                self.fail()
        self.assertEqual(self.state,original)

    def test_partial_failure_restores_unchanged_rate_setting(self):
        self.state['limit'] = False
        original = dict(self.state)
        self.cam.set_gain.side_effect = [RuntimeError('write failed'),None]
        with self.assertRaisesRegex(RuntimeError,'write failed'):
            with manual_controls(self.cam,self.manual):
                self.fail()
        self.assertEqual(self.state,original)
        self.cam.set_boolean.assert_not_called()


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.camera = CameraSession(threading.Lock(),SimulatedCamera(),lambda:self.now)
        self.open = dict(action='open',confirm=True)
        self.owner = self.send(SESSION, self.open)['session']

    def send(self,path,data):
        return self.camera.dispatch(path,data,lambda:False)

    def shot(self,purpose,**kw):
        return self.send(CAPTURE,dict(session=self.owner,purpose=purpose,**kw))

    def test_manual_bounds_and_simulation(self):
        for bad in [None, {}, dict(exposure_ms=5,gain_db=True),dict(exposure_ms=0,gain_db=1),
                    dict(exposure_ms=float('nan'),gain_db=0),dict(exposure_ms=0.01,gain_db=17),
                    dict(exposure_ms=501,gain_db=0)]:
            with self.assertRaises(ValueError):
                self.shot('snapshot',manual=bad)
        manual = dict(exposure_ms=500,gain_db=16)
        result = self.shot('snapshot',manual=manual)
        self.assertEqual(result['camera_settings'],manual)
        self.assertNotIn('jpeg',result)

    def test_manual_board_has_independent_checks_and_exposes_matrix(self):
        points = locate(simulated_frame('board'), 'board')
        report = self.shot('board', dx=25, dy=14, points=points)
        self.assertEqual(report['points'], points)
        self.assertEqual(len(report['matrix']), 3)
        self.assertLess(report['check_mm'], .1)
        self.now += 1
        for bad in (points[:-1], [[1, 1]]*25, [[-1, 0]]+points[1:]):
            with self.assertRaises(ValueError):
                self.shot('board', dx=25, dy=14, points=bad)

    def test_camera_change_invalidates_plane(self):
        self.shot('board',dx=25,dy=14)
        self.now += 1
        with self.assertRaisesRegex(ValueError,'标定板'):
            self.shot('markers',width=72,height=36,tolerance=0.15,manual=dict(exposure_ms=20,gain_db=0))

    def test_consent_and_timeout(self):
        with self.assertRaises(RuntimeError):
            self.send(SESSION,self.open)
        self.assertNotIn('jpeg', self.shot('preview',share=True))
        with self.assertRaises(RuntimeError):
            self.shot('preview')
        for self.now in [10,20]:
            self.shot('preview')
        self.now = 30
        with self.assertRaisesRegex(RuntimeError,'30'):
            self.shot('preview')
        self.now = 40
        with self.assertRaises(PermissionError):
            self.shot('snapshot')

    def test_no_stale_responses_on_stop(self):
        def interrupt(req):
            with self.camera.lock:
                with self.assertRaises(RuntimeError):
                    self.camera.before_task()
            return dict(jpeg='stale')
        self.camera.worker.capture = interrupt
        with self.assertRaisesRegex(RuntimeError,'取消'):
            self.shot('snapshot')
        self.assertFalse(self.camera.inflight)
        self.assertIsNone(self.camera.owner)

    def test_lease_bound_to_opening_client(self):
        for path,data in [(SESSION,dict(action='renew')), (SESSION,dict(action='close')),
                          (CAPTURE,dict(purpose='snapshot'))]:
            with self.assertRaises(PermissionError):
                self.camera.dispatch(path,dict(data,session=self.owner),lambda:False,peer='192.168.0.22')
        self.assertEqual(self.camera.owner,self.owner)

    def test_low_default_and_selectable_focus_rate(self):
        for rate in (0.5,1,2,5,8,10):
            self.now += 3
            params = {} if rate==0.5 else dict(fps=rate)
            result = self.shot('preview', **params)
            self.assertEqual(result['interval_ms'],1000/rate)
            self.now += 1/rate-0.01
            with self.assertRaises(RuntimeError):
                self.shot('preview', **params)

    def test_focus_rate_does_not_raise_uv_limit(self):
        for rate in (5,8,10):
            with self.assertRaisesRegex(ValueError,'FPS'):
                observation_options(dict(expected_image_sha256='checked',observe=dict(share=True,fps=rate)))
        for rate in (True,11,0,'10'):
            with self.assertRaisesRegex(ValueError,'FPS'):
                self.shot('preview',fps=rate)

    def test_preview_wait_excludes_elapsed_time_and_respects_thermal_limit(self):
        def frame(request):
            self.now += duration
            return dict(interval_ms=limit)
        self.camera.worker.capture = frame
        duration,limit = 0.075,100
        self.assertAlmostEqual(self.shot('preview',fps=10)['wait_ms'],25,delta=1)
        self.now = 0.1
        duration = 0.14
        self.assertEqual(self.shot('preview',fps=10)['wait_ms'],0)
        limit = 1000
        self.assertAlmostEqual(self.shot('preview',fps=10)['wait_ms'],860,delta=1)
        self.now += 0.6
        with self.assertRaisesRegex(RuntimeError,'过快'):
            self.shot('preview',fps=10)

    def test_end_during_camera_open_prevents_trigger(self):
        self.camera.before_task()
        phase = ['active']
        key = self.camera.bind_observer(dict(fps=0.5),'peer',lambda:phase[0])
        def slow_open(options,guard):
            phase[0]='ended'
            self.assertFalse(guard())
            return None
        self.camera.worker.capture = slow_open
        with self.assertRaises(PermissionError):
            self.camera.observe(dict(observer=key),'other')
        self.assertEqual(self.camera.observe(dict(observer=key),'peer'),dict(ended=True))
        self.assertFalse(self.camera.inflight)

    def test_plane_and_markers(self):
        with self.assertRaises(ValueError):
            self.shot('markers',width=72,height=36,tolerance=0.15)
        report = self.shot('board',dx=25,dy=14)
        self.assertNotIn('plane',report)
        self.now = 1
        r = self.shot('markers',width=72,height=36,tolerance=0.15)
        self.assertLess(r['pose']['check_mm'],0.15)
        self.now = 2
        with self.assertRaises(ValueError):
            self.shot('markers',width=71,height=36,tolerance=0.15)

    def test_hardware_exposure_blocked_while_releasing(self):
        self.camera.worker.running = lambda:True
        with self.assertRaises(RuntimeError):
            self.camera.before_task()
        self.assertIsNone(self.camera.owner)


class HttpCamera(unittest.TestCase):
    def test_loopback_opt_in_and_mutual_exclusion(self):
        server = make_server(0)
        self.addCleanup(server.server_close)
        t = threading.Thread(target=server.serve_forever,daemon=True)
        t.start()
        self.addCleanup(server.shutdown)
        def post(path,body,host='localhost',token=True):
            headers={'Host':host}
            if token:
                headers['X-Control-Token'] = server.simulation.token
            req=urllib.request.Request('http://127.0.0.1:%s%s'%(server.server_port,path),
                                       data=json.dumps(body).encode(), headers=headers)
            with urllib.request.urlopen(req,timeout=5) as response:
                self.assertEqual(response.headers['Cache-Control'],'no-store')
                return json.load(response)
        options = dict(action='open',share=True,confirm=True)
        for extra in (dict(token=False),dict(host='untrusted.example')):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                post(SESSION,options,**extra)
            self.assertEqual(ctx.exception.code,403)
        sid = post(SESSION,options)['session']
        shot = dict(session=sid,purpose='snapshot')
        self.assertIn('jpeg',post(CAPTURE,shot))
        self.assertTrue(post('/api/camera/demo',dict(session=sid))['scale']['passed'])
        self.assertFalse(server.simulation.active)
        self.assertTrue(post('/api/diagnose',{})['active'])
        with self.assertRaises(urllib.error.HTTPError):
            post(CAPTURE,shot)
        with self.assertRaises(urllib.error.HTTPError):
            post(SESSION,options)
