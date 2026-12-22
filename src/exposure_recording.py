"""Server-owned exposure recording; no browser polling or camera leases required."""
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from camera_session import validate

MAX_VIDEO_FRAMES = 600
EXPOSURE_MARGIN = 65  # Includes setup, shutdown and post-roll.


def recording_options(payload, defaults):
    if 'record' not in payload:
        return None
    value = payload['record']
    if (not isinstance(value, dict) or set(value) - {'enabled', 'manual'}
            or value.get('enabled') is not True or 'observe' in payload
            or payload.get('source') in ('calibration', 'vision')
            or not payload.get('expected_image_sha256')):
        raise ValueError('请确认图案预览后启用录像')
    validate(dict(purpose='preview', **({'manual': value['manual']} if 'manual' in value else {})))
    if not shutil.which('ffmpeg'):
        raise ValueError('录像需要 FFmpeg，请在树莓派安装 ffmpeg')
    return dict(before=defaults.get('record_before', 5), after=defaults.get('record_after', 5),
                manual=value.get('manual'))


class FrameRecorder:
    """Bounded 640×512 grayscale recording, at most two acquisitions per second.

    Real arrival timestamps are preserved in the MP4, including slow captures.
    Encoding happens after UV is off, on one CPU thread.
    """
    def __init__(self, camera, folder, manual, window_seconds):
        self.camera, self.folder, self.manual = camera, Path(folder), manual
        # Fit the entire job in the existing disk budget, reserving the first frame.
        self.interval = max(.5, window_seconds / (MAX_VIDEO_FRAMES - 1))
        self.ready, self.stop_event = threading.Event(), threading.Event()
        self.frames, self.error = [], ''
        self.started = self.ended = None
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()

    def run(self):
        try:
            while not self.stop_event.is_set():
                if len(self.frames) >= MAX_VIDEO_FRAMES:
                    raise RuntimeError('录像超时')
                tick = time.monotonic()
                report = self.camera.capture(dict(purpose='recording', manual=self.manual),
                                             guard=lambda: not self.stop_event.is_set())
                if report is None:
                    break
                received = time.monotonic()
                original = report.pop('frame')
                try:
                    frame = original.reduce(2)
                    try:
                        frame.save(self.folder / f'{len(self.frames):06d}.jpg', 'JPEG', quality=80)
                    finally:
                        frame.close()
                finally:
                    # Release before sleeping or starting another USB capture.
                    original.close()
                self.frames.append(received)
                if self.started is None:
                    self.started = received
                    self.ready.set()
                delay = max(tick + self.interval, getattr(self.camera, 'next_frame', 0)) - time.monotonic()
                self.stop_event.wait(max(0, delay))
        except Exception as exc:
            self.error = f'录像采集失败：{exc}'
        finally:
            self.ended = time.monotonic()
            try:
                self.camera.release()
            except Exception as exc:
                self.error = self.error or f'相机释放失败：{exc}'
            self.ready.set()

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=12)
        if self.thread.is_alive():
            raise RuntimeError('录像相机未退出')

    def encode(self):
        if not self.frames:
            return None
        lines = ['ffconcat version 1.0']
        for index, tick in enumerate(self.frames):
            end = self.frames[index+1] if index+1 < len(self.frames) else self.ended
            lines += [f'file {index:06d}.jpg', f'duration {max(.04, end-tick):.6f}']
        lines += [f'file {len(self.frames)-1:06d}.jpg']
        (self.folder/'frames.ffconcat').write_text('\n'.join(lines)+'\n', encoding='ascii')
        output = self.folder/'video.mp4'
        result = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'concat', '-safe', '1',
                                 '-i', str(self.folder/'frames.ffconcat'), '-an', '-c:v', 'libx264',
                                 '-threads', '1', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
                                 '-fps_mode', 'vfr', '-movflags', '+faststart', '-fs', '33554432', str(output)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
        if result.returncode or not output.exists() or output.stat().st_size >= 33554432:
            raise RuntimeError('录像编码失败：'+result.stderr.decode(errors='replace')[-300:])
        return output.read_bytes(), dict(format='MP4', width=640, height=512, frames=len(self.frames),
                                         seconds=round(self.ended-self.started, 3), grayscale=True)


