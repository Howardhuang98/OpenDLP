"""LAN DLP console. Uses only stdlib and the project's existing Pillow dependency."""
import base64
import fcntl
import io
import json
import math
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'control_data'
DATA.mkdir(exist_ok=True)
Image.MAX_IMAGE_PIXELS = 16000000
TOKEN = secrets.token_urlsafe(32)
lock = threading.Lock()
process = None
logfile = None
started = 0
stopped = False
duration = 0
task_kind = 'exposure'
diagnostic = None


def pattern():
    im = Image.new('L', (2560, 1440))
    draw = ImageDraw.Draw(im)
    for x in range(8):
        for y in range(6):
            if (x+y) % 2 == 0:
                draw.rectangle((768+x*128, 336+y*128, 895+x*128, 463+y*128), fill=255)
    draw.rectangle((1276,160,1283,1279), fill=255)
    draw.rectangle((512,716,2047,723), fill=255)
    return im


def get_image(payload):
    if payload.get('image'):
        raw = base64.b64decode(payload['image'], validate=True)
        with Image.open(io.BytesIO(raw)) as source:
            source.load()
            im = source.convert('L')
        if im.width > 2560 or im.height > 1440:
            raise ValueError('图片不得超过 2560×1440；不会自动缩放')
        canvas = Image.new('L', (2560,1440))
        canvas.paste(im, ((2560-im.width)//2, (1440-im.height)//2))
        return canvas
    return pattern()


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
    return dict(active=active, phase=phase, elapsed=round(time.monotonic()-started,1) if active else 0,
                seconds=duration, log=log, service_online=True, task_kind=task_kind,
                hardware=diagnostic)


class Handler(BaseHTTPRequestHandler):
    def send(self, code, data, mime='application/json; charset=utf-8'):
        if isinstance(data, dict):
            data = json.dumps(data, ensure_ascii=False).encode()
        elif isinstance(data,str):
            data = data.encode()
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/':
            self.send(200,(ROOT/'control.html').read_text(encoding='utf-8').replace('__TOKEN__',TOKEN),'text/html; charset=utf-8')
        elif self.path == '/api/status':
            with lock:
                self.send(200,status())
        else:
            self.send(404,{'error':'Not found'})

    def do_POST(self):
        global process, logfile, started, stopped, duration, task_kind, diagnostic
        if self.headers.get('X-Control-Token') != TOKEN:
            self.send(403,{'error':'请刷新页面后重试'})
            return
        try:
            length = int(self.headers.get('Content-Length','0'))
            if length < 0 or length > 12000000:
                raise ValueError('上传内容过大（上限 12 MB）')
            payload = json.loads(self.rfile.read(length) or b'{}')
            with lock:
                if self.path == '/api/stop':
                    if process and process.poll() is None:
                        stopped = True
                        process.terminate()
                    self.send(200,status())
                    return
                if self.path == '/api/preview':
                    output = io.BytesIO()
                    get_image(payload).save(output,format='PNG')
                    self.send(200,output.getvalue(),'image/png')
                    return
                if self.path not in ('/api/start', '/api/diagnose'):
                    self.send(404,{'error':'Not found'})
                    return
                if process and process.poll() is None:
                    self.send(409,{'error':'已有任务正在运行'})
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
                if not math.isfinite(seconds) or not 0.1 <= seconds <= 120:
                    raise ValueError('曝光时间必须为 0.1–120 秒')
                if not 0 <= pwm <= 1023:
                    raise ValueError('PWM 必须为 0–1023')
                get_image(payload).save(DATA/'pattern.png')
                job = dict(seconds=seconds,frames=round(seconds*60),pwm=pwm,image=str(DATA/'pattern.png'))
                (DATA/'job.json').write_text(json.dumps(job))
                if logfile:
                    logfile.close()
                logfile = (DATA/'exposure.log').open('w')
                process = subprocess.Popen([sys.executable,'-u',str(ROOT/'exposure_worker.py'),str(DATA/'job.json')],
                                           stdout=logfile,stderr=subprocess.STDOUT,cwd=ROOT)
                task_kind = 'exposure'
                diagnostic = None
                started = time.monotonic()
                stopped = False
                duration = job['frames']/60
                self.send(200,status())
        except (ValueError,KeyError,OSError,Image.DecompressionBombError) as exc:
            self.send(400,{'error':str(exc)})


def shutdown(signum, frame):
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            process.kill()
    raise SystemExit(0)


if __name__ == '__main__':
    instance_lock = (DATA/'server.lock').open('w')
    fcntl.flock(instance_lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
    signal.signal(signal.SIGTERM,shutdown)
    signal.signal(signal.SIGINT,shutdown)
    server = ThreadingHTTPServer(('0.0.0.0',8080),Handler)
    server.daemon_threads = True
    print('DLP console listening on port 8080',flush=True)
    server.serve_forever()
