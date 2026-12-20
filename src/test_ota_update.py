"""OTA verification uses temporary files and mocks; never contacts GitHub or systemd."""
import hashlib
import io
import json
from pathlib import Path
import stat
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import zipfile

import ota_update as ota
from simulated_ota import SimulatedOTA


def make_bundle(tag='v0.2', extra=None, manifest_change=None):
    files = {name: b'# compatible integration\n' for name in ota.INTEGRATION}
    files.update({'VERSION': tag.encode(), 'LICENSE': b'test license', 'src/web_control.py': b'# new version\n',
                  'src/control.html': b'WISE DLP', 'src/ota_update.py': b'# test\n',
                  'src/calibration_workflow.py': b'# test\n'})
    files.update(extra or {})
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    manifest = dict(schema=1, software='WISE DLP', files=dict(hashes))
    if manifest_change:
        manifest_change(manifest)
    result = io.BytesIO()
    with zipfile.ZipFile(result, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
        archive.writestr('manifest.json', json.dumps(manifest))
    return result.getvalue(), {name: hashes[name] for name in ota.INTEGRATION}


def release(tag='v0.2'):
    base = f'https://github.com/{ota.REPOSITORY}/releases/download/{tag}/{ota.ASSET}'
    return dict(version=tag, url=base, checksum_url=base + '.sha256', notes='test')


class ArchiveTests(unittest.TestCase):
    def verify(self, data, baseline, tag='v0.2'):
        return ota.validate_archive(data, hashlib.sha256(data).hexdigest(), tag, baseline)

    def test_valid_package(self):
        data, baseline = make_bundle()
        self.assertEqual(self.verify(data, baseline)['VERSION'], b'v0.2')

    def test_unsafe_paths(self):
        for name in ('../evil.py', '/evil.py', 'src/../evil.py', 'src\\evil.py', 'src//evil.py',
                     'src/C:evil.py', 'src/.env', 'src/control_data/settings.py', 'src/evil.exe'):
            with self.subTest(name=name):
                data, baseline = make_bundle(extra={name: b'bad'})
                with self.assertRaises(ValueError):
                    self.verify(data, baseline)

    def test_duplicate_symlink_and_bomb_rejected(self):
        data, baseline = make_bundle()
        buf = io.BytesIO(data)
        with zipfile.ZipFile(buf, 'a') as archive:
            info = zipfile.ZipInfo('src/link.py')
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, 'web_control.py')
        with self.assertRaisesRegex(ValueError, '不安全'):
            self.verify(buf.getvalue(), baseline)
        with patch.object(ota, 'MAX_EXPANDED', 1), self.assertRaisesRegex(ValueError, '超限'):
            self.verify(data, baseline)
        with patch.object(ota, 'MAX_ZIP', 1), self.assertRaisesRegex(ValueError, 'SHA256'):
            self.verify(data, baseline)
        buf = io.BytesIO(data)
        with zipfile.ZipFile(buf, 'a') as archive:
            with self.assertWarns(UserWarning):
                archive.writestr('VERSION', 'v0.2')
        with self.assertRaises(ValueError):
            self.verify(buf.getvalue(), baseline)

    def test_checksum_manifest_version_and_integration_failures(self):
        data, baseline = make_bundle()
        with self.assertRaisesRegex(ValueError, 'SHA256'):
            ota.validate_archive(data, '0' * 64, 'v0.2', baseline)
        with self.assertRaisesRegex(ValueError, '标签不一致'):
            self.verify(data, baseline, 'v0.3')
        with self.assertRaisesRegex(ValueError, 'SSH'):
            self.verify(data, {**baseline, ota.INTEGRATION[0]: '0' * 64})
        with self.assertRaisesRegex(ValueError, 'SSH'):
            self.verify(data, {})
        for mutate in (lambda m: m['files'].pop('LICENSE'),
                       lambda m: m['files'].update({'extra': '0' * 64}),
                       lambda m: m.update(schema=2)):
            data, baseline = make_bundle(manifest_change=mutate)
            with self.assertRaises(ValueError):
                self.verify(data, baseline)

    def test_version_comparison(self):
        self.assertEqual(ota.version('v0.1'), ota.version('0.1.0'))
        self.assertGreater(ota.version('v0.10'), ota.version('v0.9'))
        for value in ('v0.2-beta', '../v1.0', 'main', None, '1'):
            with self.assertRaises(ValueError):
                ota.version(value)


