"""Application-only OTA from one public GitHub repository; no sudo or shell.

The installed copy of this file is copied outside the web service before launch.
Release contents never supply the installer. Persistent maintenance state fails
closed after interruption; SSH recovery is intentionally required after power loss.
"""
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

REPOSITORY = 'Howardhuang98/elegoo-mars-4-dlp-controller'
API = 'https://api.github.com/repos/' + REPOSITORY
ASSET = 'wise-dlp-update.zip'
WEB = 'dlp-control.service'
INTEGRATION = ('deploy/dlp-control.service', 'src/network/dlp-hotspot.py',
               'src/network/dlp-hotspot.service', 'src/network/install-hotspot.sh')
BUSY = {'queued', 'downloading', 'validating', 'installing', 'verifying', 'rolling_back', 'recovery_required'}
MAX_ZIP = 32 * 1024 * 1024
MAX_EXPANDED = 96 * 1024 * 1024


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r'v?\d{1,6}\.\d{1,6}(?:\.\d{1,6})?', value):
        raise ValueError('版本号必须为 v数字.数字[.数字]，不支持预发行版')
    parts = tuple(map(int, value.lstrip('v').split('.')))
    return parts + (0,) * (3 - len(parts))


def installed_version(root):
    for path in (root/'VERSION', root.parent/'VERSION'):
        if path.is_file():
            value = path.read_text(encoding='utf-8').strip()
            version(value)
            return value
    return 'unknown'


def trusted_url(url):
    value = urllib.parse.urlsplit(url)
    if (value.scheme != 'https' or value.username or value.password or value.port not in (None, 443)
            or value.hostname not in {'api.github.com', 'github.com', 'release-assets.githubusercontent.com',
                                      'objects.githubusercontent.com'}):
        raise ValueError('更新下载地址不在允许的 GitHub HTTPS 域名内')


class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        trusted_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit):
    trusted_url(url)
    request = urllib.request.Request(url, headers={'User-Agent': 'WISE-DLP-OTA',
                                                  'Accept': 'application/vnd.github+json' if url.startswith(API) else 'application/octet-stream'})
    opener = urllib.request.build_opener(Redirects())
    deadline = time.monotonic() + 180
    with opener.open(request, timeout=15) as response:
        trusted_url(response.url)
        content = bytearray()
        while True:
            chunk = response.read(min(65536, limit + 1 - len(content)))
            content.extend(chunk)
            if len(content) > limit:
                raise ValueError('GitHub 响应超过大小限制')
            if time.monotonic() > deadline:
                raise RuntimeError('下载超时，请检查树莓派网络后重试')
            if not chunk:
                return bytes(content)


def latest():
    # GitHub's latest endpoint is authoritative (not publication-list order).
    try:
        release = json.loads(fetch(API + '/releases/latest', 2 * 1024 * 1024))
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        # Verify that the repository still exists and is public. A missing or
        # inaccessible repository must not masquerade as "no releases".
        repository = json.loads(fetch(API, 2 * 1024 * 1024))
        if repository.get('full_name', '').lower() != REPOSITORY.lower() or repository.get('private') is not False:
            raise ValueError('更新仓库不再是预期的公开仓库')
        return None
    if release.get('draft') or release.get('prerelease'):
        raise ValueError('不安装草稿或预发行版')
    tag = release['tag_name']
    version(tag)
    base = f'https://github.com/{REPOSITORY}/releases/download/{tag}/'
    assets = release.get('assets', [])
    for name in (ASSET, ASSET + '.sha256'):
        found = [a for a in assets if a.get('name') == name and a.get('state') == 'uploaded']
        if len(found) != 1 or found[0].get('browser_download_url') != base + name:
            raise ValueError(f'发布 {tag} 缺少有效附件 {name}；请按 OTA 发布指南打包')
        if not 0 < found[0].get('size', 0) <= (MAX_ZIP if name == ASSET else 1024):
            raise ValueError('发布附件大小不符合要求')
    return dict(version=tag, url=base + ASSET, checksum_url=base + ASSET + '.sha256',
                notes=str(release.get('body') or '')[:4000])


