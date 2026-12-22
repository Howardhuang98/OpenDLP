"""Bounded IPC for the optional Raspberry Pi camera worker."""
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time

CAMERA_PEAK_LIMIT_MIB = 128


def check_camera_peak(peak_kib):
    if peak_kib > CAMERA_PEAK_LIMIT_MIB * 1024:
        raise RuntimeError(f'相机进程峰值 {peak_kib} KiB 超出 {CAMERA_PEAK_LIMIT_MIB} MiB 上限，已停止采集')


def resources(warm=False):
    available = int(next(line for line in Path('/proc/meminfo').read_text().splitlines()
                         if line.startswith('MemAvailable:')).split()[1])//1024
    temp = int(Path('/sys/class/thermal/thermal_zone0/temp').read_text())/1000
    required = 112 if warm else 160
    reasons = []
    if available < required:
        reasons.append(f'可用内存 {available} MiB，采集要求至少 {required} MiB')
    if temp >= 75:
        reasons.append(f'CPU 温度 {temp:.1f}°C，暂停阈值 75°C')
    if reasons:
        raise RuntimeError('；'.join(reasons) + '，已暂停采集')
    flags = subprocess.check_output(['vcgencmd','get_throttled'], timeout=1, text=True)
    if int(flags.partition('=')[2],0) & 15:
        raise RuntimeError('检测到欠压或降频，已暂停采集')
    return available, temp


class CameraProcess:
    def __init__(self):
        self.child = None
        self.next_frame = 0

    def running(self):
        return self.child is not None and self.child.poll() is None

    def release(self):
        p = self.child
        if p is not None:
            p.stdin.close()
            # A rejected header may leave 1.25 MiB of pixels in flight. Close
            # the reader before waiting so a blocked writer can exit.
            p.stdout.close()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=1)
                self.child = None
                raise RuntimeError('相机未正常退出，请检查相机状态')
            self.child = None

    def capture(self, request, guard=None):
        start = time.monotonic()
        try:
            available,temp = resources(guard is not None and self.running())
            if start < self.next_frame:
                raise RuntimeError('请降低采集频率')
            if not self.running():
                self.release()
                self.child = subprocess.Popen(
                    [sys.executable,'-u',str(Path(__file__).with_name('camera_worker.py'))],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    env=dict(os.environ, OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1'), bufsize=0)
                if not select.select([self.child.stdout], [], [], 4)[0]:
                    raise RuntimeError('相机启动超时')
                ready = self.child.stdout.readline(1024)
                if ready != b'READY\n':
                    raise ValueError(json.loads(ready or b'{}').get('error','相机启动失败'))
            p = self.child
            if guard is not None and not guard():
                self.release()
                return None
            message = json.dumps(request).encode()+b'\n'
            if len(message)>2048 or p.stdin.write(message) != len(message):
                raise ValueError('相机请求过大')
            out = bytearray()
            raw = request['purpose'] in ('vision_dark', 'vision_frame', 'recording')
            def read_chunk(limit):
                timeout = start+6-time.monotonic()
                if timeout<=0 or not select.select([p.stdout],[],[],timeout)[0]:
                    raise RuntimeError('相机响应超时')
                chunk = os.read(p.stdout.fileno(), min(limit, 16384))
                if not chunk:
                    raise RuntimeError('相机进程退出或响应异常')
                return chunk
            while b'\n' not in out:
                out.extend(read_chunk(96000-len(out)))
            header, _, pixels = out.partition(b'\n')
            report = json.loads(header)
            if 'error' in report:
                raise ValueError(report['error'])
            check_camera_peak(report['peak_kib'])
            if raw:
                from PIL import Image
                # Fixed-size private binary frame for geometry or opted-in recording.
                while len(pixels) < 1280*1024:
                    pixels.extend(read_chunk(1280*1024-len(pixels)))
                if guard is not None and not guard():
                    self.release()
                    return None
                report['frame'] = Image.frombytes('L', (1280, 1024), bytes(pixels))
            if request['purpose'] not in ('preview', 'vision_dark', 'recording'):
                self.release()
            focus = guard is None and request['purpose'] == 'preview'
            interval_ms = 1000 if temp >= 70 else (100 if focus else 500)
            # CameraSession enforces the focus interval from request start.
            # Keep the existing post-capture cooldown for UV and measurements.
            if not focus:
                self.next_frame = time.monotonic()+(0.95 if temp>=70 else 0.45)
            return dict(report, available_mib=available, temperature=temp,
                        interval_ms=interval_ms,
                        elapsed_ms=round((time.monotonic()-start)*1000,1))
        except Exception as exc:
            try:
                self.release()
            except (RuntimeError, subprocess.TimeoutExpired, OSError) as cleanup:
                raise RuntimeError(f'{exc}；相机释放异常，请检查设备状态') from cleanup
            if isinstance(exc,(RuntimeError,ValueError)):
                raise
            raise RuntimeError('采集不可用，请检查相机与系统监控接口') from exc
