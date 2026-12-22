"""Exercise HTTP diagnostics with a fake worker and isolated runtime files."""
import importlib.util
import json
import hashlib
import io
import os
import shutil
import ssl
import subprocess
import sys
from types import ModuleType
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import MagicMock, Mock, patch
from PIL import Image
from exposure_recording import SimulatedProjection, FrameRecorder


class DiagnosticTests(unittest.TestCase):
    def test_single_exposure_limit_with_fake_worker(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/start', {'seconds': 600.1})
        self.assertEqual(error.exception.code, 400)
        self.popen.assert_not_called()
        result = self.request('/api/start', {'seconds': 600})
        self.assertEqual(result['seconds'], 600)
        self.assertEqual(json.loads((self.web.DATA/'job.json').read_text())['frames'], 36000)

    def test_matrix_hardware_endpoint_reserves_and_archives_pwm_group(self):
        from test_exposure_matrix import options
        payload = options()
        payload['matrix'].update(rows=1, columns=2, first=.1, step=.1)
        preview = self.request('/api/matrix/preview', payload)
        self.popen.assert_not_called()
        payload.update(confirm=True, expected_plan_hash=preview['plan']['hash'])
        self.popen.side_effect = lambda *a, **kw: SimulatedProjection(.1, prepare=.1, cleanup=0)
        result = self.request('/api/matrix/start', payload)
        self.assertTrue(result['active'])
        for endpoint in ('/api/start', '/api/matrix/start', '/api/diagnose', '/api/network/scan', '/api/ota/check'):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(endpoint, {})
            self.assertEqual(error.exception.code, 409)
        self.web.process.wait(timeout=5)
        state = self.request('/api/status')
        self.assertFalse(state['active'])
        self.assertEqual(state['matrix']['completed'], 2)
        self.assertEqual(self.popen.call_count, 1)
        records = self.web.history.list()['records']
        self.assertEqual(len(records), 1)
        config = json.loads((self.web.DATA/'job.json').read_text())
        self.assertEqual(config['matrix']['group']['cells'], [1,2])
        self.assertEqual(config['frames'],12)
        self.assertEqual(Path(config['matrix_progress']), self.web.DATA/'matrix-progress.json')
        for r in records:
            self.assertEqual(self.web.history.get(r['id'])['state'], 'completed')

    def test_matrix_rejects_changed_preview_ota_and_missing_token(self):
        from test_exposure_matrix import options
        payload = options()
        shown = self.request('/api/matrix/preview', payload)
        payload.update(confirm=True, expected_plan_hash=shown['plan']['hash'])
        payload['matrix']['step'] = 1
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/matrix/start', payload)
        self.assertEqual(error.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/matrix/start', payload, token=False)
        self.assertEqual(error.exception.code, 403)
        with patch.object(self.web.ota, 'status', return_value={'busy':True}):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request('/api/matrix/start', payload)
            self.assertEqual(error.exception.code, 409)
        self.popen.assert_not_called()

    def test_recording_reserves_task_through_save_and_video_requires_token(self):
        self.web.settings.data['defaults'].update(record_before=.2, record_after=.4)
        self.web.camera.worker.capture = Mock(side_effect=lambda *a, **kw: {'frame': Image.new('L', (1280, 1024), 80)})
        self.web.camera.worker.release = Mock()
        child = []
        def spawn(*args, **kwargs):
            if 'exposure_worker.py' not in str(args[0]):
                raise AssertionError(f'Unexpected subprocess: {args[0]}')
            child.append(SimulatedProjection(.1, prepare=0, cleanup=0))
            return child[0]
        self.popen.side_effect = spawn
        payload = dict(source='test', seconds=.1, record={'enabled':True})
        _, meta = self.web.render_image(payload)
        payload['expected_image_sha256'] = meta['sha256']
        with patch.object(FrameRecorder, 'encode', return_value=(b'fixture mp4', {'format':'MP4'})):
            self.assertTrue(self.request('/api/start', payload)['active'])
            identity = self.web.history.active_id
            self.assertFalse(child)  # Camera/pre-roll precedes DLP launch.
            for endpoint, body in [('/api/start', payload), ('/api/diagnose', {}),
                                   ('/api/network/scan', {}), ('/api/ota/check', {}),
                                   ('/api/camera/session', {'action':'open','confirm':True,'share':True})]:
                with self.subTest(endpoint=endpoint), self.assertRaises(urllib.error.HTTPError) as error:
                    self.request(endpoint, body)
                self.assertEqual(error.exception.code, 409)
            self.web.process.wait(timeout=10)
            self.assertFalse(self.request('/api/status')['active'])
        record = self.request('/api/history/'+identity)
        self.assertEqual(record['state'], 'completed', record['error'])
        self.assertEqual(record['config']['record']['before'], .2)
        self.assertEqual(record['video']['format'], 'MP4')
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/history/'+identity+'/video', token=False)
        self.assertEqual(error.exception.code, 403)
        self.assertEqual(self.request('/api/history/'+identity+'/video'), b'fixture mp4')

    def setUp(self):
        spec = importlib.util.spec_from_file_location('web_under_test', Path(__file__).with_name('web_control.py'))
        self.web = importlib.util.module_from_spec(spec)
        # Only __main__ uses the POSIX process lock. HTTP tests do not run it;
        # an empty module keeps Windows tests isolated without mocking a lock.
        with patch.dict(sys.modules, {'fcntl': ModuleType('fcntl')} if sys.platform == 'win32' else {}):
            spec.loader.exec_module(self.web)
        self.folder = tempfile.TemporaryDirectory()
        self.web.DATA = Path(self.folder.name)
        self.web.settings = self.web.Settings(self.web.DATA/'settings.json')
        self.web.network = self.web.SavedWifi(enabled=False)
        self.web.ota = self.web.Updater(self.web.DATA, state_dir=self.web.DATA/'ota-state')
        self.worker = MagicMock()
        self.worker.poll.return_value = None
        self.spawn = patch.object(self.web.subprocess, 'Popen', return_value=self.worker)
        self.popen = self.spawn.start()
        self.server = self.web.make_http_server(port=0, host='127.0.0.1')
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        if self.web.logfile:
            self.web.logfile.close()
        if self.web.history:
            self.web.history.close()
        self.spawn.stop()
        self.folder.cleanup()

    def request(self, path, payload=None, token=True, host=None):
        headers = {'X-Control-Token': self.web.TOKEN} if token else {}
        if host:
            headers['Host'] = host
        req = urllib.request.Request(f'http://127.0.0.1:{self.server.server_port}{path}',
                                     data=json.dumps(payload).encode() if payload is not None else None,
                                     headers=headers)
        with urllib.request.urlopen(req) as response:
            self.response_headers = response.headers
            data = response.read()
            return json.loads(data) if 'application/json' in response.headers['Content-Type'] else data

    def test_camera_lan_requires_private_network_and_matching_host(self):
        access = self.web.camera_access
        request = MagicMock()
        request.client_address = ('192.168.0.21', 45782)
        request.connection.getsockname.return_value = ('192.168.0.8', 80)
        request.headers = {'Host':'192.168.0.8', 'Origin':'http://192.168.0.8'}
        request.credentials_encrypted.return_value = False
        config = self.web.DATA/'camera-lan.txt'
        with self.assertRaises(PermissionError):
            access(request)
        for setting in ('bad', '0.0.0.0/0','192.168.1.0/24'):
            config.write_text(setting)
            with self.assertRaises(PermissionError):
                access(request)
        config.write_text('192.168.0.0/24')
        self.assertEqual(access(request),'lan')
        request.headers = {'Host':'192.168.0.8','Origin':'http://another.invalid'}
        with self.assertRaises(PermissionError):
            access(request)
        request.headers = {'Host':'unrelated.invalid'}
        with self.assertRaises(PermissionError):
            access(request)
        with patch.object(self.web.socket,'gethostname',return_value='opendlp'):
            request.headers = {'Host':'opendlp.local'}
            self.assertEqual(access(request),'lan')
            request.connection.getsockname.return_value = ('192.168.50.1', 80)
            with self.assertRaises(PermissionError):
                access(request)
        request.headers = {'Host':'192.168.0.8', 'X-Forwarded-For':'192.168.0.21'}
        request.connection.getsockname.return_value = ('192.168.0.8', 80)
        request.client_address = ('192.168.50.2', 45782)
        with self.assertRaises(PermissionError):
            access(request)
        self.assertEqual(self.request('/api/camera/status')['access'],'local')
        self.popen.assert_not_called()

    @unittest.skipIf(sys.platform == 'win32','Pi uses POSIX pipes')
    def test_observation_never_holds_stop_lock_and_discards_late_image(self):
        done, reading, release = threading.Event(), threading.Event(), threading.Event()
        self.worker.wait.side_effect = lambda: done.wait(5)
        writers = []
        def spawn(command, **kwargs):
            writers.append(os.dup(kwargs['pass_fds'][0]))
            return self.worker
        self.popen.side_effect = spawn
        payload = dict(source='test',seconds=10)
        self.request('/api/preview',payload)
        payload['expected_image_sha256'] = json.loads(self.response_headers['X-Image-Meta'])['sha256']
        payload['observe'] = dict(share=True, fps=1)
        start = self.request('/api/start',payload)
        data = dict(observer=start['observer'])
        self.assertNotIn(start['observer'],(self.web.DATA/'job.json').read_text())
        self.assertNotIn('observer',self.request('/api/status'))
        url = '/api/camera/observe'
        results = []
        def delayed(request,guard):
            self.assertTrue(guard())
            reading.set()
            release.wait(3)
            self.assertFalse(guard())
            return dict(jpeg='late')
        try:
            with patch.object(self.web.camera.worker,'capture',side_effect=delayed) as capture:
                self.assertIn('wait_ms',self.request(url,data))
                capture.assert_not_called()
                os.write(writers[0],b'H')
                thread = threading.Thread(target=lambda:results.append(self.request(url,data)))
                thread.start()
                self.assertTrue(reading.wait(2))
                self.request('/api/stop',{})
                self.worker.terminate.assert_called_once()
                release.set()
                thread.join(2)
                self.assertEqual(results,[dict(ended=True)])
        finally:
            release.set()
            done.set()
            os.close(writers[0])

    def test_editor_preview_matches_saved_exposure_image(self):
        payload = {'source': 'checkerboard', 'editor': {'scale': 40, 'rotation': 25, 'x': 10, 'invert': True}}
        png = self.request('/api/preview', payload)
        meta = json.loads(self.response_headers['X-Image-Meta'])
        payload['expected_image_sha256'] = meta['sha256']
        self.request('/api/start', payload)
        with Image.open(io.BytesIO(png)) as preview, Image.open(self.web.DATA/'pattern.png') as saved:
            self.assertEqual(preview.tobytes(), saved.tobytes())
            self.assertEqual(hashlib.sha256(saved.tobytes()).hexdigest(), meta['sha256'])
        job = json.loads((self.web.DATA/'job.json').read_text())
        self.assertEqual(job['image_meta'], meta)
        self.popen.assert_called_once()

    def test_vision_capture_requires_same_live_window_and_never_retries(self):
        cam = MagicMock()
        target = Image.new('L',(2560,1440))
        dark = dict(device='serial',frame='dark',camera_settings={})
        window = MagicMock()
        self.worker.wait.return_value = 0
        def launch(*args):
            self.web.process = self.worker
            return self.worker,window
        def read(request,guard):
            self.assertTrue(guard())
            if request['purpose']=='vision_dark':
                return dark
            return dict(dark,frame='lit') if guard() else None
        cam.capture.side_effect = read
        for late in (False,True):
            self.web.process = None
            window.phase.side_effect = ['active','active','active','ended' if late else 'active']
            with (patch.object(self.web.camera,'worker',cam),patch.object(self.web,'launch',side_effect=launch) as start):
                args = (target,{},('codes',1,50,None),lambda:True)
                if late:
                    with self.assertRaisesRegex(RuntimeError,'投影窗口'):
                        self.web.vision_acquire(*args)
                else:
                    self.assertEqual(self.web.vision_acquire(*args),('lit','serial','dark'))
                start.assert_called_once()
        self.popen.assert_not_called()

    def test_vision_stop_cannot_stop_an_unrelated_job(self):
        lease = self.request('/api/camera/session', dict(action='open', confirm=True, share=True))
        self.web.process = self.worker
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request('/api/stop', dict(vision_session='not-this-session'))
        self.assertEqual(caught.exception.code, 403)
        self.worker.terminate.assert_not_called()
        self.request('/api/stop', dict(vision_session=lease['session']))
        self.worker.terminate.assert_called_once()
        self.assertIsNone(self.web.camera.owner)

    def test_exposure_history_states_deletion_and_auth(self):
        for path in ('/api/machine', '/api/history'):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(path, token=False)
            self.assertEqual(error.exception.code, 403)
        self.request('/api/start', dict(source='test', seconds=2, pwm=15))
        record = self.request('/api/history')['records'][0]
        identity = record['id']
        self.assertEqual(record['state'], 'running')
        self.assertEqual(self.request('/api/history/'+identity+'/image'), (self.web.DATA/'pattern.png').read_bytes())
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/history/delete', dict(id=identity, confirm=True))
        self.assertEqual(error.exception.code, 409)
        self.worker.poll.return_value = 0
        self.assertEqual(self.request('/api/history/'+identity)['state'], 'completed')
        self.assertEqual(self.request('/api/history/'+identity)['config']['pwm'], 15)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/history/delete', dict(id=identity, confirm=True), token=False)
        self.assertEqual(error.exception.code, 403)
        self.request('/api/history/delete', dict(id=identity, confirm=True))
        self.assertEqual(self.request('/api/history')['records'], [])

    def test_failed_worker_and_spawn_failure_are_recorded(self):
        self.request('/api/start', dict(source='test'))
        self.worker.poll.return_value = 2
        self.assertEqual(self.request('/api/history')['records'][0]['state'], 'failed')
        self.popen.side_effect = OSError('worker missing')
        with self.assertRaises(urllib.error.HTTPError):
            self.request('/api/start', dict(source='test'))
        records = self.request('/api/history')['records']
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]['state'], 'failed')

    def test_archive_failure_prevents_hardware_start(self):
        with patch.object(self.web.ExposureHistory, 'begin', side_effect=self.web.StorageError('disk full')):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request('/api/start', dict(source='test'))
        self.assertEqual(error.exception.code, 400)
        self.popen.assert_not_called()

    def test_worker_completion_is_saved_without_browser_polling(self):
        worker_done, recorded = threading.Event(), threading.Event()
        self.worker.wait.side_effect = lambda: worker_done.wait(3)
        self.request('/api/start', dict(source='test'))
        history = self.web.history
        identity = history.active_id
        original_finish = history.finish
        def finish(*args, **kwargs):
            original_finish(*args, **kwargs)
            recorded.set()
        with patch.object(history, 'finish', side_effect=finish):
            self.worker.poll.return_value = 0
            worker_done.set()
            self.assertTrue(recorded.wait(2))
        self.assertEqual(history.get(identity)['state'], 'completed')

    def test_history_failure_does_not_block_stop_or_status(self):
        self.request('/api/start', dict(source='test'))
        self.worker.poll.return_value = 0
        with patch.object(self.web.history, 'finish', side_effect=self.web.StorageError('disk full')):
            result = self.request('/api/stop', {})
            self.assertFalse(result['active'])
            self.assertIn('disk full', result['history_error'])
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request('/api/diagnose', {})
            self.assertEqual(error.exception.code, 409)
            self.assertEqual(self.popen.call_count, 1)
        self.assertEqual(self.request('/api/history')['records'][0]['state'], 'completed')

    def test_network_addresses_read_only_without_opt_in_and_with_task_guards(self):
        path = '/api/network/addresses'
        addresses = dict(simulation=False, interfaces=dict(wifi=dict(addresses=['10.0.0.8']),
                                                          hotspot=dict(addresses=['192.168.77.1'])))
        self.web.network.access_addresses = MagicMock(return_value=addresses)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request(path, token=False)
        self.assertEqual(error.exception.code, 403)
        self.web.network.access_addresses.assert_not_called()
        self.assertEqual(self.request(path), addresses)
        self.assertFalse(self.web.network.enabled)
        self.web.network.access_addresses.reset_mock()
        self.request('/api/diagnose', {})
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request(path)
        self.assertEqual(error.exception.code, 409)
        self.web.network.access_addresses.assert_not_called()
        self.worker.poll.return_value = 0
        with patch.object(self.web.ota, 'status', return_value=dict(busy=True)):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(path)
        self.assertEqual(error.exception.code, 409)
        self.web.network.access_addresses.assert_not_called()

    def test_ota_token_task_and_maintenance_guards(self):
        for path in ('/api/ota/check', '/api/ota/install'):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(path, {}, token=False)
            self.assertEqual(error.exception.code, 403)
        self.request('/api/diagnose', {})
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/ota/check', {})
        self.assertEqual(error.exception.code, 409)
        self.web.process = None
        self.web.ota.checking = True
        for path in ('/api/start', '/api/diagnose', '/api/settings', '/api/network/scan'):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(path, {})
            self.assertEqual(error.exception.code, 409)
        self.assertFalse(self.request('/api/stop', {})['active'])
        self.assertTrue(self.request('/api/status')['maintenance'])
        self.web.ota.checking = False
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/ota/install', {'confirm': True, 'version': 'v0.2'})
        self.assertEqual(error.exception.code, 403)

    def test_ota_routes_do_not_need_hardware_or_network_when_mocked(self):
        with patch.object(self.web.ota, 'check', return_value={'phase': 'checking'}) as check:
            self.assertEqual(self.request('/api/ota/check', {})['phase'], 'checking')
            check.assert_called_once()
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/ota', token=False)
        self.assertEqual(error.exception.code, 403)
        self.assertFalse(self.request('/api/ota')['enabled'])

    def test_production_http_defaults_to_port_80_on_all_ipv4_interfaces(self):
        with patch.object(self.web, 'ThreadingHTTPServer') as server_type:
            server = self.web.make_http_server()
            server_type.assert_called_once_with(('0.0.0.0', 80), self.web.Handler)
            self.assertTrue(server.daemon_threads)

    def test_http_bind_failure_has_deployment_guidance_and_no_port_fallback(self):
        with patch.object(self.web, 'ThreadingHTTPServer', side_effect=PermissionError('denied')) as server_type:
            with self.assertRaisesRegex(PermissionError, 'authbind'):
                self.web.make_http_server()
            server_type.assert_called_once()
        with patch.object(self.web, 'ThreadingHTTPServer', side_effect=OSError('address in use')) as server_type:
            with self.assertRaisesRegex(OSError, 'address in use'):
                self.web.make_http_server()
            server_type.assert_called_once()

    def test_manual_target_and_record_through_hardware_http_without_hardware(self):
        from test_calibration_workflow import observation
        payload = dict(source='calibration', calibration_stage='verify')
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request('/api/start', payload)
        self.assertEqual(caught.exception.code, 400)
        self.popen.assert_not_called()
        self.request('/api/preview', payload)
        meta = json.loads(self.response_headers['X-Image-Meta'])
        self.assertEqual(meta['calibration_target']['x_px'], 960)
        payload.update(expected_image_sha256=meta['sha256'], seconds=1, pwm=20)
        self.request('/api/start', payload)
        job = json.loads((self.web.DATA/'job.json').read_text())
        self.assertEqual(job['image_meta']['calibration_target']['stage'], 'verify')
        self.worker.poll.return_value = 0
        result = self.request('/api/settings', dict(revision=0, section='calibration', value=observation()))
        self.assertTrue(result['calibration']['verification_report']['passed'])
        bad = observation();bad['workflow']['verification']['x_mm'] = 90
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request('/api/settings', dict(revision=1, section='calibration', value=bad))
        self.assertEqual(caught.exception.code, 400)
        self.assertEqual(self.request('/api/settings')['revision'], 1)

    def test_editor_invalid_or_unpreviewed_job_does_not_spawn(self):
        for payload in ({'source': 'grid', 'editor': {}},
                        {'source': 'grid', 'editor': {'scale': 50}, 'expected_image_sha256': 'old'},
                        {'editor': {'rotation': 'bad'}}, {'editor': {'scale': 400}}, []):
            with self.subTest(payload=payload):
                with self.assertRaises(urllib.error.HTTPError) as error:
                    self.request('/api/start', payload)
                self.assertEqual(error.exception.code, 400)
        self.popen.assert_not_called()
        self.assertFalse((self.web.DATA/'pattern.png').exists())

    def test_diagnostic_result_and_exposure_exclusion(self):
        initial = self.request('/api/status')
        self.assertIsNone(initial['hardware'])
        status = self.request('/api/diagnose', {})
        self.assertTrue(status['active'])
        self.assertEqual(status['task_kind'], 'diagnostic')
        self.assertIn('check_startup.py', self.popen.call_args.args[0][2])
        for path in ('/api/start', '/api/diagnose'):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(path, {})
            self.assertEqual(error.exception.code, 409)
        result = dict(ok=True, checks={'I2C': '通过'}, startup_seconds=4.2)
        (self.web.DATA/'diagnostic.json').write_text(json.dumps(result))
        self.worker.poll.return_value = 0
        self.assertEqual(self.request('/api/status')['hardware'], result)
        self.request('/api/start', {'seconds': 1, 'pwm': 100})
        self.assertIsNone(self.request('/api/status')['hardware'])

    def test_missing_result_is_failure(self):
        self.request('/api/diagnose', {})
        self.worker.poll.return_value = -9
        result = self.request('/api/status')['hardware']
        self.assertFalse(result['ok'])
        self.assertTrue(result['error'])

    def test_stop_diagnostic(self):
        self.request('/api/diagnose', {})
        self.request('/api/stop', {})
        self.worker.terminate.assert_called_once()

    def test_reject_missing_token(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/diagnose', {}, token=False)
        self.assertEqual(error.exception.code, 403)
        self.popen.assert_not_called()

    def test_settings_and_network_guards(self):
        value = dict(seconds=15, pwm=80, auto_preview=True, show_grid=False, poll_ms=1500)
        payload = dict(revision=0, section='defaults', value=value)
        for path, body in [('/api/settings', payload), ('/api/network', None),
                           ('/api/network/connect', {'uuid': 'test', 'confirm': True})]:
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(path, body, token=False)
            self.assertEqual(error.exception.code, 403)
        self.assertEqual(self.request('/api/settings', payload)['defaults'], dict(value, record_before=5, record_after=5))
        self.assertTrue((self.web.DATA/'settings.json').exists())
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/settings', payload)
        self.assertEqual(error.exception.code, 409)
        with patch.object(self.web.network, 'runner') as runner:
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request('/api/network/connect', {'uuid': 'test', 'confirm': True})
            self.assertEqual(error.exception.code, 403)
            runner.assert_not_called()
        self.request('/api/diagnose', {})
        with patch.object(self.web.network, 'status') as network_status:
            for path, body in [('/api/settings', dict(payload, revision=1)),
                               ('/api/network', None), ('/api/network/connect', {})]:
                with self.assertRaises(urllib.error.HTTPError) as error:
                    self.request(path, body)
                self.assertEqual(error.exception.code, 409)
            network_status.assert_not_called()
        self.assertEqual(self.request('/api/settings')['revision'], 1)

    def test_http_add_wifi_requires_token_optin_and_idle_not_tls(self):
        payload = dict(ssid='Test WiFi', password='DemoOnly123!', security='wpa-psk',
                       hidden=False, autoconnect=True, confirm=True)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/network/add', payload, token=False, host='192.168.50.1:80')
        self.assertEqual(error.exception.code, 403)
        provisioner = MagicMock(return_value={'submitted': True, 'simulation': False})
        self.web.network.provisioner = provisioner
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/network/add', payload, host='192.168.50.1:80')
        self.assertEqual(error.exception.code, 403)
        self.web.network.enabled = True
        provisioner.assert_not_called()
        response = self.request('/api/network/add', payload, host='192.168.50.1:80')
        self.assertTrue(response['submitted'])
        self.assertNotIn(payload['password'], json.dumps(response))
        provisioner.assert_called_once_with(payload)
        self.request('/api/diagnose', {})
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/network/add', payload, host='192.168.50.1:80')
        self.assertEqual(error.exception.code, 409)
        provisioner.assert_called_once()

    def test_credential_transport_ignores_proxy_headers(self):
        handler = object.__new__(self.web.Handler)
        handler.connection = object()
        handler.headers = {'Host': 'raspberrypi.local', 'X-Forwarded-Proto': 'https'}
        handler.client_address = ('192.168.50.2', 1234)
        self.assertFalse(handler.credentials_encrypted())
        state = handler.network_status(dict(can_add=True, message='Enabled'))
        self.assertTrue(state['can_add'])
        self.assertFalse(state['credential_transport'])
        self.assertFalse(handler.network_status(dict(can_add=False, message='Disabled'))['can_add'])
        handler.client_address = ('127.0.0.1', 1234)
        self.assertFalse(handler.credentials_encrypted())
        handler.headers['Host'] = '127.0.0.1:9080'
        self.assertFalse(handler.credentials_encrypted())
        handler.connection = MagicMock(spec=self.web.ssl.SSLSocket)
        handler.client_address = ('192.168.50.2', 1234)
        self.assertTrue(handler.credentials_encrypted())

    def test_http_network_status_exposes_transport_without_disabling_form(self):
        self.web.network.status = MagicMock(return_value=dict(can_add=True, message='Enabled', profiles=[]))
        state = self.request('/api/network', host='192.168.50.1:80')
        self.assertTrue(state['can_add'])
        self.assertFalse(state['credential_transport'])
        # Decorating a response must not mutate the provider's cached data.
        self.assertNotIn('credential_transport', self.web.network.status.return_value)

    def test_network_configure_scan_and_pending_exposure_guard(self):
        payload = dict(kind='wifi', enabled=False, revision=0, confirm=True)
        for path, body in [('/api/network/configure', payload), ('/api/network/scan', {})]:
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(path, body, token=False)
            self.assertEqual(error.exception.code, 403)
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(path, body)
            self.assertEqual(error.exception.code, 403)
        self.web.network.enabled = True
        self.web.network.command = MagicMock(return_value='')
        self.web.network.observer = MagicMock(return_value=dict(available=True, applied_revision=0, hotspot_active=True, wifi_active=False, error=''))
        self.assertEqual(self.request('/api/network/scan', {})['networks'], [])
        state = self.request('/api/network/configure', payload)
        self.assertFalse(state['preferences']['wifi_enabled'])
        self.assertFalse(state['can_add'])
        for path in ['/api/start', '/api/diagnose']:
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(path, {})
            self.assertEqual(error.exception.code, 409)
        self.popen.assert_not_called()
        self.web.network.observer.return_value['applied_revision'] = 1
        self.request('/api/diagnose', {})
        for path, body in [('/api/network/configure', dict(payload, revision=1)), ('/api/network/scan', {})]:
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(path, body)
            self.assertEqual(error.exception.code, 409)

    def test_tls_listener_optin_and_certificate_validation(self):
        self.assertIsNone(self.web.make_tls_server(None, None))
        with self.assertRaises(ValueError):
            self.web.make_tls_server('cert', None)
        with self.assertRaises(OSError):
            self.web.make_tls_server('missing-cert.pem', 'missing-key.pem')

    def test_https_with_verified_test_certificate(self):
        openssl = shutil.which('openssl')
        if not openssl and Path('C:/Program Files/Git/usr/bin/openssl.exe').exists():
            openssl = 'C:/Program Files/Git/usr/bin/openssl.exe'
        if not openssl:
            self.skipTest('OpenSSL required only for the local TLS integration test')
        cert, key = self.web.DATA/'test-cert.pem', self.web.DATA/'test-key.pem'
        self.spawn.stop()
        try:
            subprocess.run([openssl, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                            '-keyout', str(key), '-out', str(cert), '-subj', '/CN=localhost',
                            '-addext', 'subjectAltName=IP:127.0.0.1,DNS:localhost'],
                           check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
        finally:
            self.spawn.start()
        server = self.web.make_tls_server(str(cert), str(key), port=0, host='127.0.0.1')
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.web.network.enabled = True
        self.web.network.status = MagicMock(return_value=dict(can_add=True, message='Test', profiles=[]))
        self.web.network.provisioner = MagicMock(return_value=dict(submitted=True))
        context = ssl.create_default_context(cafile=str(cert))
        base = f'https://127.0.0.1:{server.server_port}'
        headers = {'X-Control-Token': self.web.TOKEN}
        try:
            req = urllib.request.Request(base+'/api/network', headers=headers)
            with urllib.request.urlopen(req, context=context, timeout=5) as response:
                state = json.load(response)
            self.assertTrue(state['can_add'])
            self.assertTrue(state['credential_transport'])
            payload = dict(ssid='TLS Test', password='DemoOnly123!', security='wpa-psk',
                           hidden=False, autoconnect=True, confirm=True)
            req = urllib.request.Request(base+'/api/network/add', data=json.dumps(payload).encode(), headers=headers)
            with urllib.request.urlopen(req, context=context, timeout=5) as response:
                self.assertTrue(json.load(response)['submitted'])
            self.web.network.provisioner.assert_called_once_with(payload)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    unittest.main()
