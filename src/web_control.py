"""LAN DLP console. Uses only stdlib and the project's existing Pillow dependency."""
import fcntl
import hashlib
import io
import ipaddress
import json
import math
import os
from pathlib import Path
import secrets
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from PIL import Image
from image_preview import get_image, pattern, render_image, verify_preview
from app_settings import MAX_EXPOSURE_SECONDS, Settings
from network_settings import SavedWifi
from network_preferences import NetworkPreferences
from ota_update import Updater, installed_version
from exposure_history import ExposureHistory, history_response, StorageError
from machine_status import MachineStatus
from camera_session import CameraSession, local_access, observation_options
from camera_process import CameraProcess
from vision_alignment import VisionAlignment
from exposure_recording import RecordedJob, recording_options
from exposure_matrix import MatrixJob, preview_plan, confirmed_plan

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'control_data'
DATA.mkdir(exist_ok=True)
Image.MAX_IMAGE_PIXELS = 16000000
TOKEN = secrets.token_urlsafe(32)
lock = threading.Lock()
camera = CameraSession(lock, CameraProcess())
process = None
logfile = None
started = 0
stopped = False
duration = 0
task_kind = 'exposure'
diagnostic = None
settings = Settings(DATA/'settings.json')
network = SavedWifi(enabled=os.environ.get('DLP_ALLOW_WIFI_SWITCH') == '1',
                    preferences=NetworkPreferences(DATA/'network.json'))
ota = Updater(ROOT, enabled=os.environ.get('DLP_ALLOW_OTA') == '1')
history = None
metrics = MachineStatus(DATA)


def get_history():
    global history
    if history is None:
        history = ExposureHistory(DATA/'history.sqlite3')
    return history


class ExposureWindow:
    """One read-only, non-blocking signal channel for a single projection."""
    def __init__(self):
        self.reader, self.writer = os.pipe()
        os.set_blocking(self.reader, False)
        os.set_blocking(self.writer, False)
        self.state = 'waiting'

    def phase(self):
        if self.state == 'ended':
            return self.state
        try:
            events = os.read(self.reader, 8)
        except BlockingIOError:
            return self.state
        self.state = 'active' if events == b'H' else 'ended'
        return self.state

    def close(self):
        self.state = 'ended'
        os.close(self.reader)
        if self.writer is not None:
            os.close(self.writer)
            self.writer = None


def watch_exposure(worker, window=None):
    worker.wait()
    with lock:
        if window is not None:
            window.close()
        if process is worker:
            camera.observer = None
            status()  # Persist completion even after the browser is closed.


def launch(image, meta, seconds, pwm, signal_window=False, recording=None):
    """Start one bounded job under the task lock, including calibration targets."""
    global process, logfile, task_kind, diagnostic, started, stopped, duration
    image.save(DATA/'pattern.png')
    job = dict(seconds=seconds, frames=round(seconds*60), pwm=pwm, image=str(DATA/'pattern.png'),
               image_meta=meta, calibration=settings.public()['calibration'])
    if recording:
        job['record'] = recording
    (DATA/'job.json').write_text(json.dumps(job))
    if logfile:
        logfile.close()
    get_history().begin(image, job)
    window = None
    try:
        logfile = (DATA/'exposure.log').open('w')
        command = [sys.executable, '-u', str(ROOT/'exposure_worker.py'), str(DATA/'job.json')]
        if signal_window or recording:
            window = ExposureWindow()
            command.append(str(window.writer))
        def spawn():
            try:
                return subprocess.Popen(command, stdout=logfile, stderr=subprocess.STDOUT, cwd=ROOT,
                                        pass_fds=(window.writer,) if window else ())
            finally:
                if window and window.writer is not None:
                    os.close(window.writer)
                    window.writer = None
        process = (RecordedJob(camera.worker, recording, spawn, window.phase, get_history(),
                               get_history().active_id, seconds) if recording else spawn())
    except OSError as exc:
        if window:
            window.close()
        get_history().finish('failed', f'启动失败：{exc}')
        if logfile:
            logfile.close()
        logfile = None
        raise
    task_kind, diagnostic, started, stopped, duration = 'exposure', None, time.monotonic(), False, job['frames']/60
    if recording:
        process.start()
    threading.Thread(target=watch_exposure, args=(process, window), daemon=True).start()
    return process, window


