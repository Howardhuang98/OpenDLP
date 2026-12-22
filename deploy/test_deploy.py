"""Portable deployment tests: filesystem fixtures only; all OS/service calls mocked."""
from contextlib import contextmanager
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import package
import wise_deploy as wd
import prepare_release
import stage


class PackageTests(unittest.TestCase):
    def test_prepare_ota_attachments_without_publishing(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder).resolve()/'release'
            digest = prepare_release.prepare(directory)
            self.assertTrue((directory/'wise-dlp-update.zip').is_file())
            self.assertEqual((directory/'wise-dlp-update.zip.sha256').read_text().split()[0], digest)
            with self.assertRaises(FileExistsError):
                prepare_release.prepare(directory)

    def test_real_bundle_hashes_exclusions_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder).resolve()/'release.zip'
            digest, count = package.build(package.ROOT, archive)
            self.assertEqual(len(digest), 64)
            self.assertGreater(count, 20)
            source = Path(folder).resolve()/'bundle'
            with zipfile.ZipFile(archive) as z:
                # Rebranding must remain installable by existing v0.2 updaters.
                self.assertEqual(json.loads(z.read('manifest.json'))['software'], 'WISE DLP')
                self.assertIn(b'<h1>OpenDLP</h1>', z.read('src/control.html'))
                self.assertFalse(any(Path(n).name.startswith('test_') for n in z.namelist()))
                for required in ('deploy/wise_deploy.py', 'deploy/package.py', 'deploy/stage.py',
                                 'deploy/prepare_release.py', 'src/check_startup.py',
                                 'src/matrix_projection.py', 'src/exposure_matrix.py',
                                 'src/network/uninstall-hotspot.sh', 'LICENSE'):
                    self.assertIn(required, z.namelist())
                self.assertFalse(any('control_data' in n or 'simulation_data' in n or '__pycache__' in n for n in z.namelist()))
                self.assertFalse(any(b'\r\n' in z.read(n) for n in z.namelist()))
                z.extractall(source)
            self.assertEqual(len(wd.verify_bundle(source)), count)
            (source/'src/control.html').write_text('tampered')
            with self.assertRaisesRegex(RuntimeError, 'Checksum mismatch'):
                wd.verify_bundle(source)
            with self.assertRaises(FileExistsError):
                package.build(package.ROOT, archive)

    def test_manifest_path_traversal_and_missing_files_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder).resolve()/'release.zip'
            package.build(package.ROOT, archive)
            source = Path(folder).resolve()/'bundle'
            with zipfile.ZipFile(archive) as z:
                z.extractall(source)
            manifest = source/'manifest.json'
            data = json.loads(manifest.read_text())
            data['files']['../escape'] = 'x'
            manifest.write_text(json.dumps(data))
            with self.assertRaisesRegex(RuntimeError, 'Unsafe manifest'):
                wd.verify_bundle(source)
            del data['files']['../escape']
            del data['files']['src/calibration_workflow.py']
            manifest.write_text(json.dumps(data))
            with self.assertRaisesRegex(RuntimeError, 'incomplete'):
                wd.verify_bundle(source)


