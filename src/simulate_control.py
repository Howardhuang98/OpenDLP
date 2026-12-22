"""Loopback-only UI simulator; synthetic camera, optional FFmpeg video encoding."""
import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import math
from pathlib import Path
import secrets
import threading
import time

from PIL import Image
from image_preview import render_image, verify_preview
from app_settings import MAX_EXPOSURE_SECONDS, Settings, SimulatedNetwork
from simulated_ota import SimulatedOTA
from exposure_history import ExposureHistory, history_response, StorageError
from machine_status import MachineStatus
from camera_session import CameraSession, local_access, observation_options
from simulated_camera import SimulatedCamera
from vision_alignment import VisionAlignment
from exposure_recording import RecordedJob, SimulatedProjection, recording_options
from exposure_matrix import MatrixJob, preview_plan, confirmed_plan

ROOT = Path(__file__).resolve().parent
MAX_BODY = 12000000


class Simulation:
    PREPARE = 1.0
    TRANSFER = 0.7
    CLEANUP = 0.5
    DIAGNOSE = 2.0

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.active = False
        self.kind = 'exposure'
        self.started = None
        self.duration = 0
        self.hardware = None
        self.image_meta = None
        self.phase = '模拟待机'
        self.log = '[模拟] 未连接任何硬件；所有运行结果仅用于界面演示。'
        self.history = None
        self.history_result = 'completed'
        self.calibration = None
        self.vision = VisionAlignment(simulation=True)
        self.recording = None
        self.record_camera = SimulatedCamera()

    def status(self):
        if self.recording is not None:
            job = self.recording
            self.active = job.poll() is None
            self.phase = '模拟 · '+job.phase
            history_error = ''
            if not self.active and self.history.active_id:
                try:
                    self.history.finish('failed' if job.error else 'stopped' if job.cancel.is_set() else 'completed', job.error)
                except (OSError, StorageError) as exc:
                    history_error = str(exc)
            return dict(simulation=True, active=self.active, phase=self.phase,
                        elapsed=round(self.clock()-self.started, 1) if self.active else 0,
                        seconds=self.duration, remaining=0, log=self.log+'\n'+job.error,
                        service_online=True, task_kind=self.kind, hardware=self.hardware,
                        image_meta=self.image_meta, history_error=history_error,
                        matrix=job.progress() if isinstance(job, MatrixJob) else None)
        elapsed = max(0, self.clock() - self.started) if self.started is not None else 0
        exposure_elapsed = max(0, elapsed - self.PREPARE - self.TRANSFER)
        remaining = 0
        if self.active:
            if self.kind == 'diagnostic':
                if elapsed >= self.DIAGNOSE:
                    self.active = False
                    self.phase = '模拟自检完成'
                    self.hardware = dict(ok=True, simulated=True,
                        checked_at=datetime.now(timezone.utc).isoformat(),
                        startup_seconds=self.DIAGNOSE,
                        checks={'初始化': '模拟通过', 'I²C / SPI / GPIO': '未访问硬件',
                                '光输出': '未检测；模拟结果不能证明设备正常'})
                    self.log += '\n[模拟] 自检演示完成，没有进行硬件检测。'
                else:
                    self.phase = '模拟自检中（无硬件）'
            else:
                if elapsed < self.PREPARE:
                    phase = '模拟初始化'
                elif elapsed < self.PREPARE + self.TRANSFER:
                    phase = '模拟传图'
                elif exposure_elapsed < self.duration:
                    phase = '模拟曝光中'
                    remaining = round(self.duration - exposure_elapsed, 1)
                elif exposure_elapsed < self.duration + self.CLEANUP:
                    phase = '模拟清理'
                else:
                    phase = '模拟已完成'
                    self.active = False
                if phase != self.phase:
                    self.phase = phase
                    self.log += '\n[模拟] ' + phase
        history_error = ''
        if not self.active and self.history is not None and self.history.active_id:
            try:
                self.history.finish(self.history_result)
            except (OSError, StorageError) as exc:
                history_error = f'历史结果保存失败：{exc}'
        return dict(simulation=True, active=self.active, phase=self.phase,
                    elapsed=round(elapsed, 1) if self.active else 0,
                    seconds=self.duration, remaining=remaining,
                    log=self.log, service_online=True, task_kind=self.kind,
                    hardware=self.hardware, image_meta=self.image_meta, history_error=history_error)

    def start(self, kind, payload, defaults=None):
        self.status()
        if self.active:
            raise RuntimeError('已有模拟任务正在运行')
        if self.history is not None and self.history.active_id:
            raise RuntimeError('上一条曝光记录尚未保存，请重试')
        duration = 0
        meta = None
        options = recording_options(payload, defaults or {}) if kind == 'exposure' else None
        self.recording = None
        if kind == 'exposure':
            seconds = float(payload.get('seconds', 10))
            pwm_value = float(payload.get('pwm', 100))
            if not math.isfinite(seconds) or not 0.1 <= seconds <= MAX_EXPOSURE_SECONDS:
                raise ValueError(f'曝光时间必须为 0.1–{MAX_EXPOSURE_SECONDS} 秒')
            if not math.isfinite(pwm_value) or not pwm_value.is_integer() or not 0 <= pwm_value <= 1023:
                raise ValueError('PWM 必须为 0–1023 的整数')
            image, meta = render_image(payload)
            verify_preview(payload, meta)
            self.vision.verify(payload, image, meta)
            duration = round(seconds * 60) / 60
            if self.history is not None:
                job = dict(seconds=seconds, frames=round(seconds*60), pwm=int(pwm_value),
                           image_meta=meta, calibration=self.calibration)
                if options:
                    job['record'] = options
                self.history.begin(image, job, simulation=True)
        self.kind = kind
        self.duration = duration
        self.started = self.clock()
        self.hardware = None
        self.image_meta = meta
        self.active = True
        self.history_result = 'completed'
        self.phase = '模拟自检中（无硬件）' if kind == 'diagnostic' else '模拟初始化'
        self.log = '[模拟] ' + self.phase + '；不会调用任何硬件。'
        if kind == 'exposure':
            self.log += f'\n[模拟] 设定 {duration:g} 秒，PWM {int(pwm_value)}；仅演示计时。'
            self.log += f'\n[模拟] 图案 SHA256: {meta["sha256"]}；裁剪: {meta["clipped"]}'
        if options:
            projection = []
            def launch():
                projection.append(SimulatedProjection(duration, self.PREPARE+self.TRANSFER, self.CLEANUP))
                return projection[0]
            self.recording = RecordedJob(self.record_camera, options, launch, lambda: projection[0].phase(),
                                         self.history, self.history.active_id, duration)
            self.recording.start()
            recording = self.recording
            def finish():
                recording.wait()
                with self.lock:
                    if self.recording is recording:
                        self.status()
            threading.Thread(target=finish, daemon=True).start()
        return self.status()

    def start_matrix(self, payload):
        if self.status()['active'] or self.history.active_id:
            raise RuntimeError('请先等待当前任务和历史保存完成')
        specification = confirmed_plan(payload, self.vision, calibration=self.calibration)
        self.recording = MatrixJob(specification,
            lambda image, job: SimulatedProjection(job['seconds'], self.PREPARE+self.TRANSFER, self.CLEANUP),
            self.history, self.calibration, simulation=True)
        self.kind, self.duration, self.started = 'matrix', specification['total_seconds'], self.clock()
        self.hardware, self.image_meta = None, None
        self.log = '[模拟] 同 PWM 同时点亮，按时关闭；不同 PWM 分组执行并归档。'
        self.recording.start()
        return self.status()

    def stop(self):
        if self.recording and self.recording.poll() is None:
            self.recording.terminate()
            return self.status()
        self.status()
        if self.active:
            self.active = False
            self.history_result = 'stopped'
            self.phase = '模拟已停止'
            self.log += '\n[模拟] 已取消模拟任务；没有执行硬件关光操作。'
        return self.status()