def vision_acquire(target, manual, options, owned):
    """An explicit request starts at most one exposure. Never retry or extend it."""
    worker = camera.worker
    def authorized():
        with lock:
            return bool(owned())
    try:
        # Observe the previous capture's thermal cooldown before a new dark frame.
        if options and (options[0] != 'codes' or options[3]):
            delay = worker.next_frame - time.monotonic()
            if 0 < delay <= 1:
                time.sleep(delay)
        dark = worker.capture(dict(purpose='vision_dark' if options else 'vision_frame', manual=manual),
                              guard=authorized)
        if not dark or not dark.get('device'):
            raise RuntimeError('无法确认相机身份或会话已结束')
        device = dark['device']
        if not options:
            return dark['frame'], device, None
        stage, seconds, pwm, expected = options
        if expected and device != expected:
            raise ValueError('相机已更换，请重新标定')
        meta = dict(source='vision', stage=stage, canvas=list(target.size),
                    sha256=hashlib.sha256(target.tobytes()).hexdigest())
        with lock:
            state = status()
            if (not owned() or state['active'] or state['maintenance'] or state['history_error']
                    or network.configuration_pending() or not worker.running()):
                raise RuntimeError('设备状态变化，本轮未启动')
            job, window = launch(target, meta, seconds, pwm, True)

        def phase():
            with lock:
                if not owned() or process is not job or stopped or job.poll() is not None:
                    return 'ended'
                return window.phase()

        end = time.monotonic()+48
        while phase() == 'waiting' and time.monotonic() < end:
            time.sleep(.015)
        if phase() != 'active':
            raise RuntimeError('未检测到本轮有效投影窗口')
        light = worker.capture(dict(purpose='vision_frame', manual=manual), guard=lambda: phase() == 'active')
        if not light or light['device'] != device or light['camera_settings'] != dark['camera_settings']:
            raise RuntimeError('未在投影窗口内取得匹配帧，请检查相机曝光时间与同步')
        try:
            code = job.wait(timeout=seconds+15)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError('标定投影未正常结束') from exc
        with lock:
            if code or stopped or not owned() or status()['history_error']:
                raise RuntimeError('本轮标定已停止或投影失败')
        return light['frame'], device, dark['frame']
    finally:
        worker.release()


vision = VisionAlignment(DATA/'vision.json', acquire=vision_acquire if os.environ.get('DLP_ALLOW_VISION') == '1' else None)


def launch_matrix(specification):
    global process, logfile, task_kind, diagnostic, started, stopped, duration
    if logfile:
        logfile.close()
    logfile = (DATA/'exposure.log').open('w')
    output = logfile
    def spawn(image, job):
        image.save(DATA/'pattern.png')
        progress_path = DATA/'matrix-progress.json'
        expected = dict(id=job['matrix']['id'], group=job['matrix']['group']['index'])
        progress_path.write_text(json.dumps(dict(expected, completed=[])), encoding='utf-8')
        (DATA/'job.json').write_text(json.dumps(dict(job, image=str(DATA/'pattern.png'),
                                                   matrix_progress=str(progress_path))))
        child = subprocess.Popen([sys.executable, '-u', str(ROOT/'exposure_worker.py'), str(DATA/'job.json')],
                                 stdout=output, stderr=subprocess.STDOUT, cwd=ROOT)
        def read_progress():
            try:
                value = json.loads(progress_path.read_text(encoding='utf-8'))
                return value if isinstance(value, dict) and all(value.get(k)==v for k,v in expected.items()) else {}
            except (OSError, ValueError):
                return {}
        child.matrix_status = read_progress
        return child
    process = MatrixJob(specification, spawn, get_history(), settings.public()['calibration'])
    task_kind, diagnostic, started, stopped = 'matrix', None, time.monotonic(), False
    duration = specification['total_seconds']
    process.start()
    threading.Thread(target=watch_exposure, args=(process,), daemon=True).start()