class StageTests(unittest.TestCase):
    def test_one_verified_ssh_stream_checks_hash_before_extracting(self):
        def inspect(args, stdin, check):
            self.assertEqual(args[:-1], ['ssh', '-T', '-o', 'StrictHostKeyChecking=yes', 'hao@pi.local'])
            self.assertTrue(check)
            data = stdin.read()
            self.assertTrue(zipfile.is_zipfile(io.BytesIO(data)))
            script = args[-1]
            self.assertIn('mktemp -d', script)
            self.assertIn(hashlib.sha256(data).hexdigest(), script)
            self.assertLess(script.index('sha256sum -c -'), script.index('python3 -m zipfile'))
            self.assertNotIn('sudo', script)
            self.assertNotIn('systemctl', script)
            self.assertNotIn('dlp-test', script)

        with tempfile.TemporaryDirectory() as folder, patch.object(stage.subprocess, 'run', side_effect=inspect) as ssh, \
                patch('sys.stdout', new_callable=io.StringIO):
            stage.stage('hao@pi.local', Path(folder))
            ssh.assert_called_once()

    def test_failed_ssh_stops_and_keeps_local_archive(self):
        failure = stage.subprocess.CalledProcessError(1, 'ssh')
        with tempfile.TemporaryDirectory() as folder, patch.object(stage.subprocess, 'run', side_effect=failure), \
                patch('sys.stdout', new_callable=io.StringIO) as output:
            with self.assertRaises(stage.subprocess.CalledProcessError):
                stage.stage('hao@192.168.1.25', Path(folder))
            self.assertNotIn('Next:', output.getvalue())
            self.assertEqual(len(list(Path(folder).glob('*.zip'))), 1)

    def test_invalid_destination_rejected_before_build_or_transfer(self):
        with patch.object(package, 'build') as build, patch.object(stage.subprocess, 'run') as ssh:
            for target in ['-oProxyCommand=other', 'pi@host x', 'user@host;cmd', 'a@', '']:
                with self.assertRaises(ValueError):
                    stage.stage(target)
            build.assert_not_called()
            ssh.assert_not_called()


