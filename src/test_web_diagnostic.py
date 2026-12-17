"""Exercise HTTP diagnostics with a fake worker and isolated runtime files."""
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import MagicMock, patch


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('web_under_test', Path(__file__).with_name('web_control.py'))
        self.web = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.web)
        self.folder = tempfile.TemporaryDirectory()
        self.web.DATA = Path(self.folder.name)
        self.worker = MagicMock()
        self.worker.poll.return_value = None
        self.spawn = patch.object(self.web.subprocess, 'Popen', return_value=self.worker)
        self.popen = self.spawn.start()
        self.server = self.web.ThreadingHTTPServer(('127.0.0.1', 0), self.web.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        if self.web.logfile:
            self.web.logfile.close()
        self.spawn.stop()
        self.folder.cleanup()

    def request(self, path, payload=None, token=True):
        headers = {'X-Control-Token': self.web.TOKEN} if token else {}
        req = urllib.request.Request(f'http://127.0.0.1:{self.server.server_port}{path}',
                                     data=json.dumps(payload).encode() if payload is not None else None,
                                     headers=headers)
        with urllib.request.urlopen(req) as response:
            return json.load(response)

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


if __name__ == '__main__':
    unittest.main()