class Handler(BaseHTTPRequestHandler):
    def send(self, code, data, mime='application/json; charset=utf-8', image_meta=None):
        if isinstance(data, dict):
            data = json.dumps(data, ensure_ascii=False).encode()
        elif isinstance(data, str):
            data = data.encode()
        self.send_response(code)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if image_meta is not None:
            self.send_header('X-Image-Meta', json.dumps(image_meta, ensure_ascii=True))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/':
            html = (ROOT / 'control.html').read_text(encoding='utf-8')
            html = html.replace('__TOKEN__', self.server.simulation.token)
            html = html.replace('data-mode="hardware"', 'data-mode="simulation"')
            self.send(200, html, 'text/html; charset=utf-8')
        elif self.path == '/api/camera/status':
            if self.headers.get('X-Control-Token') != self.server.simulation.token:
                return self.send(403, {'error':'请刷新页面后重试'})
            return self.send(200,dict(simulation=True,active=self.server.camera.inflight,alignment_enabled=True,recording_supported=True))
        elif self.path == '/api/status':
            with self.server.simulation.lock:
                self.send(200, dict(self.server.simulation.status(), ota=self.server.ota.status(),
                                    maintenance=self.server.ota.status()['busy']))
        elif self.path == '/api/ota':
            if self.headers.get('X-Control-Token') != self.server.simulation.token:
                self.send(403, {'error': '请刷新页面后重试'})
                return
            self.send(200, self.server.ota.status())
        elif self.path == '/api/settings':
            with self.server.simulation.lock:
                self.send(200, self.server.settings.public())
        elif self.path == '/api/machine' or self.path.split('?', 1)[0] == '/api/history' or self.path.startswith('/api/history/'):
            if self.headers.get('X-Control-Token') != self.server.simulation.token:
                self.send(403, {'error': '请刷新页面后重试'})
                return
            try:
                if self.path == '/api/machine':
                    self.send(200, dict(self.server.metrics.read(), host='本机'))
                else:
                    with self.server.simulation.lock:
                        self.server.simulation.status()
                        data, mime = history_response(self.server.history, self.path)
                        self.send(200, data, mime)
            except FileNotFoundError as exc:
                self.send(404, {'error': str(exc)})
            except (ValueError, OSError, StorageError) as exc:
                self.send(400, {'error': str(exc)})
        elif self.path in ('/api/network', '/api/network/addresses'):
            if self.headers.get('X-Control-Token') != self.server.simulation.token:
                self.send(403, {'error': '请刷新页面后重试'})
                return
            with self.server.simulation.lock:
                if self.server.simulation.status()['active'] or self.server.ota.status()['busy']:
                    self.send(409, {'error': '任务运行中，暂不查询网络'})
                else:
                    self.send(200, self.server.network.access_addresses() if self.path.endswith('/addresses') else self.server.network.status())
        else:
            self.send(404, {'error': 'Not found'})

    def do_POST(self):
        sim = self.server.simulation
        # Consume bounded request bodies before returning an error. Closing a
        # Windows socket with unread body bytes can reset the error response.
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if self.path.startswith('/api/camera/') and length > (16384 if self.path == '/api/camera/vision' else 2048):
                raise ValueError('相机请求过大')
            if not 0 <= length <= MAX_BODY:
                raise ValueError('上传内容过大（上限 12 MB）')
            self.connection.settimeout(5)
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError('请求内容不完整')
        except (ValueError, OSError) as exc:
            self.send(400, {'error': str(exc)})
            return
        if self.headers.get('X-Control-Token') != sim.token:
            self.send(403, {'error': '请刷新页面后重试'})
            return
        if self.path not in ('/api/matrix/preview','/api/matrix/start','/api/camera/vision','/api/camera/observe','/api/camera/session','/api/camera/capture','/api/camera/demo','/api/preview', '/api/start', '/api/diagnose', '/api/stop', '/api/settings', '/api/network/connect', '/api/network/add', '/api/network/scan', '/api/network/configure', '/api/ota/check', '/api/ota/install', '/api/history/delete'):
            self.send(404, {'error': 'Not found'})
            return
        try:
            if self.path.startswith('/api/network/') and length > 4096:
                raise ValueError('新增网络请求过大')
            payload = json.loads(body or b'{}')
            if not isinstance(payload, dict):
                raise ValueError('请求必须是 JSON 对象')
            if self.path.startswith('/api/camera/'):
                local_access(self)
                if self.path == '/api/camera/observe':
                    return self.send(200, self.server.camera.observe(payload, self.client_address[0]))
                if self.path == '/api/camera/vision':
                    return self.send(200, sim.vision.dispatch(self.server.camera, payload,
                        lambda: sim.status()['active'] or self.server.ota.status()['busy']))
                result = self.server.camera.dispatch(self.path,payload,
                    lambda: sim.status()['active'] or self.server.ota.status()['busy'])
                return self.send(200,result)
            with sim.lock:
                if self.path == '/api/stop':
                    self.server.camera.revoke()
                elif self.path not in ('/api/preview','/api/matrix/preview','/api/history/delete'):
                    if sim.status()['active']:
                        raise RuntimeError('已有模拟任务正在运行')
                    self.server.camera.before_task()
                if self.path not in ('/api/stop', '/api/preview') and self.server.ota.status()['busy']:
                    raise RuntimeError('模拟 OTA 维护中，暂时禁止曝光和修改设置')
                if self.path == '/api/history/delete':
                    if payload.get('confirm') is not True:
                        raise ValueError('请确认删除')
                    sim.status()
                    self.send(200, self.server.history.delete(payload.get('id')))
                elif self.path in ('/api/ota/check', '/api/ota/install'):
                    if sim.status()['active']:
                        raise RuntimeError('请先结束曝光或自检，再检查或安装更新')
                    self.send(200, self.server.ota.check() if self.path.endswith('/check') else self.server.ota.install(payload))
                elif self.path in ('/api/settings', '/api/network/connect', '/api/network/add', '/api/network/scan', '/api/network/configure'):
                    if sim.status()['active']:
                        raise RuntimeError('请先结束曝光或自检再修改设置／网络')
                    if self.path == '/api/settings':
                        result = self.server.settings.update(payload)
                    elif self.path == '/api/network/add':
                        result = self.server.network.add(payload)
                    elif self.path == '/api/network/scan':
                        result = self.server.network.scan(payload)
                    elif self.path == '/api/network/configure':
                        result = self.server.network.configure(payload)
                    else:
                        result = self.server.network.connect(payload)
                    self.send(200, result)
                elif self.path == '/api/matrix/preview':
                    self.send(200, preview_plan(payload, sim.vision, calibration=self.server.settings.public()['calibration']))
                elif self.path == '/api/matrix/start':
                    sim.calibration = self.server.settings.public()['calibration']
                    self.send(200, sim.start_matrix(payload))
                elif self.path == '/api/preview':
                    output = io.BytesIO()
                    image, meta = render_image(payload)
                    sim.vision.annotate(payload, image, meta)
                    image.save(output, format='PNG')
                    self.send(200, output.getvalue(), 'image/png', image_meta=meta)
                elif self.path == '/api/stop':
                    self.send(200, sim.stop())
                else:
                    kind = 'diagnostic' if self.path == '/api/diagnose' else 'exposure'
                    sim.calibration = self.server.settings.public()['calibration']
                    options = observation_options(payload) if kind == 'exposure' else None
                    result = sim.start(kind, payload, self.server.settings.public()['defaults'])
                    if options:
                        def phase():
                            state = sim.status()
                            if not state['active'] or state['phase']=='模拟清理':
                                return 'ended'
                            return 'active' if state['phase']=='模拟曝光中' else 'waiting'
                        result['observer'] = self.server.camera.bind_observer(options, self.client_address[0], phase)
                    self.send(200, result)
        except PermissionError as exc:
            self.send(403, {'error': str(exc)})
        except ImportError:
            self.send(400, {'error':'相机几何模拟需要安装 NumPy'})
        except RuntimeError as exc:
            self.send(409, {'error': str(exc)})
        except (ValueError, TypeError, OverflowError, OSError, StorageError, Image.DecompressionBombError) as exc:
            self.send(400, {'error': str(exc)})

    def log_message(self, format, *args):
        # Avoid a status-poll log every second during local UI development.
        if args and str(args[1]) not in ('200', '304'):
            super().log_message(format, *args)