def status():
    global logfile, diagnostic
    code = process.poll() if process else None
    active = process is not None and code is None
    log_path = DATA / ('diagnostic.log' if task_kind == 'diagnostic' else 'exposure.log')
    log = log_path.read_text(errors='replace')[-7000:] if log_path.exists() else ''
    phase = '准备中' if active else '就绪'
    if active and 'EXPOSING' in log:
        phase = '曝光中'
    if active and stopped:
        phase = '正在停止'
    if process and not active:
        phase = '已停止' if stopped else ('已完成' if code == 0 else '失败，请查看日志')
    if isinstance(process, (RecordedJob, MatrixJob)):
        phase = process.phase
        if process.error:
            log += '\n'+process.error
    if task_kind == 'diagnostic':
        phase = '自检中（不曝光）' if active else ('自检已停止' if stopped else '自检完成')
        if not active and process:
            result_path = DATA / 'diagnostic.json'
            try:
                diagnostic = json.loads(result_path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                diagnostic = dict(ok=False, error='自检未生成结果，请查看日志', checks={})
            if code != 0 or stopped:
                diagnostic['ok'] = False
                diagnostic['error'] = diagnostic.get('error') or '自检被停止或异常退出，请查看日志'
    if logfile and not active:
        logfile.close()
        logfile = None
    history_error = ''
    if history is not None and history.active_id and not active:
        try:
            history.finish('stopped' if stopped else 'completed' if code == 0 else 'failed',
                           process.error if isinstance(process, (RecordedJob, MatrixJob)) else
                           '' if stopped or code == 0 else f'曝光进程退出：{code}')
        except (OSError, StorageError) as exc:
            history_error = f'历史结果保存失败：{exc}'
    ota_state = ota.status()
    return dict(active=active, phase=phase, elapsed=round(time.monotonic()-started,1) if active else 0,
                seconds=duration, log=log, service_online=True, task_kind=task_kind,
                hardware=diagnostic, network_preferences=network.preferences.public(),
                version=installed_version(ROOT), maintenance=ota_state['busy'], ota=ota_state,
                history_error=history_error, matrix=process.progress() if isinstance(process, MatrixJob) else None)


PRIVATE_LANS = tuple(ipaddress.IPv4Network(block) for block in
                     ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))