class SpiChecksTests(unittest.TestCase):
    def test_default_double_cs_blocks_before_install(self):
        for line in ('line 7: "GPIO7" output active-low consumer="spi0 CS1"',
                     ' line   7: "SPI_CE1_N" "spi0 CS1" output active-low [used]'):
            with patch.object(Path, 'read_text', return_value='65536\n'), patch.object(wd, 'run', return_value=line):
                with self.assertRaisesRegex(RuntimeError, 'GPIO7.*spi0 CS1.*spi0-1cs'):
                    wd.check_spi()

    def test_free_gpio7_and_other_chip_selects(self):
        for line in ('line 7: "GPIO7" input', 'line 7: "SPI_CE1_N" unused input active-high'):
            info = line + '\nline 8: "GPIO8" output consumer="spi0 CS0"\nline 17: "GPIO17" output consumer="spi0 CS1"'
            with patch.object(Path, 'read_text', return_value='65536'), patch.object(wd, 'run', return_value=info) as run:
                wd.check_spi()
                run.assert_called_once_with('gpioinfo')

    def test_other_consumer_is_not_diagnosed_as_spi(self):
        with patch.object(Path, 'read_text', return_value='65536'), \
                patch.object(wd, 'run', return_value='line 7: "GPIO7" input consumer="other"'):
            with self.assertRaisesRegex(RuntimeError, 'GPIO7.*in use'):
                wd.check_spi()

    def test_unknown_ownership_warns(self):
        for info in ('', 'line 7: "GPIO7" input\nline 7: "GPIO7" output', FileNotFoundError()):
            with patch.object(Path, 'read_text', return_value='65536'), \
                    patch.object(wd, 'run', side_effect=[info]), patch('sys.stderr', new_callable=io.StringIO) as err:
                wd.check_spi()
                self.assertIn('ownership unverified', err.getvalue())

    def test_short_or_unknown_effective_buffer_stops_check(self):
        for size in ('4096', '', 'unknown', FileNotFoundError()):
            with patch.object(Path, 'read_text', side_effect=[size]), patch.object(wd, 'run') as run:
                with self.assertRaisesRegex(RuntimeError, 'SPI buffer'):
                    wd.check_spi()
                run.assert_not_called()


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name).resolve()
        self.home = self.root/'home'
        self.home.mkdir()
        self.source = self.root/'source'
        self.source.mkdir()
        bundle = self.root/'release.zip'
        package.build(package.ROOT, bundle)
        with zipfile.ZipFile(bundle) as z:
            z.extractall(self.source)
        self.d = wd.Deployment(self.home, self.source)
        self.d.target.mkdir()
        (self.d.target/'old-custom.txt').write_text('original user file')
        (self.d.target/'control_data').mkdir()
        (self.d.target/'control_data/settings.json').write_text('original calibration')
        self.d.unit.parent.mkdir(parents=True)
        self.d.unit.write_text('old unit')
        self.dropin = self.d.unit.parent/(wd.WEB+'.d')/'wifi.conf'
        self.dropin.parent.mkdir()
        self.dropin.write_text('[Service]\nEnvironment=DLP_ALLOW_WIFI_SWITCH=1\n')
        self.calls = []
        self.state = 'active'
        self.enabled = True
        self.hotspot = False
        self.hotspot_state = 'active'
        self.system = {'hotspot.py': self.root/'system/hotspot.py',
                       'hotspot.service': self.root/'system/hotspot.service'}
        for path in self.system.values():
            path.parent.mkdir(exist_ok=True)
            path.write_text('original system file')
        for patcher in [patch.object(wd, 'run', side_effect=self.run_command),
                        patch.object(wd, 'unit_value', side_effect=self.unit),
                        patch.object(wd, 'SYSTEM_FILES', self.system),
                        patch.object(wd.os, 'getuid', return_value=1000, create=True),
                        patch.object(self.d, 'environment'),
                        patch.object(self.d, 'idle_port', return_value=8080),
                        patch.object(self.d, 'wait_ready'),
                        patch.object(self.d, 'check', side_effect=self.report),
                        patch.object(self.d, 'locked', side_effect=self.locked)]:
            patcher.start()
            self.addCleanup(patcher.stop)

    @contextmanager
    def locked(self):
        self.d.backups.mkdir(parents=True, exist_ok=True)
        yield

    def report(self):
        return {'port': self.d.idle_port(), 'hotspot': self.hotspot, 'files': wd.verify_bundle(self.source)}

    def unit(self, name, key, user=True):
        if name == wd.HOTSPOT:
            return self.hotspot_state if key == 'ActiveState' else ''
        return {'ActiveState': self.state, 'UnitFileState': 'enabled' if self.enabled else 'disabled'}.get(key, '')

    def run_command(self, *args, **kwargs):
        self.calls.append(args)
        if args[:3] == ('systemctl', '--user', 'start'):
            self.state = 'active'
        if args[:3] == ('systemctl', '--user', 'stop'):
            self.state = 'inactive'
        if args[:3] == ('systemctl', '--user', 'enable'):
            self.enabled = True
        if args[:3] == ('systemctl', '--user', 'disable'):
            self.enabled = False
        if args[:3] == ('sudo', '-n', 'install'):
            shutil_source, shutil_target = Path(args[-2]), Path(args[-1])
            shutil_target.write_bytes(shutil_source.read_bytes())
        return ''

    def backup(self):
        return next(p for p in self.d.backups.iterdir() if p.is_dir())

    def test_install_then_rollback_preserves_latest_runtime_and_dropins(self):
        self.d.install(confirm_idle=True)
        backup = self.backup()
        self.assertEqual(json.loads((backup/'record.json').read_text())['status'], 'installed')
        self.assertEqual((backup/'old-app/old-custom.txt').read_text(), 'original user file')
        self.assertEqual((self.d.target/'control_data/settings.json').read_text(), 'original calibration')
        self.assertIn('authbind', self.d.unit.read_text())
        (self.d.target/'control_data/settings.json').write_text('new measurement')
        self.d.rollback(backup.name, confirm_idle=True)
        self.assertEqual((self.d.target/'control_data/settings.json').read_text(), 'new measurement')
        self.assertEqual((self.d.target/'old-custom.txt').read_text(), 'original user file')
        self.assertEqual(self.d.unit.read_text(), 'old unit')
        self.assertIn('DLP_ALLOW_WIFI_SWITCH=1', self.dropin.read_text())
        self.assertTrue(list(backup.glob('displaced-*')))
        self.assertFalse(any('sudo' in c for c in self.calls))

    def test_confirmation_and_hotspot_restart_are_explicit(self):
        with self.assertRaisesRegex(RuntimeError, 'confirm-idle'):
            self.d.install()
        self.hotspot = True
        with self.assertRaisesRegex(RuntimeError, 'allow-network-restart'):
            self.d.install(confirm_idle=True)
        self.assertEqual(self.calls, [])

    def test_hotspot_assets_restore_as_pair(self):
        self.hotspot = True
        self.d.install(confirm_idle=True, allow_network_restart=True)
        backup = self.backup()
        self.assertIn('http://127.0.0.1/api/status', self.system['hotspot.py'].read_text(encoding='utf-8'))
        self.d.rollback(backup.name, confirm_idle=True, allow_network_restart=True)
        self.assertTrue(all(p.read_text() == 'original system file' for p in self.system.values()))
        self.assertIn(('sudo', '-n', 'systemctl', 'stop', wd.HOTSPOT), self.calls)

    def test_failed_health_retains_backup_no_automatic_rollback(self):
        self.d.wait_ready.side_effect = RuntimeError('health failed')
        with self.assertRaisesRegex(RuntimeError, 'health failed'):
            self.d.install(confirm_idle=True)
        backup = self.backup()
        self.assertEqual(json.loads((backup/'record.json').read_text())['status'], 'failed')
        self.assertTrue((backup/'old-app').is_dir())
        self.assertTrue((self.d.target/'web_control.py').is_file())
        self.d.wait_ready.side_effect = None
        self.d.rollback(backup.name, confirm_idle=True)
        self.assertTrue((self.d.target/'old-custom.txt').exists())

    def test_first_install_rollback_restores_absence_without_deletion(self):
        # Move fixture aside, mirroring a first-install empty target.
        self.d.target.rename(self.root/'unused-old-app')
        self.d.unit.rename(self.root/'unused-unit')
        self.state, self.enabled = 'inactive', False
        self.d.idle_port.return_value = None
        self.d.install(confirm_idle=True)
        backup = self.backup()
        self.d.rollback(backup.name, confirm_idle=True)
        self.assertFalse(self.d.target.exists())
        self.assertFalse(self.d.unit.exists())
        self.assertTrue(list(backup.glob('displaced-*/app')))

    def test_failure_before_swap_can_restore_original_state(self):
        original_run = self.run_command
        def fail_once(*args, **kwargs):
            if args == ('systemctl', '--user', 'stop', wd.WEB):
                raise RuntimeError('stop rejected')
            return original_run(*args, **kwargs)
        with patch.object(wd, 'run', side_effect=fail_once):
            with self.assertRaisesRegex(RuntimeError, 'stop rejected'):
                self.d.install(confirm_idle=True)
        backup = self.backup()
        self.assertFalse((backup/'old-app').exists())
        self.d.rollback(backup.name, confirm_idle=True)
        self.assertEqual((self.d.target/'old-custom.txt').read_text(), 'original user file')

    def test_invalid_backup_id_cannot_escape_root(self):
        with self.assertRaisesRegex(RuntimeError, 'backup ID'):
            self.d.rollback('../elsewhere', confirm_idle=True)
        self.assertEqual(self.calls, [])

    def test_missing_backup_blocks_before_stopping_service(self):
        self.d.install(confirm_idle=True)
        backup = self.backup()
        (backup/'web.service').rename(backup/'saved-elsewhere.service')
        self.calls.clear()
        with self.assertRaisesRegex(RuntimeError, 'Missing original'):
            self.d.rollback(backup.name, confirm_idle=True)
        self.assertEqual(self.calls, [])

    def test_precheck_failure_makes_no_service_or_install_changes(self):
        self.d.check.side_effect = RuntimeError('busy')
        with self.assertRaisesRegex(RuntimeError, 'busy'):
            self.d.install(confirm_idle=True)
        self.assertFalse(self.d.backups.exists())
        self.assertEqual(self.calls, [])

    def test_stopped_hotspot_remains_stopped(self):
        self.hotspot, self.hotspot_state = True, 'inactive'
        self.d.install(confirm_idle=True, allow_network_restart=True)
        self.assertNotIn(('sudo', '-n', 'systemctl', 'start', wd.HOTSPOT), self.calls)


