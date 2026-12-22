"""Cross-platform simulator tests; no Raspberry Pi or hardware stubs needed."""
import ast
import base64
import io
import json
from pathlib import Path
import threading
import unittest
import urllib.error
import urllib.request

from PIL import Image
from simulate_control import Simulation, make_server


class SimulationTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.sim = Simulation(clock=lambda: self.now)
        self.server = make_server(0, self.sim)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, path, payload=None, token=True, raw=None, headers=None):
        request_headers = {'Content-Type': 'application/json'}
        if token:
            request_headers['X-Control-Token'] = self.sim.token
        request_headers.update(headers or {})
        body = raw if raw is not None else json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(f'http://127.0.0.1:{self.server.server_port}{path}', data=body, headers=request_headers)
        with urllib.request.urlopen(req, timeout=3) as response:
            self.response_headers = response.headers
            data = response.read()
            return json.loads(data) if 'application/json' in response.headers['Content-Type'] else data

    def assert_http_error(self, code, path, **kwargs):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(path, **kwargs)
        self.assertEqual(caught.exception.code, code)
        self.assertIn('error', json.loads(caught.exception.read()))

    def encoded_image(self, size, color=255):
        output = io.BytesIO()
        Image.new('RGB', size, (color, color, color)).save(output, format='PNG')
        return base64.b64encode(output.getvalue()).decode()

    def test_matrix_preview_confirmation_locks_and_stop(self):
        from test_exposure_matrix import options
        payload = options()
        self.assert_http_error(403, '/api/matrix/preview', payload=payload, token=False)
        preview = self.request('/api/matrix/preview', payload)
        self.assertFalse(self.sim.active)
        self.assert_http_error(400, '/api/matrix/start', payload=payload)
        payload.update(confirm=True, expected_plan_hash=preview['plan']['hash'])
        self.assert_http_error(403, '/api/matrix/start', payload=payload, token=False)
        result = self.request('/api/matrix/start', payload)
        self.assertTrue(result['active'])
        self.assertEqual(result['task_kind'], 'matrix')
        for endpoint in ('/api/start', '/api/matrix/start', '/api/settings', '/api/network/scan', '/api/ota/check'):
            self.assert_http_error(409, endpoint, payload=payload)
        self.request('/api/stop', {})
        self.sim.recording.wait(timeout=5)
        state = self.request('/api/status')
        self.assertFalse(state['active'])
        self.assertEqual(state['matrix']['completed'], 0)

    def test_observation_requires_consent_and_only_delivers_during_exposure(self):
        payload = dict(source='test',seconds=10)
        self.request('/api/preview',payload)
        payload['expected_image_sha256'] = json.loads(self.response_headers['X-Image-Meta'])['sha256']
        for invalid in (None,{},dict(share=False),dict(share=True,fps=True),dict(share=True,fps=30)):
            self.assert_http_error(400,'/api/start',payload=dict(payload,observe=invalid))
        self.assertFalse(self.sim.active)
        result = self.request('/api/start',dict(payload,observe=dict(share=True)))
        url = '/api/camera/observe'
        data = dict(observer=result['observer'])
        self.assertNotIn('observer',self.request('/api/status'))
        self.assert_http_error(403,url,payload=dict(observer='invalid'))
        self.assertIn('wait_ms',self.request(url,data))
        self.now += 2
        frame = self.request(url,data)
        self.assertIn('jpeg',frame)
        self.assertEqual(frame['interval_ms'],2000)
        self.assertIn('wait_ms',self.request(url,data))
        self.assertTrue(self.request(url,dict(data,close=True))['ended'])
        self.assertTrue(self.sim.active)
        self.assert_http_error(403,url,payload=data)
        self.request('/api/stop',{})
        self.assertFalse(self.sim.active)

    def test_loopback_and_initial_state(self):
        self.assertEqual(self.server.server_address[0], '127.0.0.1')
        status = self.request('/api/status')
        self.assertTrue(status['simulation'])
        self.assertFalse(status['active'])
        self.assertIsNone(status['hardware'])

    def test_history_completion_stop_and_machine_auth(self):
        self.assert_http_error(403, '/api/machine', token=False)
        self.assert_http_error(403, '/api/history', token=False)
        self.assertEqual(self.request('/api/machine')['host'], '本机')
        self.request('/api/preview', dict(source='test'))
        self.assertEqual(self.request('/api/history')['records'], [])
        self.request('/api/start', dict(source='test', seconds=1, pwm=17))
        identity = self.request('/api/history')['records'][0]['id']
        self.assert_http_error(403, '/api/history/'+identity+'/image', token=False)
        self.assert_http_error(409, '/api/history/delete', payload=dict(id=identity, confirm=True))
        self.now += 10
        self.assertEqual(self.request('/api/history/'+identity)['state'], 'completed')
        self.request('/api/start', dict(source='test'))
        self.request('/api/stop', {})
        self.assertEqual(self.request('/api/history')['records'][0]['state'], 'stopped')
        self.assert_http_error(400, '/api/history/delete', payload=dict(id=identity))
        self.request('/api/history/delete', dict(id=identity, confirm=True))
        self.assert_http_error(404, '/api/history/'+identity)
        self.assert_http_error(400, '/api/history/..%2Fsettings.json')
        self.assert_http_error(400, '/api/history?before=bad')

    def test_network_address_endpoint_is_simulated_authenticated_and_task_guarded(self):
        path = '/api/network/addresses'
        self.assert_http_error(403, path, token=False)
        data = self.request(path)
        self.assertTrue(data['simulation'])
        self.assertEqual(data['interfaces']['wifi']['addresses'], [])
        self.assertEqual(data['interfaces']['hotspot']['addresses'], ['192.0.2.1'])
        self.request('/api/network/connect', dict(uuid='demo-lab', confirm=True))
        self.assertEqual(self.request(path)['interfaces']['wifi']['addresses'], ['192.0.2.20'])
        self.request('/api/diagnose', {})
        self.assert_http_error(409, path)
        self.request('/api/stop', {})
        release = self.request('/api/ota/check', {})
        self.request('/api/ota/install', {'version': release['latest'], 'confirm': True})
        self.assert_http_error(409, path)

    def test_shared_page_mode_and_token(self):
        html = self.request('/').decode()
        self.assertIn('data-mode="simulation"', html)
        self.assertNotIn('__TOKEN__', html)
        self.assertIn(self.sim.token, html)
        original = Path(__file__).with_name('control.html').read_text(encoding='utf-8')
        self.assertIn('data-mode="hardware"', original)
        self.assertIn('__TOKEN__', original)

    def test_default_preview(self):
        with Image.open(io.BytesIO(self.request('/api/preview', {}))) as im:
            self.assertEqual(im.size, (2560, 1440))
            self.assertEqual(im.mode, 'L')
            self.assertEqual(im.getpixel((0, 0)), 0)
            self.assertEqual(im.getpixel((1280, 720)), 255)

    def test_neural_probe_library_preview_matches_simulated_exposure(self):
        html = self.request('/').decode()
        library = html.split('<div id="options-library"', 1)[1].split('<div id="options-source"', 1)[0]
        self.assertIn('data-pattern="neural_probe"', library)
        self.assertNotIn('<option value="neural_probe"', html)
        payload = dict(source='neural_probe', editor=dict(scale=60, rotation=-30))
        self.request('/api/preview', payload)
        meta = json.loads(self.response_headers['X-Image-Meta'])
        self.assertEqual(meta['source'], 'neural_probe')
        payload.update(seconds=1, pwm=20, expected_image_sha256=meta['sha256'])
        self.assertEqual(self.request('/api/start', payload)['image_meta'], meta)

    def test_manual_calibration_http_flow_and_task_lock(self):
        from test_calibration_workflow import observation
        payload = dict(source='calibration', calibration_stage='measure')
        self.assert_http_error(400, '/api/start', payload=payload)
        self.request('/api/preview', payload)
        meta = json.loads(self.response_headers['X-Image-Meta'])
        self.assertEqual(meta['calibration_target']['x_px'], 1920)
        payload.update(expected_image_sha256=meta['sha256'], seconds=1, pwm=20)
        state = self.request('/api/start', payload)
        self.assertEqual(state['image_meta']['sha256'], meta['sha256'])
        settings = dict(revision=0, section='calibration', value=observation())
        self.assert_http_error(409, '/api/settings', payload=settings)
        self.request('/api/stop', {})
        result = self.request('/api/settings', settings)
        self.assertTrue(result['calibration']['verification_report']['passed'])
        self.assertTrue(result['simulation'])

    def test_tiff_import_preview_matches_simulated_exposure(self):
        output = io.BytesIO()
        Image.new('RGBA', (32, 16), (255, 255, 255, 128)).save(output, format='TIFF')
        payload = {'source': 'upload', 'image': base64.b64encode(output.getvalue()).decode(),
                   'editor': {'fit': True, 'scale': 135.6, 'rotation': 54.8, 'x': 206, 'y': -137}}
        self.request('/api/preview', payload)
        meta = json.loads(self.response_headers['X-Image-Meta'])
        self.assertEqual(meta['import_info']['format'], 'TIFF')
        self.assertIn('第 1 帧', meta['import_info']['notes'][0])
        payload.update(seconds=1, pwm=100, expected_image_sha256=meta['sha256'])
        started = self.request('/api/start', payload)
        self.assertEqual(started['image_meta'], meta)

    def test_upload_centered_without_scaling(self):
        payload = {'image': self.encoded_image((10, 20), 123)}
        with Image.open(io.BytesIO(self.request('/api/preview', payload))) as im:
            self.assertEqual(im.getpixel((1275, 710)), 123)
            self.assertEqual(im.getpixel((1274, 710)), 0)
            self.assertEqual(im.getpixel((1285, 730)), 0)

    def test_oversized_and_invalid_images(self):
        for image in (self.encoded_image((8193, 1)), '!!!', base64.b64encode(b'not an image').decode()):
            with self.subTest(image=image[:15]):
                self.assert_http_error(400, '/api/preview', payload={'image': image})

    def test_overflow_preview_matches_simulated_exposure(self):
        payload = {'source': 'white', 'editor': {'x': -233, 'y': -41, 'allow_crop': False}}
        with Image.open(io.BytesIO(self.request('/api/preview', payload))) as im:
            self.assertEqual(im.size, (2560, 1440))
            self.assertEqual(im.getpixel((0, 0)), 255)
            self.assertEqual(im.getpixel((2559, 1439)), 0)
        meta = json.loads(self.response_headers['X-Image-Meta'])
        self.assertTrue(meta['clipped'])
        payload.update(seconds=1, pwm=100, expected_image_sha256=meta['sha256'])
        self.assertEqual(self.request('/api/start', payload)['image_meta'], meta)

    def test_exposure_stages_countdown_and_completion(self):
        self.request('/api/start', {'seconds': 3, 'pwm': 100})
        self.assertEqual(self.request('/api/status')['phase'], '模拟初始化')
        self.now += 1.1
        self.assertEqual(self.request('/api/status')['phase'], '模拟传图')
        self.now += 1.6
        status = self.request('/api/status')
        self.assertEqual(status['phase'], '模拟曝光中')
        self.assertAlmostEqual(status['remaining'], 2)
        self.now += 2.1
        self.assertEqual(self.request('/api/status')['phase'], '模拟清理')
        self.now += 0.5
        status = self.request('/api/status')
        self.assertFalse(status['active'])
        self.assertEqual(status['phase'], '模拟已完成')
        self.assertIsNone(status['hardware'])

    def test_completion_without_polling(self):
        self.request('/api/start', {'seconds': 0.1})
        self.now += 10
        self.assertFalse(self.request('/api/status')['active'])
        self.assertTrue(self.request('/api/diagnose', {})['active'])

    def test_frame_rounding_and_boundaries(self):
        for seconds, pwm in ((0.1, 0), (600, 1023), (0.125, 100)):
            status = self.request('/api/start', {'seconds': seconds, 'pwm': pwm})
            self.assertEqual(status['seconds'], round(seconds * 60) / 60)
            self.request('/api/stop', {})

    def test_invalid_parameters_do_not_start(self):
        for payload in ({'seconds': 0}, {'seconds': 600.1}, {'seconds': 'nan'},
                        {'seconds': 'inf'}, {'seconds': None}, {'pwm': -1},
                        {'pwm': 1024}, {'pwm': 1.5}, {'pwm': 'nan'}, {'pwm': None}):
            with self.subTest(payload=payload):
                self.assert_http_error(400, '/api/start', payload=payload)
                self.assertFalse(self.request('/api/status')['active'])

    def test_diagnostic_result_is_explicitly_simulated(self):
        self.request('/api/diagnose', {})
        self.now += 2.1
        status = self.request('/api/status')
        self.assertFalse(status['active'])
        self.assertTrue(status['hardware']['simulated'])
        self.assertIn('未访问硬件', status['hardware']['checks'].values())
        self.request('/api/start', {})
        self.assertIsNone(self.request('/api/status')['hardware'])

    def test_task_exclusion_and_stop(self):
        for path in ('/api/start', '/api/diagnose'):
            self.request(path, {})
            for other in ('/api/start', '/api/diagnose'):
                self.assert_http_error(409, other, payload={})
            stopped = self.request('/api/stop', {})
            self.assertFalse(stopped['active'])
            self.assertEqual(stopped['phase'], '模拟已停止')
            self.now += 100
            self.assertEqual(self.request('/api/status')['phase'], '模拟已停止')
            self.assertIsNone(self.request('/api/status')['hardware'])
        self.assertFalse(self.request('/api/stop', {})['active'])

    def test_token_required_for_all_posts(self):
        for path in ('/api/start', '/api/diagnose', '/api/stop', '/api/preview'):
            self.assert_http_error(403, path, payload={}, token=False)
        self.assertFalse(self.request('/api/status')['active'])

    def test_bad_requests_and_unknown_routes(self):
        self.assert_http_error(400, '/api/start', raw=b'{invalid')
        self.assert_http_error(400, '/api/start', payload=[])
        self.assert_http_error(400, '/api/start', raw=b'{}', headers={'Content-Length': '12000001'})
        self.assert_http_error(404, '/not-found')
        self.assert_http_error(404, '/not-found', payload={})

    def test_simulated_ota_guards_and_maintenance(self):
        self.assert_http_error(403, '/api/ota', token=False)
        self.assert_http_error(403, '/api/ota/check', payload={}, token=False)
        self.request('/api/diagnose', {})
        self.assert_http_error(409, '/api/ota/check', payload={})
        self.request('/api/stop', {})
        release = self.request('/api/ota/check', {})
        self.assertTrue(release['available'])
        self.assertEqual(release['current'], Path(__file__).resolve().parent.parent.joinpath('VERSION').read_text().strip())
        self.assert_http_error(400, '/api/ota/install', payload={})
        self.assertTrue(self.request('/api/ota/install', {'version': release['latest'], 'confirm': True})['busy'])
        for path in ('/api/start', '/api/diagnose', '/api/settings', '/api/network/scan'):
            self.assert_http_error(409, path, payload={})
        self.assertTrue(self.request('/api/status')['maintenance'])
        self.assertFalse(self.request('/api/stop', {})['active'])

    def test_vision_round_trip_never_projects_the_photo(self):
        try:
            import vision_geometry
        except ImportError:
            self.skipTest('optional vision dependencies unavailable')
        path = '/api/camera/vision'
        self.assert_http_error(403, path, payload={'action':'codes'})
        self.assert_http_error(403, path, payload={'action':'status'}, token=False)
        key = self.request('/api/camera/session', dict(action='open', confirm=True, share=True))['session']
        def act(action):
            return self.request(path, dict(action=action, session=key, tolerance=1))
        self.assert_http_error(400, path, payload=dict(action='crosses', session=key))
        for stage in ('codes','squares','crosses'):
            result = act(stage)
            self.assertGreater(result['count'], 3)
        self.assertLess(result['max_px'], 1)
        self.assertIsNone(act('status')['saved'])
        self.assertEqual(len(act('save')['saved']['matrix']), 3)
        shot = act('photo')
        self.assertEqual(Image.open(io.BytesIO(base64.b64decode(shot['jpeg']))).size, (1280,720))
        self.request('/api/camera/session', dict(action='close', session=key))
        payload = dict(source='white', vision_photo=shot['photo'])
        self.request('/api/preview', payload)
        meta = json.loads(self.response_headers['X-Image-Meta'])
        self.assertNotIn('vision_error', meta)
        self.assertIn('vision_warning', meta)
        self.assertTrue(self.request('/api/start',dict(payload,expected_image_sha256=meta['sha256']))['active'])
        self.request('/api/stop',{})
        plain = dict(source='upload',image=self.encoded_image((225,140)),editor={'x':30,'rotation':12})
        original = self.request('/api/preview', plain)
        aligned = dict(plain,vision_photo=shot['photo'])
        self.assertEqual(original,self.request('/api/preview',aligned))
        aligned['expected_image_sha256'] = json.loads(self.response_headers['X-Image-Meta'])['sha256']
        self.assertTrue(self.request('/api/start',aligned)['active'])
        record = self.server.history.active_id
        self.assertEqual(original,self.server.history.get(record,'image'))
        self.assertNotIn(shot['photo'],json.dumps(self.server.history.get(record)))
        self.request('/api/stop',{})
        self.assertTrue(self.request('/api/start',dict(source='white'))['active'])

    def test_no_hardware_imports_and_only_recording_can_encode_video(self):
        allowed = {'argparse', 'datetime', 'http', 'io', 'json', 'math', 'pathlib',
                   'secrets', 'threading', 'time', 'PIL', 'image_preview', 'base64', 'hashlib', 'app_settings', 'copy', 'uuid', 'wifi_config', 'network_preferences', 'calibration_workflow', 'simulated_ota', 'camera_session', 'simulated_camera', 'camera_geometry', 'numpy', 'exposure_history', 'machine_status'}
        allowed.update({'vision_alignment', 'vision_geometry', 'cv2'})
        allowed.add('exposure_recording')  # Optional FFmpeg encoding, no device access.
        allowed.add('exposure_matrix')  # Shared scheduling; only injected simulated child launches.
        matrix_tree = ast.parse(Path(__file__).with_name('exposure_matrix.py').read_text(encoding='utf-8'))
        self.assertFalse(any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                             and isinstance(n.func.value, ast.Name) and n.func.value.id == 'subprocess'
                             and n.func.attr != 'TimeoutExpired' for n in ast.walk(matrix_tree)))
        for filename in ('simulate_control.py', 'image_preview.py', 'app_settings.py', 'wifi_config.py', 'network_preferences.py', 'calibration_workflow.py', 'simulated_ota.py','camera_session.py','simulated_camera.py','camera_geometry.py','vision_alignment.py','vision_geometry.py'):
            tree = ast.parse(Path(__file__).with_name(filename).read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imports = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    imports = [node.module]
                else:
                    continue
                self.assertTrue(all(name.split('.')[0] in allowed for name in imports), imports)

    def test_settings_and_network_are_guarded_by_task_and_token(self):
        initial = self.request('/api/settings')
        self.assertIsNone(initial['calibration'])
        payload = dict(revision=0, section='defaults', value=dict(initial['defaults'], pwm=50))
        self.assert_http_error(403, '/api/settings', payload=payload, token=False)
        self.assert_http_error(403, '/api/network', token=False)
        self.request('/api/start', {})
        self.assert_http_error(409, '/api/settings', payload=payload)
        self.assert_http_error(409, '/api/network/connect', payload={'uuid':'demo-lab','confirm':True})
        self.request('/api/stop', {})
        self.assertEqual(self.request('/api/settings', payload)['defaults']['pwm'], 50)
        self.assert_http_error(409, '/api/settings', payload=payload)
        self.assertTrue(self.request('/api/network/connect', {'uuid':'demo-lab','confirm':True})['simulation'])

    def test_network_switch_scan_default_routes_and_guards(self):
        toggle = dict(kind='wifi', enabled=False, revision=0, confirm=True)
        for path, payload in [('/api/network/scan', {}), ('/api/network/configure', toggle)]:
            self.assert_http_error(403, path, payload=payload, token=False)
        self.request('/api/diagnose', {})
        for path, payload in [('/api/network/scan', {}), ('/api/network/configure', toggle)]:
            self.assert_http_error(409, path, payload=payload)
        self.request('/api/stop', {})
        self.assertEqual(len(self.request('/api/network/scan', {})['networks']), 4)
        self.assert_http_error(400, '/api/network/configure', payload=dict(toggle, enabled='false'))
        state = self.request('/api/network/configure', toggle)
        self.assertTrue(state['controller']['hotspot_active'])
        self.assertFalse(state['preferences']['wifi_enabled'])
        self.assert_http_error(400, '/api/network/scan', payload={})
        self.assert_http_error(409, '/api/network/configure', payload=toggle)
        state = self.request('/api/network/configure', dict(toggle, enabled=True, revision=1))
        self.assertTrue(state['can_scan'])
        state = self.request('/api/network/configure', dict(kind='default', uuid='demo-home', revision=2, confirm=True))
        self.assertEqual(state['preferences']['default_uuid'], 'demo-home')
        self.assertTrue(state['controller']['wifi_active'])

    def test_add_simulated_wifi(self):
        payload = dict(ssid='UI Test WiFi', password='DemoOnly123!', security='wpa-psk',
                       hidden=True, autoconnect=True, confirm=True)
        self.assert_http_error(403, '/api/network/add', payload=payload, token=False)
        self.request('/api/diagnose', {})
        self.assert_http_error(409, '/api/network/add', payload=payload)
        self.request('/api/stop', {})
        self.assert_http_error(400, '/api/network/add', payload=dict(payload, password='short'))
        response = self.request('/api/network/add', payload)
        self.assertTrue(response['simulation'])
        state = self.request('/api/network')
        self.assertTrue(state['can_add'])
        self.assertIn('UI Test WiFi', state['current'])
        self.assertNotIn('DemoOnly123!', json.dumps(state))
        self.assertNotIn('DemoOnly123!', json.dumps(self.request('/api/settings')))

    def test_editor_preview_start_consistency_and_stale_rejection(self):
        payload = {'source': 'grid', 'editor': {'width': 800, 'height': 600, 'scale': 50, 'rotation': 30, 'x': 20}}
        self.request('/api/preview', payload)
        meta = json.loads(self.response_headers['X-Image-Meta'])
        self.assert_http_error(400, '/api/start', payload=payload)
        payload['expected_image_sha256'] = meta['sha256']
        started = self.request('/api/start', payload)
        self.assertEqual(started['image_meta'], meta)
        self.assertEqual(meta['resized_size'], [400, 300])
        self.request('/api/stop', {})
        payload['editor']['x'] = 21
        self.assert_http_error(400, '/api/start', payload=payload)
        self.assertFalse(self.request('/api/status')['active'])


if __name__ == '__main__':
    unittest.main()