def camera_access(handler):
    """Opt in per installation. Never infer client identity from proxy headers."""
    peer = handler.client_address[0]
    authority = handler.headers.get('Host', '').lower()
    origin = handler.headers.get('Origin')
    scheme = 'https' if handler.credentials_encrypted() else 'http'
    if origin is not None and origin.lower() != f'{scheme}://{authority}':
        raise PermissionError('请通过同一控制台页面访问相机')
    if peer == '127.0.0.1':
        local_access(handler)
        return 'local'
    try:
        network = ipaddress.IPv4Network((DATA/'camera-lan.txt').read_text(encoding='ascii').strip())
        local_ip, port = handler.connection.getsockname()[:2]
        hostname = socket.gethostname().lower().partition('.')[0]
        host, _, suffix = authority.partition(':')
        if (any(network.subnet_of(block) for block in PRIVATE_LANS)
                and ipaddress.IPv4Address(peer) in network
                and ipaddress.IPv4Address(local_ip) in network
                and host in (local_ip, hostname, hostname+'.local')
                and (not suffix or suffix == str(port))):
            return 'lan'
    except (OSError, ValueError):
        pass
    raise PermissionError('当前网络未开放相机，请使用已授权的局域网地址或 SSH 本地转发')


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def credentials_encrypted(self):
        # Informational only: HTTP onboarding is allowed when network writes
        # are explicitly enabled. Never trust proxy headers to claim TLS.
        return isinstance(self.connection, ssl.SSLSocket)

    def network_status(self, result=None):
        result = dict(network.status() if result is None else result)
        result['credential_transport'] = self.credentials_encrypted()
        result['can_add'] = bool(result.get('can_add'))
        return result

    def send(self, code, data, mime='application/json; charset=utf-8', image_meta=None):
        if isinstance(data, dict):
            data = json.dumps(data, ensure_ascii=False).encode()
        elif isinstance(data,str):
            data = data.encode()
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        if image_meta is not None:
            self.send_header('X-Image-Meta', json.dumps(image_meta, ensure_ascii=True))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/':
            self.send(200,(ROOT/'control.html').read_text(encoding='utf-8').replace('__TOKEN__',TOKEN),'text/html; charset=utf-8')
        elif self.path == '/api/camera/status':
            if self.headers.get('X-Control-Token') != TOKEN:
                return self.send(403, {'error':'请刷新页面后重试'})
            try:
                access = camera_access(self)
            except PermissionError as exc:
                return self.send(403, {'error':str(exc)})
            return self.send(200, dict(simulation=False, access=access, active=camera.inflight or camera.worker.running(),
                                       alignment_enabled=bool(vision.acquire), recording_supported=True))
        elif self.path == '/api/status':
            with lock:
                self.send(200,status())
        elif self.path == '/api/settings':
            with lock:
                self.send(200, settings.public())
        elif self.path == '/api/machine' or self.path.split('?', 1)[0] == '/api/history' or self.path.startswith('/api/history/'):
            if self.headers.get('X-Control-Token') != TOKEN:
                self.send(403, {'error': '请刷新页面后重试'})
                return
            try:
                if self.path == '/api/machine':
                    self.send(200, dict(metrics.read(), host='树莓派'))
                else:
                    with lock:
                        status()
                        data, mime = history_response(get_history(), self.path)
                        self.send(200, data, mime)
            except FileNotFoundError as exc:
                self.send(404, {'error': str(exc)})
            except (ValueError, OSError, StorageError) as exc:
                self.send(400, {'error': str(exc)})
        elif self.path == '/api/ota':
            if self.headers.get('X-Control-Token') != TOKEN:
                self.send(403, {'error': '请刷新页面后重试'})
                return
            with lock:
                self.send(200, ota.status())
        elif self.path in ('/api/network', '/api/network/addresses'):
            if self.headers.get('X-Control-Token') != TOKEN:
                self.send(403, {'error': '请刷新页面后重试'})
                return
            with lock:
                if (process and process.poll() is None) or ota.status()['busy']:
                    self.send(409, {'error': '任务运行中，暂不查询网络'})
                else:
                    self.send(200, network.access_addresses() if self.path.endswith('/addresses') else self.network_status())
        else:
            self.send(404,{'error':'Not found'})

    def do_POST(self):
        global process, logfile, started, stopped, duration, task_kind, diagnostic
        if self.headers.get('X-Control-Token') != TOKEN:
            self.send(403,{'error':'请刷新页面后重试'})
            return
        try:
            length = int(self.headers.get('Content-Length','0'))
            if self.path.startswith('/api/camera/'):
                camera_access(self)
                if not 0 <= length <= (16384 if self.path == '/api/camera/vision' else 2048):
                    raise ValueError('相机请求过大')
            if self.path.startswith(('/api/network/', '/api/ota/')):
                if not 0 <= length <= 4096:
                    raise ValueError('新增网络请求过大')
            if length < 0 or length > 12000000:
                raise ValueError('上传内容过大（上限 12 MB）')
            payload = json.loads(self.rfile.read(length) or b'{}')
            if not isinstance(payload, dict):
                raise ValueError('请求必须为 JSON 对象')
            if self.path == '/api/camera/observe':
                result = camera.observe(payload, self.client_address[0])
                return self.send(200, result)
            if self.path.startswith('/api/camera/'):
                def unavailable():
                    return ((process is not None and process.poll() is None) or
                            ota.status()['busy'] or network.configuration_pending())
                if self.path == '/api/camera/vision':
                    return self.send(200, vision.dispatch(camera, payload, unavailable, self.client_address[0]))
                result = camera.dispatch(self.path, payload, unavailable, peer=self.client_address[0])
                return self.send(200,result)
            if self.path in ('/api/start','/api/preview') and any(key in payload for key in ('alignment','pose','camera','matrix','alignment_id')):
                raise ValueError('实机自动对位曝光尚未通过验收')
            options = None
            recording = None
            if self.path in ('/api/start', '/api/preview', '/api/matrix/preview', '/api/matrix/start') and 'vision_photo' in payload:
                camera_access(self)
            if self.path == '/api/start' and 'observe' in payload:
                camera_access(self)
                options = observation_options(payload)
            if self.path == '/api/start' and 'record' in payload:
                camera_access(self)
            with lock:
                if self.path == '/api/stop':
                    if 'vision_session' in payload and (not camera.owner or camera.owner != payload['vision_session']
                                                        or camera.peer != self.client_address[0]):
                        raise PermissionError('标定会话已结束，未停止其他任务')
                    camera.revoke()
                elif self.path in ('/api/start','/api/diagnose','/api/settings','/api/matrix/start') or self.path.startswith(('/api/ota/','/api/network/')):
                    if process and process.poll() is None:
                        raise RuntimeError('已有任务正在运行')
                    camera.before_task()
                if self.path not in ('/api/stop', '/api/preview') and ota.status()['busy']:
                    raise RuntimeError('OTA 更新维护中，暂时禁止曝光和修改设置；若长期无进展，请通过 SSH 检查')
                if self.path == '/api/history/delete':
                    if payload.get('confirm') is not True:
                        raise ValueError('请确认删除')
                    status()
                    self.send(200, get_history().delete(payload.get('id')))
                    return
                if self.path in ('/api/ota/check', '/api/ota/install'):
                    if process and process.poll() is None:
                        raise RuntimeError('请先结束曝光或自检，再检查或安装更新')
                    if network.configuration_pending():
                        raise RuntimeError('网络设置尚未应用，请等待联网稳定后更新')
                    self.send(200, ota.check() if self.path.endswith('/check') else ota.install(payload))
                    return
                if self.path in ('/api/settings', '/api/network/connect', '/api/network/add', '/api/network/scan', '/api/network/configure'):
                    if process and process.poll() is None:
                        self.send(409, {'error': '请先结束曝光或自检再修改设置／网络'})
                        return
                    if self.path == '/api/settings':
                        result = settings.update(payload)
                    elif self.path == '/api/network/add':
                        result = network.add(payload)
                    elif self.path == '/api/network/scan':
                        result = network.scan(payload)
                    elif self.path == '/api/network/configure':
                        result = self.network_status(network.configure(payload))
                    else:
                        result = self.network_status(network.connect(payload))
                    self.send(200, result)
                    return
                if self.path == '/api/stop':
                    if process and process.poll() is None:
                        stopped = True
                        process.terminate()
                    self.send(200,status())
                    return
                if self.path == '/api/preview':
                    output = io.BytesIO()
                    image, meta = render_image(payload)
                    vision.annotate(payload, image, meta, self.client_address[0])
                    image.save(output,format='PNG')
                    self.send(200,output.getvalue(),'image/png', image_meta=meta)
                    return
                if self.path == '/api/matrix/preview':
                    self.send(200, preview_plan(payload, vision, self.client_address[0], settings.public()['calibration']))
                    return
                if self.path not in ('/api/start', '/api/diagnose', '/api/matrix/start'):
                    self.send(404,{'error':'Not found'})
                    return
                if process and process.poll() is None:
                    self.send(409,{'error':'已有任务正在运行'})
                    return
                previous = status()  # Finalize before replacing the worker/result code.
                if previous['history_error']:
                    raise RuntimeError(previous['history_error'])
                if network.configuration_pending():
                    self.send(409, {'error': '网络开关设置尚未应用，请先在设置页确认网络状态'})
                    return
                if self.path == '/api/matrix/start':
                    launch_matrix(confirmed_plan(payload, vision, self.client_address[0], settings.public()['calibration']))
                    self.send(200, status())
                    return
                if self.path == '/api/diagnose':
                    if logfile:
                        logfile.close()
                    (DATA/'diagnostic.json').unlink(missing_ok=True)
                    diagnostic = None
                    logfile = (DATA/'diagnostic.log').open('w')
                    process = subprocess.Popen([sys.executable, '-u', str(ROOT/'check_startup.py'),
                                                '--result', str(DATA/'diagnostic.json')],
                                               stdout=logfile, stderr=subprocess.STDOUT, cwd=ROOT)
                    task_kind = 'diagnostic'
                    started = time.monotonic()
                    stopped = False
                    duration = 0
                    self.send(200, status())
                    return
                seconds = float(payload.get('seconds',10))
                pwm = int(payload.get('pwm',100))
                if not math.isfinite(seconds) or not 0.1 <= seconds <= MAX_EXPOSURE_SECONDS:
                    raise ValueError(f'曝光时间必须为 0.1–{MAX_EXPOSURE_SECONDS} 秒')
                if not 0 <= pwm <= 1023:
                    raise ValueError('PWM 必须为 0–1023')
                image, meta = render_image(payload)
                verify_preview(payload, meta)
                vision.verify(payload, image, meta, self.client_address[0])
                recording = recording_options(payload, settings.public()['defaults'])
                _, window = launch(image, meta, seconds, pwm, bool(options), recording)
                result = status()
                if options and window and result['active']:
                    result['observer'] = camera.bind_observer(options, self.client_address[0], window.phase)
            self.send(200,result)
        except PermissionError as exc:
            self.send(403, {'error': str(exc)})
        except RuntimeError as exc:
            self.send(409, {'error': str(exc)})
        except (ValueError,TypeError,OverflowError,KeyError,OSError,StorageError,Image.DecompressionBombError) as exc:
            self.send(400,{'error':str(exc)})