class SimulationServer(ThreadingHTTPServer):
    def server_close(self):
        if hasattr(self, 'simulation') and self.simulation.recording:
            self.simulation.recording.terminate()
            self.simulation.recording.wait(timeout=90)
        super().server_close()
        if hasattr(self, 'history'):
            with self.simulation.lock:
                self.history.close()


def make_server(port=8081, simulation=None, settings_path=None, history_path=None):
    server = SimulationServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    server.simulation = simulation if simulation is not None else Simulation()
    if settings_path:
        server.simulation.vision = VisionAlignment(Path(settings_path).with_name('vision.json'), simulation=True)
    server.settings = Settings(settings_path, simulated=True)
    # Simulated profiles are ephemeral, so their preferences are also in memory.
    server.network = SimulatedNetwork()
    server.ota = SimulatedOTA()
    try:
        server.history = ExposureHistory(history_path)
    except (OSError, StorageError):
        server.server_close()
        raise
    server.simulation.history = server.history
    server.metrics = MachineStatus(ROOT)
    server.camera = CameraSession(server.simulation.lock, SimulatedCamera())
    return server


def main():
    parser = argparse.ArgumentParser(description='OpenDLP 本机界面模拟；永不访问硬件')
    parser.add_argument('--port', type=int, default=8081)
    args = parser.parse_args()
    with make_server(args.port, settings_path=ROOT/'simulation_data'/'settings.json',
                     history_path=ROOT/'simulation_data'/'history.sqlite3') as server:
        print(f'OpenDLP SIMULATION ONLY - http://127.0.0.1:{server.server_port}/', flush=True)
        print('No hardware access. Press Ctrl+C to stop.', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
