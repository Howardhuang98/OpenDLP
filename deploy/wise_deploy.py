"""Conservative SSH deployment for the existing Raspberry Pi user-service layout.

No package installation, network provisioning, privilege changes or hardware calls.
Read AI_DEPLOY.md before using. check/verify are read-only; install/rollback require
explicit idle confirmation. Failed transactions retain all files for recovery.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import uuid


WEB = 'dlp-control.service'
HOTSPOT = 'dlp-hotspot.service'
SYSTEM_FILES = {'hotspot.py': Path('/usr/local/lib/dlp-hotspot.py'),
                'hotspot.service': Path('/etc/systemd/system/dlp-hotspot.service')}
RELEASE_ID = re.compile(r'\d{8}T\d{6}Z-[0-9a-f]{8}')


def run(*args, check=True):
    result = subprocess.run(args, capture_output=True, text=True, timeout=60)
    if check and result.returncode:
        # Do not echo environment, config contents, API tokens or logs.
        raise RuntimeError(f'Command failed ({result.returncode}): {args[0]} {args[1] if len(args)>1 else ""}; inspect service locally.')
    return result.stdout.strip()


def unit_value(name, key, user=True):
    output = run('systemctl', *(['--user'] if user else []), 'show', name,
                 '--property=LoadState', f'--property={key}', check=False)
    values = dict(line.split('=', 1) for line in output.splitlines() if '=' in line)
    if values.get('LoadState') == 'not-found':
        return {'ActiveState': 'inactive', 'MainPID': '0'}.get(key, '')
    if values.get('LoadState') not in {'loaded', 'masked'} or key not in values:
        raise RuntimeError(f'Cannot read {name} {key}; service manager unavailable or unit invalid')
    return values[key]


def reject_links(path):
    if path.is_symlink() or any(p.is_symlink() for p in path.parents):
        raise RuntimeError(f'Symlink path refused: {path}')
    if path.is_dir() and any(p.is_symlink() for p in path.rglob('*')):
        raise RuntimeError(f'Symlink inside tree refused: {path}')


def verify_bundle(source):
    reject_links(source)
    record = json.loads((source/'manifest.json').read_text(encoding='utf-8'))
    if record.get('schema') != 1 or record.get('software') != 'WISE DLP' or not isinstance(record.get('files'), dict):
        raise RuntimeError('Invalid bundle manifest')
    files = record['files']
    required = {'src/web_control.py', 'src/control.html', 'src/calibration_workflow.py',
                'deploy/dlp-control.service', 'src/network/dlp-hotspot.py',
                'src/network/dlp-hotspot.service', 'VERSION', 'LICENSE'}
    if not required.issubset(files):
        raise RuntimeError('Bundle is incomplete')
    for name, digest in files.items():
        p = PurePosixPath(name)
        if p.is_absolute() or '..' in p.parts or '\\' in name or ':' in name or not p.parts:
            raise RuntimeError('Unsafe manifest path')
        path = source.joinpath(*p.parts)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise RuntimeError(f'Checksum mismatch: {name}')
    # Deployment copies only manifest-listed files, never arbitrary staged extras.
    return files


def read_status(port):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f'http://127.0.0.1:{port}/api/status', timeout=3) as response:
        value = json.loads(response.read(100000))
    if not isinstance(value, dict) or type(value.get('active')) is not bool or value.get('simulation'):
        raise RuntimeError('Unrecognized or simulated service status')
    return value


def check_spi():
    """Inspect the running kernel and GPIO metadata without requesting any lines."""
    size = Path('/sys/module/spidev/parameters/bufsiz')
    try:
        actual = int(size.read_text().strip())
    except (OSError, ValueError) as exc:
        raise RuntimeError(f'Cannot read active SPI buffer size at {size}; check spidev and reboot status') from exc
    if actual < 65536:
        raise RuntimeError(f'SPI buffer is {actual} bytes; need at least 65536. Check spidev.bufsiz=65536 '
                           'in cmdline.txt and reboot when safe (deploy/README.md)')

    # v1 prints the consumer in quotes and [used]; v2 prints consumer="...".
    # A second spidev node alone is not proof of a conflict: CS1 can be remapped.
    try:
        lines = run('gpioinfo').splitlines()
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        lines = []
    pins = [line for line in lines if re.match(r'^\s*line\s+7:\s+"(?:GPIO7|SPI_CE1_N)"\s', line)]
    if len(pins) != 1:
        print('WARNING: GPIO7 (SPI_RDY) ownership unverified. Check gpioinfo (gpiod) and GPIO permissions '
              'before proceeding; see deploy/README.md.', file=sys.stderr)
        return
    pin = pins[0]
    if re.search(r'\bspi0[ ._-]+(?:cs)?1\b', pin, re.I):
        raise RuntimeError('GPIO7 (SPI_RDY) is busy: spi0 CS1. Keep CS0 on GPIO8. If CS1 is unused, '
                           'see dtoverlay=spi0-1cs,cs0_pin=8 in deploy/README.md and reboot when safe.')
    if 'consumer=' in pin or '[used]' in pin or re.search(r'\boutput\b', pin):
        raise RuntimeError('GPIO7 (SPI_RDY) is in use or configured as an output. '
                           'Inspect gpioinfo and wiring; do not force the pin.')


class Deployment:
    def __init__(self, home, source):
        self.home = home
        self.source = source
        self.target = home/'dlp-test'
        self.unit = home/'.config/systemd/user'/WEB
        self.backups = home/'.local/state/wise-dlp/deployments'

    def environment(self):
        if sys.platform != 'linux' or os.geteuid() == 0:
            raise RuntimeError('Run on Raspberry Pi Linux as the original non-root service user, not sudo python.')
        model = Path('/proc/device-tree/model')
        if not model.exists() or b'Raspberry Pi' not in model.read_bytes():
            raise RuntimeError('Target is not identified as a Raspberry Pi; do not deploy to a development computer')
        if self.home != Path.home() or os.environ.get('XDG_CONFIG_HOME', str(self.home/'.config')) != str(self.home/'.config'):
            raise RuntimeError('Custom home/XDG configuration requires manual review')
        for p in [self.target, self.unit, self.backups]:
            reject_links(p)
        if self.source == self.target or self.target in self.source.parents:
            raise RuntimeError('Extract the bundle outside the live installation')
        run('systemctl', '--user', 'list-units', '--no-pager', '--plain')
        for name in [WEB, HOTSPOT]:
            user = name == WEB
            state = unit_value(name, 'ActiveState', user)
            if state not in {'active', 'inactive', 'failed'}:
                raise RuntimeError(f'{name} is {state}; wait/review before deployment')
        fragment = unit_value(WEB, 'FragmentPath')
        if fragment and Path(fragment) != self.unit:
            raise RuntimeError('Nonstandard user unit location; review manually')
        # Preserve Environment drop-ins, but do not override unknown launch paths.
        dropins = unit_value(WEB, 'DropInPaths')
        if dropins:
            directory = self.unit.parent/(WEB+'.d')
            reject_links(directory)
            known = {str(p) for p in directory.glob('*.conf')}
            if not set(dropins.split()).issubset(known):
                raise RuntimeError('External service drop-ins require review')
            for path in directory.glob('*.conf'):
                if re.search(r'^\s*(Exec\w+|WorkingDirectory|RootDirectory|User|Group|NoNewPrivileges)\s*=', path.read_text(), re.M):
                    raise RuntimeError('Launch/security overrides require manual review; Environment overrides are preserved')
        # System hotspot paths must be the expected installation, not other units.
        hotspot_fragment = unit_value(HOTSPOT, 'FragmentPath', False)
        if hotspot_fragment and Path(hotspot_fragment) != SYSTEM_FILES['hotspot.service']:
            raise RuntimeError('Nonstandard hotspot service; review manually')
        if unit_value(HOTSPOT, 'DropInPaths', False):
            raise RuntimeError('Hotspot overrides require manual review')
        for path in SYSTEM_FILES.values():
            reject_links(path)
        if self.target.exists() and self.target.stat().st_dev != self.home.stat().st_dev:
            raise RuntimeError('Installation is on another filesystem; atomic backup move is unavailable')

    def idle_port(self):
        state = unit_value(WEB, 'ActiveState')
        pid = int(unit_value(WEB, 'MainPID') or '0')
        own_ports = []
        # ss PID ownership prevents treating an unrelated HTTP server as OpenDLP.
        for port in [80, 8080]:
            listeners = run('sudo', '-n', 'ss', '-H', '-ltnp', f'sport = :{port}')
            if not listeners:
                continue
            pids = {int(x) for x in re.findall(r'pid=(\d+)', listeners)}
            if not pid or pids != {pid}:
                raise RuntimeError(f'Port {port} has an unrelated/unknown listener; do not stop it automatically')
            data = read_status(port)
            if data['active']:
                raise RuntimeError('Exposure/diagnostic is active. Finish it and confirm light-off before deployment.')
            if data.get('maintenance'):
                raise RuntimeError('OTA maintenance is active; do not overlap SSH deployment and OTA. Recover interrupted OTA first.')
            own_ports.append(port)
        if state == 'active' and len(own_ports) != 1:
            raise RuntimeError('Running service state cannot be confirmed; deployment blocked')
        if state != 'active' and own_ports:
            raise RuntimeError('Service state/listener mismatch')
        # A manually launched worker may outlive a service or run independently.
        for proc in Path('/proc').iterdir():
            if not proc.name.isdigit():
                continue
            try:
                cmd = (proc/'cmdline').read_bytes().split(b'\0')
            except (OSError, ProcessLookupError):
                continue
            if any(arg.endswith((b'/exposure_worker.py', b'/check_startup.py', b'/camera_worker.py')) or arg in (b'exposure_worker.py', b'check_startup.py', b'camera_worker.py') for arg in cmd):
                raise RuntimeError('A hardware worker is still running; do not deploy')
        return own_ports[0] if own_ports else None

    def check(self):
        self.environment()
        files = verify_bundle(self.source)
        run('sudo', '-n', 'true')
        if not Path('/usr/bin/authbind').is_file() or not os.access('/etc/authbind/byport/80', os.X_OK):
            raise RuntimeError('Missing authbind or port-80 authorization; follow deploy/README.md with explicit administrator approval')
        if run('loginctl', 'show-user', str(os.getuid()), '--property=Linger', '--value') != 'yes':
            raise RuntimeError('User lingering is disabled; administrator must approve enable-linger before unattended deployment')
        for device in ['/dev/i2c-1', '/dev/spidev0.0']:
            if not os.access(device, os.R_OK | os.W_OK):
                raise RuntimeError(f'Hardware interface missing or inaccessible: {device}; configure and re-login before deployment')
        port = self.idle_port()
        check_spi()
        # find_spec on the submodule only imports the RPi namespace, never the GPIO driver.
        missing = run('/usr/bin/python3', '-c',
                      "from importlib.util import find_spec\n"
                      "for name in ('PIL', 'numpy', 'RPi.GPIO', 'smbus', 'spidev'):\n"
                      "    if not find_spec(name.partition('.')[0]) or not find_spec(name): print(name)")
        if missing:
            raise RuntimeError('Missing system Python modules: ' + ', '.join(missing.splitlines())
                               + '. See deploy/README.md.')
        for name in files:
            if name.startswith('src/') and name.endswith('.py'):
                compile((self.source/name).read_text(encoding='utf-8'), name, 'exec')
        if unit_value(WEB, 'UnitFileState') not in {'enabled', 'disabled', ''}:
            raise RuntimeError('Masked/static/linked web unit requires manual review')
        hotspot = bool(unit_value(HOTSPOT, 'FragmentPath', False))
        if hotspot and not all(p.is_file() for p in SYSTEM_FILES.values()):
            raise RuntimeError('Incomplete hotspot installation; repair manually')
        runtime_bytes = sum(p.stat().st_size for p in (self.target/'control_data').rglob('*') if p.is_file())
        source_bytes = sum((self.source/name).stat().st_size for name in files)
        if shutil.disk_usage(self.home).free < runtime_bytes + source_bytes + 32*1024*1024:
            raise RuntimeError('Insufficient free space for staging and runtime data; do not delete backups automatically')
        return {'port': port, 'hotspot': hotspot, 'files': files}

    def verify(self, port=80):
        if unit_value(WEB, 'ActiveState') != 'active':
            raise RuntimeError('Web service is not active')
        data = read_status(port)
        if data.get('service_online') is not True:
            raise RuntimeError('Service does not report online')
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f'http://127.0.0.1:{port}/', timeout=3) as response:
            html = response.read(300000).decode('utf-8')
        if 'OpenDLP' not in html and 'DLP' not in html:
            raise RuntimeError('Unexpected console page')
        print(f'HTTP {port}: OK; service online; active={data["active"]}. No hardware action performed.')

    def wait_ready(self, port):
        for attempt in range(15):
            try:
                self.verify(port)
                return
            except (OSError, ValueError, RuntimeError):
                if attempt == 14:
                    raise
                time.sleep(1)

    @contextmanager
    def locked(self):
        import fcntl
        self.backups.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (self.backups/'deployment.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield

    def write_record(self, directory, record):
        temporary = directory/'record.tmp'
        temporary.write_text(json.dumps(record, indent=2)+'\n', encoding='utf-8')
        temporary.replace(directory/'record.json')

    def install(self, confirm_idle=False, allow_network_restart=False):
        if not confirm_idle:
            raise RuntimeError('Requires --confirm-idle: operator confirmed light off and no other users starting tasks')
        report = self.check()
        if report['hotspot'] and not allow_network_restart:
            raise RuntimeError('Hotspot update may disconnect SSH; requires --allow-network-restart and a recovery connection')
        if not self.target.exists() and report['port']:
            raise RuntimeError('Service exists without expected installation')
        with self.locked():
            report = self.check()
            if report['hotspot'] and not allow_network_restart:
                raise RuntimeError('Hotspot appeared since precheck; restart authorization required')
            identity = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-')+uuid.uuid4().hex[:8]
            backup = self.backups/identity
            backup.mkdir(mode=0o700)
            record = {'schema': 1, 'id': identity, 'uid': os.getuid(), 'status': 'prepared',
                      'old_app': self.target.exists(), 'old_unit': self.unit.exists(),
                      'old_enabled': unit_value(WEB, 'UnitFileState') == 'enabled',
                      'old_active': unit_value(WEB, 'ActiveState') == 'active',
                      'old_port': report['port'], 'hotspot': report['hotspot'],
                      'hotspot_active': report['hotspot'] and unit_value(HOTSPOT, 'ActiveState', False) == 'active'}
            if self.unit.exists():
                shutil.copy2(self.unit, backup/'web.service')
            if report['hotspot']:
                for name, path in SYSTEM_FILES.items():
                    shutil.copy2(path, backup/name)
            self.write_record(backup, record)
            print(f'Backup ID: {identity}', flush=True)
            print(f'Recovery: python3 deploy/wise_deploy.py rollback {identity} --confirm-idle'+
                  (' --allow-network-restart' if report['hotspot'] else ''), flush=True)
            stage = backup/'new-app'
            stage.mkdir()
            for name in report['files']:
                if name.startswith('src/') or name in {'VERSION', 'LICENSE'}:
                    relative = name[4:] if name.startswith('src/') else name
                    dest = stage/relative
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(self.source/name, dest)
            # Web OTA may replace application files only. Future releases must
            # keep this integration contract unchanged or require SSH deployment.
            integration = ('deploy/dlp-control.service', 'src/network/dlp-hotspot.py',
                           'src/network/dlp-hotspot.service', 'src/network/install-hotspot.sh')
            baseline = {name: report['files'][name] for name in integration if name in report['files']}
            (stage/'ota-system.json').write_text(json.dumps(baseline), encoding='utf-8')
            try:
                self.idle_port()  # Recheck immediately before downtime.
                record['status'] = 'stopping'
                self.write_record(backup, record)
                if record['hotspot_active']:
                    run('sudo', '-n', 'systemctl', 'stop', HOTSPOT)
                run('systemctl', '--user', 'stop', WEB) if record['old_unit'] else None
                if self.target.exists():
                    self.target.rename(backup/'old-app')
                    # Preserve all runtime settings/logs; original complete tree is recoverable.
                    if (backup/'old-app/control_data').exists():
                        shutil.copytree(backup/'old-app/control_data', stage/'control_data')
                record['status'] = 'replacing'
                self.write_record(backup, record)
                stage.rename(self.target)
                self.unit.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.source/'deploy/dlp-control.service', self.unit)
                if record['hotspot']:
                    for name, path in SYSTEM_FILES.items():
                        source_name = 'dlp-hotspot.py' if name.endswith('.py') else 'dlp-hotspot.service'
                        run('sudo', '-n', 'install', '-m', '755' if name.endswith('.py') else '644',
                            str(self.source/'src/network'/source_name), str(path))
                    run('sudo', '-n', 'systemctl', 'daemon-reload')
                run('systemctl', '--user', 'daemon-reload')
                run('systemctl', '--user', 'enable', WEB)
                run('systemctl', '--user', 'start', WEB)
                self.wait_ready(80)
                if record['hotspot_active']:
                    run('sudo', '-n', 'systemctl', 'start', HOTSPOT)
                    if unit_value(HOTSPOT, 'ActiveState', False) != 'active':
                        raise RuntimeError('Hotspot service did not start')
                record['status'] = 'installed'
                self.write_record(backup, record)
                print('Installed. Verify actual client/AP connectivity separately; no exposure or diagnostic was triggered.')
            except BaseException:
                record['failed_from'] = record['status']
                record['status'] = 'failed'
                self.write_record(backup, record)
                print(f'Deployment interrupted. Backup retained: {identity}. No automatic rollback/network restart.', file=sys.stderr)
                raise

    def rollback(self, identity, confirm_idle=False, allow_network_restart=False):
        if not confirm_idle or not RELEASE_ID.fullmatch(identity):
            raise RuntimeError('Valid backup ID and --confirm-idle required')
        self.environment()
        backup = self.backups/identity
        reject_links(backup)
        record = json.loads((backup/'record.json').read_text())
        if record.get('schema') != 1 or record.get('id') != identity or record.get('uid') != os.getuid():
            raise RuntimeError('Backup identity/owner mismatch')
        if record['status'] not in {'installed', 'failed', 'stopping', 'replacing'}:
            raise RuntimeError('Backup has not replaced an installation, or has already been rolled back')
        if record['hotspot'] and not allow_network_restart:
            raise RuntimeError('Rollback needs --allow-network-restart and a recovery connection')
        if record['old_unit'] and not (backup/'web.service').is_file():
            raise RuntimeError('Missing original user unit backup; do not change running files')
        if record['hotspot'] and not all((backup/name).is_file() for name in SYSTEM_FILES):
            raise RuntimeError('Missing original hotspot backup; do not change running files')
        phase = record.get('failed_from', record['status']) if record['status'] == 'failed' else record['status']
        if record['old_app'] and phase in {'installed', 'replacing'} and not (backup/'old-app').is_dir():
            raise RuntimeError('Missing original application backup; manual recovery required')
        restore_bytes = sum(p.stat().st_size for p in (backup/'old-app').rglob('*') if p.is_file())
        current_bytes = sum(p.stat().st_size for p in (self.target/'control_data').rglob('*') if p.is_file())
        if shutil.disk_usage(self.home).free < restore_bytes + current_bytes + 32*1024*1024:
            raise RuntimeError('Insufficient free space to restore without deleting data')
        self.idle_port()
        with self.locked():
            if unit_value(HOTSPOT, 'ActiveState', False) == 'active' and record['hotspot']:
                run('sudo', '-n', 'systemctl', 'stop', HOTSPOT)
            if self.unit.exists():
                run('systemctl', '--user', 'stop', WEB)
                run('systemctl', '--user', 'disable', WEB)
            # No recursive deletion: move displaced files aside for recovery.
            displaced = backup/('displaced-'+uuid.uuid4().hex[:8])
            displaced.mkdir()
            if (backup/'old-app').exists():
                if self.target.exists():
                    self.target.rename(displaced/'app')
                shutil.copytree(backup/'old-app', self.target)
                # Keep measurements/settings made since deployment, never silently rewind them.
                current_data = displaced/'app/control_data'
                if current_data.exists():
                    if (self.target/'control_data').exists():
                        (self.target/'control_data').rename(displaced/'old-control-data')
                    shutil.copytree(current_data, self.target/'control_data')
            elif not record['old_app'] and self.target.exists():
                self.target.rename(displaced/'app')
            if self.unit.exists():
                self.unit.rename(displaced/'web.service')
            if record['old_unit']:
                shutil.copy2(backup/'web.service', self.unit)
            if record['hotspot']:
                for name, path in SYSTEM_FILES.items():
                    run('sudo', '-n', 'install', '-m', '755' if name.endswith('.py') else '644', str(backup/name), str(path))
                run('sudo', '-n', 'systemctl', 'daemon-reload')
            run('systemctl', '--user', 'daemon-reload')
            if record['old_unit']:
                run('systemctl', '--user', 'enable' if record['old_enabled'] else 'disable', WEB)
            if record['old_active']:
                run('systemctl', '--user', 'start', WEB)
                self.wait_ready(record['old_port'])
            if record['hotspot_active']:
                run('sudo', '-n', 'systemctl', 'start', HOTSPOT)
                if unit_value(HOTSPOT, 'ActiveState', False) != 'active':
                    raise RuntimeError('Restored hotspot service did not start; backups retained')
            record['status'] = 'rolled-back'
            self.write_record(backup, record)
            print(f'Rollback complete. Displaced files retained at {displaced}; runtime data preserved where compatible.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['check', 'install', 'verify', 'rollback'])
    parser.add_argument('backup_id', nargs='?')
    parser.add_argument('--confirm-idle', action='store_true')
    parser.add_argument('--allow-network-restart', action='store_true')
    parser.add_argument('--port', type=int, choices=[80, 8080], default=80)
    args = parser.parse_args()
    deployment = Deployment(Path.home(), Path(__file__).resolve().parent.parent)
    try:
        if args.command == 'check':
            info = deployment.check()
            print(f'CHECK OK: existing HTTP={info["port"]}; hotspot installed={info["hotspot"]}; bundle files={len(info["files"])}')
        elif args.command == 'verify':
            deployment.environment()
            deployment.verify(args.port)
        elif args.command == 'install':
            deployment.install(args.confirm_idle, args.allow_network_restart)
        else:
            deployment.rollback(args.backup_id or '', args.confirm_idle, args.allow_network_restart)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f'BLOCKED/FAILED: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