def shutdown(signum, frame):
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            process.kill()
    camera.worker.release()
    raise SystemExit(0)


def make_http_server(port=80, host='0.0.0.0'):
    try:
        server = ThreadingHTTPServer((host, port), Handler)
    except PermissionError as exc:
        raise PermissionError(
            f'无法绑定 HTTP 端口 {port}：请按 deploy/README.md 配置 authbind 并更新用户服务；不要用 root 运行网页服务。'
        ) from exc
    server.daemon_threads = True
    return server


def make_tls_server(cert, key, port=8443, host='0.0.0.0'):
    if not cert and not key:
        return None
    if not cert or not key:
        raise ValueError('DLP_TLS_CERT 与 DLP_TLS_KEY 必须同时设置')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile=cert, keyfile=key)
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    return server


if __name__ == '__main__':
    instance_lock = (DATA/'server.lock').open('w')
    fcntl.flock(instance_lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
    signal.signal(signal.SIGTERM,shutdown)
    signal.signal(signal.SIGINT,shutdown)
    # Bind the privileged HTTP port before starting any threads (authbind).
    server = None
    try:
        server = make_http_server()
        tls_server = make_tls_server(os.environ.get('DLP_TLS_CERT'), os.environ.get('DLP_TLS_KEY'),
                                     int(os.environ.get('DLP_TLS_PORT', '8443')))
    except (OSError, ValueError) as exc:
        if server:
            server.server_close()
        raise SystemExit(f'OpenDLP 启动失败：{exc}') from exc
    if tls_server:
        threading.Thread(target=tls_server.serve_forever, daemon=True).start()
        print(f'OpenDLP HTTPS console listening on port {tls_server.server_port}', flush=True)
    print(f'OpenDLP console listening on port {server.server_port}',flush=True)
    server.serve_forever()