class ReadOnlyGuardsTests(unittest.TestCase):
    def test_install_stops_before_backup_when_gpio7_is_owned(self):
        d = wd.Deployment(Path('/home/test'), Path('/stage'))
        def system(*args):
            if args[0] == 'loginctl':
                return 'yes'
            if args[0] == 'gpioinfo':
                return 'line 7: "GPIO7" output active-low consumer="spi0 CS1"'
            self.assertEqual(args, ('sudo', '-n', 'true'))
            return ''

        with patch.object(d, 'environment'), patch.object(d, 'idle_port', return_value=None), \
                patch.object(wd, 'verify_bundle', return_value={}), patch.object(wd, 'run', side_effect=system), \
                patch.object(wd.os, 'getuid', return_value=1000, create=True), patch.object(wd.os, 'access', return_value=True), \
                patch.object(Path, 'is_file', return_value=True), patch.object(Path, 'read_text', return_value='65536'), \
                patch.object(d, 'locked') as lock:
            with self.assertRaisesRegex(RuntimeError, 'GPIO7.*spi0 CS1'):
                d.install(confirm_idle=True)
            lock.assert_not_called()

    def test_missing_unit_is_distinct_from_unavailable_systemd(self):
        with patch.object(wd, 'run', return_value='LoadState=not-found\nActiveState=inactive'):
            self.assertEqual(wd.unit_value(wd.WEB, 'ActiveState'), 'inactive')
            self.assertEqual(wd.unit_value(wd.WEB, 'FragmentPath'), '')
        with patch.object(wd, 'run', return_value=''):
            with self.assertRaisesRegex(RuntimeError, 'Cannot read'):
                wd.unit_value(wd.WEB, 'ActiveState')
        with patch.object(wd, 'run', return_value='LoadState=loaded\nActiveState=active'):
            self.assertEqual(wd.unit_value(wd.WEB, 'ActiveState'), 'active')

    def test_listener_ownership_and_busy_state_fail_closed(self):
        d = wd.Deployment(Path('/home/test'), Path('/stage'))
        with patch.object(wd, 'unit_value', side_effect=lambda name, key: 'active' if key == 'ActiveState' else '123'), patch.object(wd, 'run', return_value='users:((python,pid=999,fd=3))'):
            with self.assertRaisesRegex(RuntimeError, 'unrelated/unknown'):
                d.idle_port()
        with patch.object(wd, 'unit_value', side_effect=lambda name, key: 'active' if key == 'ActiveState' else '123'), patch.object(wd, 'run', return_value='users:((python,pid=123,fd=3))'), patch.object(wd, 'read_status', return_value={'active': True}):
            with self.assertRaisesRegex(RuntimeError, 'active'):
                d.idle_port()
        with patch.object(wd, 'unit_value', side_effect=lambda name, key: 'active' if key == 'ActiveState' else '123'), patch.object(wd, 'run', return_value=''):
            with self.assertRaisesRegex(RuntimeError, 'cannot be confirmed'):
                d.idle_port()

    def test_status_rejects_simulation_and_non_boolean_active(self):
        for value in [{'active': False, 'simulation': True}, {'active': 'false'}, []]:
            with patch.object(wd.urllib.request, 'build_opener') as opener:
                opener.return_value.open.return_value = io.BytesIO(json.dumps(value).encode())
                with self.assertRaisesRegex(RuntimeError, 'Unrecognized'):
                    wd.read_status(80)

    def test_deployment_actions_never_call_hardware_or_change_credentials(self):
        code = Path(wd.__file__).read_text()
        for forbidden in ['/api/start', '/api/diagnose', 'StrictHostKeyChecking=no', 'chmod 777',
                          'apt install', 'nmcli connection', 'shutil.rmtree']:
            self.assertNotIn(forbidden, code)


if __name__ == '__main__':
    unittest.main()