def error_message(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return f'GitHub 请求失败（HTTP {exc.code}）；403/429 可能是请求限流，404 请检查公开仓库及发布状态'
    if isinstance(exc, (urllib.error.URLError, TimeoutError)):
        return '无法连接 GitHub：请检查树莓派的联网、DNS、系统时间或稍后重试'
    return str(exc)[:600]


def safe_tree(path):
    if path.is_symlink() or any(p.is_symlink() for p in path.parents):
        raise RuntimeError('更新路径含符号链接，需通过 SSH 人工部署')
    if path.is_dir() and any(p.is_symlink() for p in path.rglob('*')):
        raise RuntimeError('应用目录含符号链接，需通过 SSH 人工部署')


def read_record(path):
    if not path.exists():
        return {'phase': 'idle', 'message': '点击检查更新'}
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(value, dict) or value.get('phase') not in BUSY | {'idle', 'done', 'failed', 'rolled_back'}:
            raise ValueError()
        return value
    except (ValueError, OSError):
        return {'phase': 'recovery_required', 'message': '更新记录损坏；请通过 SSH 检查，禁止继续曝光'}


def write_record(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    with temp.open('w', encoding='utf-8') as stream:
        json.dump(record, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


def validate_archive(data, digest, tag, baseline):
    if len(data) > MAX_ZIP or not re.fullmatch('[0-9a-f]{64}', digest) or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('更新包 SHA256 校验失败，未修改已安装程序')
    files = {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 512 or sum(i.file_size for i in entries) > MAX_EXPANDED:
            raise ValueError('更新包解压大小或文件数量超限')
        for info in entries:
            name = info.filename
            p = PurePosixPath(name)
            mode = info.external_attr >> 16
            if (not p.parts or p.is_absolute() or p.as_posix() != name or '\\' in name or ':' in name
                    or any(part in {'..', '.', 'control_data', 'simulation_data', '__pycache__'} or part.startswith('.') for part in p.parts)
                    or name in files or info.is_dir() or stat.S_ISLNK(mode)
                    or (stat.S_IFMT(mode) not in (0, stat.S_IFREG)) or info.file_size > MAX_ZIP):
                raise ValueError('更新包包含不安全或重复路径')
            if not (name in {'manifest.json', 'VERSION', 'LICENSE', 'README.md', 'CHANGELOG.md'}
                    or (p.parts[0] in {'src', 'deploy', 'docs'} and p.suffix in {'.py', '.html', '.sh', '.service', '.md'})):
                raise ValueError('更新包包含不允许的文件类型')
            files[name] = archive.read(info)
    manifest = json.loads(files.pop('manifest.json'))
    if manifest.get('schema') != 1 or manifest.get('software') != 'WISE DLP' or not isinstance(manifest.get('files'), dict):
        raise ValueError('无效更新清单')
    hashes = manifest['files']
    if set(hashes) != set(files) or any(hashlib.sha256(data).hexdigest() != hashes[name] for name, data in files.items()):
        raise ValueError('更新清单文件校验失败')
    required = {'VERSION', 'LICENSE', 'src/web_control.py', 'src/control.html', 'src/ota_update.py',
                'src/calibration_workflow.py', *INTEGRATION}
    if not required.issubset(files):
        raise ValueError('更新包缺少必要文件')
    if version(files['VERSION'].decode().strip()) != version(tag):
        raise ValueError('更新包版本与 GitHub 标签不一致')
    if set(baseline) != set(INTEGRATION) or any(baseline[name] != hashes[name] for name in INTEGRATION):
        raise ValueError('此版本改变了系统服务或热点组件，请改用 SSH 部署；网页 OTA 仅更新应用')
    return files


def command(*args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=40)
    if result.returncode:
        raise RuntimeError(f'{args[0]} 操作失败（{result.returncode}），请通过 SSH 查看用户服务日志')
    return result.stdout.strip()


def local_status():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open('http://127.0.0.1/api/status', timeout=3) as response:
        result = json.loads(response.read(100000))
    if not isinstance(result, dict) or result.get('simulation') or result.get('active') is not False:
        raise RuntimeError('无法确认硬件空闲，未执行更新')
    return result


def ensure_no_workers(proc_root=Path('/proc')):
    for proc in proc_root.iterdir():
        if not proc.name.isdigit():
            continue
        try:
            args = (proc/'cmdline').read_bytes().split(b'\0')
        except FileNotFoundError:
            continue  # Process exited during inspection.
        except PermissionError:
            raise RuntimeError('无法检查进程是否空闲，请改用 SSH 人工部署') from None
        if any(arg.endswith((b'/exposure_worker.py', b'/check_startup.py')) or
               arg in (b'exposure_worker.py', b'check_startup.py') for arg in args):
            raise RuntimeError('检测到独立硬件任务，禁止更新；请在现场确认任务已结束')


def wait_ready(expected):
    for _ in range(30):
        try:
            result = local_status()
            if result.get('version') == expected:
                return
        except (OSError, ValueError, RuntimeError):
            pass
        time.sleep(1)
    raise RuntimeError('新版本服务启动检查未通过')


class Updater:
    def __init__(self, root, enabled=False, state_dir=None):
        self.root = root
        self.enabled = enabled
        self.instance = uuid.uuid4().hex
        self.directory = state_dir or Path.home()/'.local/state/wise-dlp/ota'
        self.record = self.directory/'status.json'
        self.release = None
        self.checking = False
        self.message = None
        self.mutex = threading.Lock()

    def status(self):
        # Merely importing the web app never creates files or runs commands.
        # Disabling installation must not silently clear interrupted maintenance.
        record = read_record(self.record) if self.record.exists() else {'phase': 'idle'}
        current = installed_version(self.root)
        available = self.release and version(self.release['version']) > version(current)
        return dict(repository=REPOSITORY, current=current, latest=self.release['version'] if self.release else None,
                    instance=self.instance,
                    notes=self.release['notes'] if self.release else '', enabled=self.enabled,
                    busy=self.checking or record['phase'] in BUSY,
                    phase='checking' if self.checking else record['phase'],
                    available=bool(available), transaction=record.get('transaction'),
                    message=('正在检查 GitHub…' if self.checking else self.message or record.get('message') or
                             '尚未启用 OTA；首次 SSH 部署后启用 DLP_ALLOW_OTA=1'))

    def check(self):
        if self.status()['busy']:
            raise RuntimeError('更新任务进行中；若长期无进展，请通过 SSH 检查更新日志')
        with self.mutex:
            self.checking = True
            self.release = None
            self.message = None
        def work():
            try:
                release = latest()
                message = ('仓库尚无正式发布' if release is None else
                           '发现新版本，可确认安装' if version(release['version']) > version(installed_version(self.root)) else '当前已是最新版本（不自动降级）')
                with self.mutex:
                    self.release, self.message = release, message
            except Exception as exc:
                with self.mutex:
                    self.message = error_message(exc)
            finally:
                self.checking = False
        threading.Thread(target=work, daemon=True).start()
        return self.status()

    def install(self, payload):
        if not self.enabled:
            raise PermissionError('OTA 未启用：请先按部署文档通过 SSH 启用 DLP_ALLOW_OTA=1')
        if payload.get('confirm') is not True or not self.release or payload.get('version') != self.release['version']:
            raise ValueError('请先检查更新，并确认安装所选版本')
        if self.status()['busy'] or not self.status()['available']:
            raise RuntimeError('当前不能安装更新，或没有更高版本')
        model = Path('/proc/device-tree/model')
        if sys.platform != 'linux' or os.geteuid() == 0 or not model.is_file() or b'Raspberry Pi' not in model.read_bytes():
            raise RuntimeError('OTA 仅在非 root 用户运行的树莓派上可用')
        if self.root != Path.home()/'dlp-test' or not (self.root/'ota-system.json').is_file():
            raise RuntimeError('请先使用新版 SSH 部署包建立标准安装和 OTA 基线')
        ensure_no_workers()
        for path in (self.root, self.directory):
            safe_tree(path)
        pid = command('systemctl', '--user', 'show', WEB, '--property=MainPID', '--value')
        if pid != str(os.getpid()):
            raise RuntimeError('当前网页不属于标准 dlp-control 用户服务，需 SSH 部署')
        if '$' in str(self.directory):
            raise RuntimeError('OTA 路径包含不支持的字符')
        self.directory.mkdir(parents=True, exist_ok=True)
        if self.directory.stat().st_dev != self.root.stat().st_dev:
            raise RuntimeError('更新备份和应用必须位于同一文件系统')
        identity = uuid.uuid4().hex
        transaction = self.directory/identity
        transaction.mkdir()
        shutil.copy2(Path(__file__), transaction/'worker.py')
        write_record(transaction/'request.json', self.release)
        record = dict(phase='queued', message='准备下载；请勿断电', transaction=identity)
        write_record(self.record, record)
        self.message = None
        try:
            command('systemd-run', '--user', '--collect', '--unit=wise-dlp-ota', '--property=Type=exec',
                    '--property=UMask=0077', '/usr/bin/python3', str(transaction/'worker.py'), '--worker', str(transaction))
        except Exception as exc:
            # A launch timeout is ambiguous. Never unlock exposure unless the
            # external worker is known stopped; retain fail-closed state.
            record.update(phase='recovery_required', message='更新任务启动未获确认，请通过 SSH 检查：' + error_message(exc))
            write_record(self.record, record)
            raise
        return self.status()


def worker(transaction):
    import fcntl
    if sys.platform != 'linux' or os.geteuid() == 0:
        raise RuntimeError('OTA worker 必须以原服务的普通用户运行')
    root = Path.home()/'dlp-test'
    directory = Path.home()/'.local/state/wise-dlp/ota'
    if transaction.parent != directory or not re.fullmatch('[0-9a-f]{32}', transaction.name):
        raise ValueError('无效更新事务路径')
    safe_tree(transaction)
    deployment_dir = directory.parent/'deployments'
    safe_tree(deployment_dir)
    deployment_dir.mkdir(parents=True, exist_ok=True)
    # File lock survives restarting the web service and protects CLI invocation.
    with (directory/'worker.lock').open('a') as stream, (deployment_dir/'deployment.lock').open('a') as deployment_lock:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            fcntl.flock(deployment_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            record = read_record(directory/'status.json')
            if record.get('transaction') == transaction.name:
                record.update(phase='failed', message='SSH 部署任务正在运行，未执行 OTA')
                write_record(directory/'status.json', record)
            return
        apply_update(root, transaction, directory/'status.json')


def apply_update(root, transaction, record_path):
    record = read_record(record_path)
    if record.get('transaction') != transaction.name or record['phase'] != 'queued':
        raise RuntimeError('更新事务已变更，拒绝执行')
    def stage(phase, message):
        record.update(phase=phase, message=message)
        write_record(record_path, record)
    stopped = False
    moved = False
    old_version = installed_version(root)
    backup = transaction/'old-app'
    target = transaction/'new-app'
    try:
        release = json.loads((transaction/'request.json').read_text(encoding='utf-8'))
        tag = release['version']
        if version(tag) <= version(old_version):
            raise ValueError('拒绝安装相同或更旧版本')
        base = f'https://github.com/{REPOSITORY}/releases/download/{tag}/{ASSET}'
        if release['url'] != base or release['checksum_url'] != base + '.sha256':
            raise ValueError('更新来源不符合固定仓库约束')
        stage('downloading', '正在下载更新包，请勿断电')
        checksum = fetch(base + '.sha256', 1024).decode('ascii').strip()
        if not re.fullmatch(r'[0-9a-f]{64}(?:  wise-dlp-update\.zip)?', checksum):
            raise ValueError('校验文件格式错误')
        data = fetch(base, MAX_ZIP)
        stage('validating', '正在校验文件及系统兼容性')
        safe_tree(root)
        baseline = json.loads((root/'ota-system.json').read_text())
        files = validate_archive(data, checksum[:64], tag, baseline)
        for name, content in files.items():
            if name.startswith('src/') and name.endswith('.py'):
                compile(content, name, 'exec')
        needed = sum(len(v) for v in files.values()) + sum(p.stat().st_size for p in (root/'control_data').rglob('*') if p.is_file())
        if shutil.disk_usage(root.parent).free < needed * 2 + 32 * 1024 * 1024:
            raise RuntimeError('磁盘空间不足，保留旧版本及配置需要更多可用空间')
        target.mkdir()
        for name, content in files.items():
            if name.startswith('src/') or name in {'VERSION', 'LICENSE'}:
                dest = target/(name[4:] if name.startswith('src/') else name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(content)
        shutil.copy2(root/'ota-system.json', target/'ota-system.json')
        state = local_status()
        if state.get('maintenance') is not True:
            raise RuntimeError('服务未进入维护模式，取消更新')
        ensure_no_workers()
        stage('installing', '正在安装并重启网页服务；短暂断线属正常，请勿断电')
        # Mark first: even a failed stop must lead to an attempted restart.
        stopped = True
        command('systemctl', '--user', 'stop', WEB)
        root.rename(backup)
        moved = True
        if (backup/'control_data').exists():
            shutil.copytree(backup/'control_data', target/'control_data')
        target.rename(root)
        stage('verifying', '等待新版本网页服务启动')
        command('systemctl', '--user', 'start', WEB)
        wait_ready(files['VERSION'].decode().strip())
        stage('done', '更新完成，请刷新页面；尚未执行硬件自检。旧版本及配置备份已保留')
    except Exception as exc:
        message = error_message(exc)
        try:
            if stopped:
                stage('rolling_back', '更新失败，正在恢复原版本：' + message)
                command('systemctl', '--user', 'stop', WEB)
                if moved:
                    if root.exists():
                        root.rename(transaction/'failed-app')
                    backup.rename(root)
                command('systemctl', '--user', 'start', WEB)
                wait_ready(old_version)
            stage('rolled_back' if stopped else 'failed', ('已恢复原版本。' if stopped else '未更改已安装程序。') + message)
        except Exception as rollback_error:
            stage('recovery_required', '自动恢复未完成，必须通过 SSH 检查。原因：' + message + '；' + error_message(rollback_error))


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] != '--worker':
        raise SystemExit('此模块仅由已安装的网页服务启动；恢复方法见 docs/ota.md')
    worker(Path(sys.argv[2]))