class RecordedJob:
    """Process-compatible reservation covering camera startup, pre/post roll and save."""
    def __init__(self, camera, options, launch, phase, history, identity, seconds):
        self.camera, self.options, self.launch, self.exposure_phase = camera, options, launch, phase
        self.history, self.identity, self.seconds = history, identity, seconds
        self.child, self.code, self.error = None, None, ''
        self.phase = '启动录像'
        self.cancel, self.done = threading.Event(), threading.Event()
        self.gate = threading.Lock()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()

    def poll(self):
        return self.code if self.done.is_set() else None

    def wait(self, timeout=None):
        if not self.done.wait(timeout):
            raise subprocess.TimeoutExpired('recorded exposure', timeout)
        return self.code

    def terminate(self):
        with self.gate:
            self.cancel.set()
            if self.child and self.child.poll() is None:
                self.child.terminate()

    def kill(self):
        self.terminate()
        if self.child and self.child.poll() is None:
            self.child.kill()

    def run(self):
        recorder = None
        try:
            with tempfile.TemporaryDirectory(prefix='opendlp-video-') as folder:
                window = 10 + self.options['before'] + self.seconds + EXPOSURE_MARGIN
                recorder = FrameRecorder(self.camera, folder, self.options['manual'], window)
                try:
                    recorder.start()
                    deadline = time.monotonic()+10
                    while not recorder.ready.wait(.025):
                        if self.cancel.is_set():
                            return
                        if time.monotonic() > deadline:
                            raise RuntimeError('录像相机启动超时')
                    if recorder.error or not recorder.frames:
                        raise RuntimeError(recorder.error or '相机未返回录像帧')
                    self.phase = '曝光前录像'
                    end = recorder.started+self.options['before']
                    while time.monotonic() < end and not self.cancel.wait(.025):
                        if recorder.error:
                            raise RuntimeError(recorder.error)
                    with self.gate:
                        if not self.cancel.is_set():
                            if recorder.error:
                                raise RuntimeError(recorder.error)
                            self.child = self.launch()
                    deadline = time.monotonic()+self.seconds+EXPOSURE_MARGIN
                    post_end = None
                    while self.child and not self.cancel.is_set():
                        if recorder.error:
                            raise RuntimeError(recorder.error)
                        phase = self.exposure_phase()
                        code = self.child.poll()
                        if code not in (None, 0):
                            raise RuntimeError(f'曝光进程退出：{code}')
                        if phase == 'ended' or code is not None:
                            if post_end is None:
                                post_end = time.monotonic()+self.options['after']
                            self.phase = '曝光后录像'
                            if time.monotonic() >= post_end:
                                break
                        else:
                            self.phase = '曝光中 · 录像' if phase == 'active' else '准备曝光 · 录像'
                        if time.monotonic() > deadline:
                            raise RuntimeError('曝光窗口超时')
                        self.cancel.wait(.025)
                except Exception as exc:
                    self.error = str(exc)
                finally:
                    if self.child and (self.cancel.is_set() or self.error) and self.child.poll() is None:
                        self.child.terminate()
                    recorder.stop()
                    if self.child:
                        try:
                            child_code = self.child.wait(timeout=15)
                        except subprocess.TimeoutExpired:
                            self.child.kill()
                            child_code = self.child.wait(timeout=3)
                        if child_code and not self.cancel.is_set():
                            self.error = self.error or f'曝光进程退出：{child_code}'
                    self.error = self.error or recorder.error
                    self.phase = '保存录像'
                    encoded = recorder.encode()
                    if encoded:
                        video, metadata = encoded
                        metadata.update(before=self.options['before'], after=self.options['after'],
                                        partial=bool(self.cancel.is_set() or self.error))
                        self.history.save_video(self.identity, video, metadata)
        except Exception as exc:
            self.error = self.error or str(exc)
        finally:
            # Never release the task reservation with a projection child still alive,
            # including an exception while stopping the camera or encoding.
            if self.child and self.child.poll() is None:
                try:
                    self.child.terminate()
                    self.child.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    self.child.kill()
                    self.child.wait(timeout=3)
                except Exception as exc:
                    self.error = self.error or f'曝光进程清理失败：{exc}'
            self.code = 1 if self.error else -15 if self.cancel.is_set() else 0
            self.phase = '录像失败' if self.error else '已停止' if self.cancel.is_set() else '已完成'
            self.done.set()


class SimulatedProjection:
    """Timed projection surrogate, never touches projector hardware."""
    def __init__(self, seconds, prepare=1.7, cleanup=.5):
        self.started, self.seconds = time.monotonic(), seconds
        self.prepare, self.cleanup, self.stopped = prepare, cleanup, False

    def phase(self):
        elapsed = time.monotonic()-self.started
        if self.stopped or elapsed >= self.prepare+self.seconds:
            return 'ended'
        return 'waiting' if elapsed < self.prepare else 'active'

    def poll(self):
        if self.stopped:
            return -15
        return 0 if time.monotonic()-self.started >= self.prepare+self.seconds+self.cleanup else None

    def terminate(self):
        self.stopped = True

    kill = terminate

    def wait(self, timeout=None):
        deadline = time.monotonic()+timeout if timeout is not None else float('inf')
        while self.poll() is None:
            if time.monotonic() > deadline:
                raise subprocess.TimeoutExpired('simulated projection', timeout)
            time.sleep(.025)
        return self.poll()