class ReleaseTests(unittest.TestCase):
    def test_renamed_repository_is_shared_by_real_and_simulated_ota(self):
        self.assertEqual(ota.REPOSITORY, 'Howardhuang98/OpenDLP')
        self.assertEqual(ota.API, 'https://api.github.com/repos/Howardhuang98/OpenDLP')
        self.assertEqual(SimulatedOTA().status()['repository'], ota.REPOSITORY)

    def test_no_release_and_errors(self):
        responses = [urllib.error.HTTPError('', 404, '', {}, None),
                     json.dumps({'full_name': ota.REPOSITORY, 'private': False}).encode()]
        with patch.object(ota, 'fetch', side_effect=responses) as fetch:
            self.assertIsNone(ota.latest())
            self.assertEqual(fetch.call_count, 2)
        self.assertIn('限流', ota.error_message(urllib.error.HTTPError('', 403, '', {}, None)))
        self.assertIn('DNS', ota.error_message(urllib.error.URLError('secret URL omitted')))

    def test_fixed_repo_assets_and_latest_endpoint(self):
        r = release()
        metadata = dict(tag_name=r['version'], body='<script>bad</script>', draft=False, prerelease=False,
                        assets=[dict(name=ota.ASSET, size=100, state='uploaded', browser_download_url=r['url']),
                                dict(name=ota.ASSET+'.sha256', size=64, state='uploaded', browser_download_url=r['checksum_url'])])
        def responses(url, limit):
            return json.dumps([metadata] if '?' in url else metadata).encode()
        with patch.object(ota, 'fetch', side_effect=responses) as fetch:
            self.assertEqual(ota.latest()['version'], 'v0.2')
            self.assertTrue(fetch.call_args.args[0].endswith('/releases/latest'))
            metadata['assets'][0]['browser_download_url'] = 'https://github.com/evil/repo/file'
            with self.assertRaises(ValueError):
                ota.latest()
            metadata['assets'] = []
            with self.assertRaisesRegex(ValueError, '缺少'):
                ota.latest()

    def test_redirect_restriction(self):
        for url in ('http://github.com/a', 'https://github.com.evil/a', 'https://user@github.com/a',
                    'file:///tmp/a', 'https://github.com:444/a', 'https://127.0.0.1/a'):
            with self.assertRaises(ValueError):
                ota.trusted_url(url)
        ota.trusted_url('https://release-assets.githubusercontent.com/a?signature=value')

    def test_fetch_limits(self):
        class Response(io.BytesIO):
            url = ota.API
        class Opener:
            def open(self, *args, **kwargs):
                return Response(b'12345')
        with patch.object(ota.urllib.request, 'build_opener', return_value=Opener()):
            self.assertEqual(ota.fetch(ota.API, 5), b'12345')
            with self.assertRaisesRegex(ValueError, '超过'):
                ota.fetch(ota.API, 4)


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)/'app'
        self.root.mkdir()
        (self.root/'VERSION').write_text('v0.1')
        self.manager = ota.Updater(self.root, state_dir=Path(self.folder.name)/'state')

    def test_disabled_install_never_runs_process_or_writes(self):
        with patch.object(ota, 'command') as command:
            with self.assertRaises(PermissionError):
                self.manager.install(dict(confirm=True, version='v0.2'))
            command.assert_not_called()
        self.assertFalse(self.manager.directory.exists())

    def test_async_check_empty_error_and_newer(self):
        for result, text in [(None, '尚无'), (release(), '新版本'), (release('v0.1'), '最新')]:
            finished = threading.Event()
            def checked():
                finished.set()
                return result
            with patch.object(ota, 'latest', side_effect=checked), patch.object(ota.threading, 'Thread') as thread:
                thread.side_effect = lambda target, daemon: type('Immediate', (), {'start': lambda _: target()})()
                state = self.manager.check()
                self.assertIn(text, state['message'])
                self.assertFalse(state['busy'])
        with patch.object(ota, 'latest', side_effect=ValueError('坏包')), patch.object(ota.threading, 'Thread') as thread:
            thread.side_effect = lambda target, daemon: type('Immediate', (), {'start': lambda _: target()})()
            self.assertIn('坏包', self.manager.check()['message'])

    def test_persistent_maintenance_and_corrupt_record_fail_closed(self):
        self.manager.enabled = True
        ota.write_record(self.manager.record, dict(phase='installing', message='install'))
        self.assertTrue(self.manager.status()['busy'])
        with self.assertRaises(RuntimeError):
            self.manager.check()
        self.manager.record.write_text('{broken')
        self.assertEqual(self.manager.status()['phase'], 'recovery_required')
        self.manager.enabled = False
        self.assertTrue(self.manager.status()['busy'])

    def test_install_rechecks_confirmation_version_platform(self):
        self.manager.enabled = True
        self.manager.release = release()
        for payload in ({}, {'confirm': True, 'version': 'v0.3'}):
            with self.assertRaises(ValueError):
                self.manager.install(payload)
        with patch.object(ota.sys, 'platform', 'win32'), self.assertRaisesRegex(RuntimeError, '树莓派'):
            self.manager.install(dict(confirm=True, version='v0.2'))
        self.manager.release = release('v0.1')
        with self.assertRaises(RuntimeError):
            self.manager.install(dict(confirm=True, version='v0.1'))

    def test_independent_hardware_worker_blocks_update(self):
        proc = Path(self.folder.name)/'proc/123'
        proc.mkdir(parents=True)
        (proc/'cmdline').write_bytes(b'python3\0exposure_worker.py\0job.json')
        with self.assertRaisesRegex(RuntimeError, '独立硬件任务'):
            ota.ensure_no_workers(proc.parent)


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        # macOS temporary paths may start with the /var symlink. Keep production path checks strict.
        base = Path(self.folder.name).resolve()
        self.root = base/'app'
        (self.root/'control_data').mkdir(parents=True)
        (self.root/'VERSION').write_text('v0.1')
        (self.root/'web_control.py').write_text('# old')
        (self.root/'control_data/settings.json').write_text('calibration')
        (self.root/'control_data/network.json').write_text('wifi')
        self.data, baseline = make_bundle()
        (self.root/'ota-system.json').write_text(json.dumps(baseline))
        self.transaction = base/'ota/transaction'
        self.transaction.mkdir(parents=True)
        (self.transaction/'request.json').write_text(json.dumps(release()))
        self.record = base/'ota/status.json'
        ota.write_record(self.record, dict(phase='queued', transaction='transaction'))
        for name, kwargs in [('fetch', {'side_effect': lambda url, limit: hashlib.sha256(self.data).hexdigest().encode() if url.endswith('.sha256') else self.data}),
                             ('command', {}), ('wait_ready', {}), ('ensure_no_workers', {}),
                             ('local_status', {'return_value': {'active': False, 'maintenance': True}})]:
            p = patch.object(ota, name, **kwargs)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)

    def apply(self):
        ota.apply_update(self.root, self.transaction, self.record)
        return ota.read_record(self.record)

    def test_install_preserves_settings_and_retains_backup(self):
        self.assertEqual(self.apply()['phase'], 'done')
        self.assertEqual((self.root/'VERSION').read_text(), 'v0.2')
        self.assertEqual((self.root/'control_data/settings.json').read_text(), 'calibration')
        self.assertEqual((self.root/'control_data/network.json').read_text(), 'wifi')
        self.assertTrue((self.transaction/'old-app/web_control.py').is_file())
        self.wait_ready.assert_called_once_with('v0.2')
        self.assertFalse(any('sudo' in c.args for c in self.command.call_args_list))

    def test_health_failure_rolls_back_and_retains_failed_app(self):
        self.wait_ready.side_effect = [RuntimeError('new app failed'), None]
        result = self.apply()
        self.assertEqual(result['phase'], 'rolled_back')
        self.assertIn('new app failed', result['message'])
        self.assertEqual((self.root/'VERSION').read_text(), 'v0.1')
        self.assertEqual((self.root/'control_data/settings.json').read_text(), 'calibration')
        self.assertTrue((self.transaction/'failed-app').exists())

    def test_rollback_failure_stays_locked(self):
        self.wait_ready.side_effect = RuntimeError('failure')
        result = self.apply()
        self.assertEqual(result['phase'], 'recovery_required')
        self.assertIn(result['phase'], ota.BUSY)

    def test_download_or_checksum_failure_never_stops_service(self):
        self.fetch.side_effect = RuntimeError('offline')
        result = self.apply()
        self.assertEqual(result['phase'], 'failed')
        self.command.assert_not_called()
        self.assertEqual((self.root/'VERSION').read_text(), 'v0.1')

    def test_maintenance_and_disk_recheck(self):
        self.local_status.return_value = {'active': False, 'maintenance': False}
        self.assertEqual(self.apply()['phase'], 'failed')
        self.command.assert_not_called()

    def test_stop_error_attempts_restart_without_losing_app(self):
        self.command.side_effect = [RuntimeError('stop failed'), '', '']
        self.assertEqual(self.apply()['phase'], 'rolled_back')
        self.assertEqual((self.root/'VERSION').read_text(), 'v0.1')

    def test_disk_full_never_stops_service(self):
        with patch.object(ota.shutil, 'disk_usage') as usage:
            usage.return_value.free = 0
            self.assertIn('空间不足', self.apply()['message'])
        self.command.assert_not_called()


class SimulationTests(unittest.TestCase):
    def test_in_memory_timed_workflow(self):
        now = [0]
        model = SimulatedOTA(clock=lambda: now[0])
        with self.assertRaises(RuntimeError):
            model.install({'confirm': True, 'version': 'v0.4'})
        available = model.check()
        self.assertTrue(available['available'])
        with self.assertRaises(ValueError):
            model.install({})
        self.assertEqual(model.install({'confirm': True, 'version': available['latest']})['phase'], 'downloading')
        with self.assertRaises(RuntimeError):
            model.check()
        now[0] = 3
        self.assertEqual(model.status()['phase'], 'installing')
        now[0] = 5
        self.assertEqual(model.status()['phase'], 'verifying')
        now[0] = 7
        self.assertFalse(model.status()['busy'])
        self.assertEqual(model.status()['phase'], 'done')
        self.assertTrue(model.check()['available'])  # Explicitly repeat the demonstration.


if __name__ == '__main__':
    unittest.main()
