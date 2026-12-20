"""One USB camera. Only an explicit request can acquire a single frame."""
import base64
from contextlib import contextmanager, ExitStack
import io
import json
import os
import select
import sys
import time

from PIL import Image

MODEL = 'MV-CU013-A0UC'
SIZE = (1280, 1024)


def worker_peak_kib():
    # Linux ru_maxrss can include the launcher before exec (OpenCV-loaded web
    # service). VmHWM belongs to this worker's current address space.
    with open('/proc/self/status', encoding='ascii') as status:
        for line in status:
            if line.startswith('VmHWM:'):
                fields = line.split()
                if (len(fields) == 3 and fields[2] == 'kB' and fields[1].isdigit()
                        and int(fields[1]) > 0):
                    return int(fields[1])
                break
    raise ValueError('无法确认相机进程内存峰值，已停止采集')


@contextmanager
def manual_controls(cam, manual):
    """Use volatile GenICam nodes only. Restore even after a partial write or timeout."""
    if manual is None:
        yield
        return
    if (cam.get_string('ExposureAuto') != 'Off' or cam.get_string('GainAuto') != 'Off'
            or cam.get_string('ExposureMode') != 'Timed'):
        raise ValueError('请先将相机设为 Timed 并关闭自动曝光和自动增益')
    exposure = manual['exposure_ms'] * 1000.0  # Aravis uses microseconds
    gain = manual['gain_db']
    original = (cam.get_exposure_time(), cam.get_gain(), cam.get_boolean('AcquisitionFrameRateEnable'))
    try:
        with ExitStack() as restore:
            # A configured stream rate (e.g. 99 fps) can constrain integration time.
            # Acquisition itself remains hardware SingleFrame and request-limited.
            if original[2]:
                restore.callback(cam.set_boolean, 'AcquisitionFrameRateEnable', True)
                cam.set_boolean('AcquisitionFrameRateEnable', False)
            lower, upper = cam.get_exposure_time_bounds()
            lo_gain, hi_gain = cam.get_gain_bounds()
            if not (lower <= exposure <= upper and lo_gain <= gain <= hi_gain):
                raise ValueError('超出相机当前可调范围，请降低曝光时间或增益')
            restore.callback(cam.set_exposure_time, original[0])
            cam.set_exposure_time(exposure)
            restore.callback(cam.set_gain, original[1])
            cam.set_gain(gain)
            if (abs(cam.get_exposure_time()-exposure) > max(10, exposure*.01)
                    or abs(cam.get_gain()-gain) > .5):
                raise ValueError('相机未接受指定的曝光或增益，请检查参数')
            yield
    finally:
        if (abs(cam.get_exposure_time()-original[0]) > 1 or abs(cam.get_gain()-original[1]) > .01
                or cam.get_boolean('AcquisitionFrameRateEnable') != original[2]):
            raise ValueError('相机参数未恢复，请检查设备设置')


def thumbnail(frame):
    # Average each Bayer cell, without allocating RGB or floating-point planes.
    gray = frame.reduce(2)
    for quality in (75, 50, 30, 15):
        result = io.BytesIO()
        gray.save(result, 'JPEG', quality=quality)
        if result.tell() <= 65536:
            return base64.b64encode(result.getvalue()).decode('ascii')
    raise ValueError('小图超出传输预算')


def inspect_frame(frame, purpose, share, points=None):
    report = dict(width=frame.width, height=frame.height, format='BayerGB8',
                  bytes=frame.width*frame.height)
    if purpose in ('markers', 'board'):
        from camera_geometry import locate
        if purpose == 'board' and points is not None:
            from camera_geometry import manual_board_points
            report['points'] = manual_board_points(points)
        else:
            report['points'] = locate(frame, purpose)
    if share or purpose == 'preview':
        jpeg = thumbnail(frame)
        if share:
            report['jpeg'] = jpeg
        else:
            report['encoded_bytes'] = len(jpeg)*3//4-jpeg.count('=')
    return report


class Camera:
    def __init__(self):
        import gi
        gi.require_version('Aravis', '0.8')
        from gi.repository import Aravis
        self.arv = Aravis
        for interface in ('Fake', 'GigEVision'):
            Aravis.disable_interface(interface)
        Aravis.update_device_list()
        devices = [Aravis.get_device_id(i) for i in range(Aravis.get_n_devices())
                   if Aravis.get_device_protocol(i) == 'USB3Vision' and Aravis.get_device_model(i) == MODEL]
        if len(devices) != 1:
            raise ValueError('请连接一台 MV-CU013-A0UC 并检查 USB 权限')
        self.cam = cam = Aravis.Camera.new(devices[0])
        if (cam.get_model_name() != MODEL or tuple(cam.get_region()) != (0, 0, *SIZE)
                or cam.get_pixel_format_as_string() != 'BayerGB8' or cam.get_payload() != SIZE[0]*SIZE[1]):
            raise ValueError('需要全幅 1280 × 1024 BayerGB8，未修改相机设置')
        if cam.get_string('TriggerMode') != 'Off' or 'SingleFrame' not in cam.dup_available_enumerations_as_strings('AcquisitionMode'):
            raise ValueError('需要关闭触发且相机支持单帧模式')

    def capture(self, manual=None):
        with manual_controls(self.cam, manual):
            self.applied = dict(exposure_ms=round(self.cam.get_exposure_time()/1000, 3),
                                gain_db=round(self.cam.get_gain(), 2))
            return self._single_frame()

    def _single_frame(self):
        cam, arv = self.cam, self.arv
        original = cam.get_acquisition_mode()
        try:
            cam.set_acquisition_mode(arv.AcquisitionMode.SINGLE_FRAME)
            if cam.get_acquisition_mode() != arv.AcquisitionMode.SINGLE_FRAME:
                raise ValueError('无法限制单帧采集')
            buf = cam.acquisition(2_000_000)
            if buf is None or buf.get_status() != arv.BufferStatus.SUCCESS:
                raise ValueError('USB 单帧超时或不完整')
            if (buf.get_image_width(), buf.get_image_height()) != SIZE or buf.get_image_pixel_format() != cam.get_pixel_format():
                raise ValueError('采集格式发生变化')
            raw = buf.get_image_data()
            if not isinstance(raw, (bytes, bytearray, memoryview)) or len(raw) != SIZE[0]*SIZE[1]:
                raise ValueError('驱动未返回完整字节缓冲')
            return Image.frombytes('L', SIZE, raw)
        finally:
            try:
                cam.stop_acquisition()
            finally:
                cam.set_acquisition_mode(original)
                if cam.get_acquisition_mode() != original or cam.get_string('TriggerMode') != 'Off':
                    raise ValueError('相机状态恢复失败，请检查')


def main():
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.nice(8)
    start = time.monotonic()
    camera = Camera()
    print('READY', flush=True)
    idle = 4
    while time.monotonic()-start < 300 and select.select([sys.stdin], [], [], idle)[0]:
        line = sys.stdin.readline(2048)
        if not line:
            return
        request = json.loads(line)
        tick = time.monotonic()
        cpu = time.process_time()
        frame = camera.capture(request.get('manual'))
        received = time.monotonic()
        raw = request['purpose'] in ('vision_dark', 'vision_frame', 'recording')
        idle = 55 if request['purpose'] == 'vision_dark' else 4
        if raw:
            result = dict(device=camera.cam.get_device_serial_number())
            pixels = frame.tobytes()
        else:
            result = inspect_frame(frame, request['purpose'], request['share'], request.get('points'))
        del frame
        if request['purpose'] in ('board','markers'):
            from camera_geometry import analyze
            analyze(result, request, camera.cam.get_device_serial_number())
        result.update(camera_settings=camera.applied,
                      capture_ms=round(1000*(received-tick), 1),
                      cpu_ms=round(1000*(time.process_time()-cpu), 1),
                      peak_kib=worker_peak_kib())
        print(json.dumps(result), flush=True)
        if raw:
            sys.stdout.buffer.write(pixels)
            sys.stdout.buffer.flush()
            del pixels
        del result


if __name__ == '__main__':
    try:
        main()
    except BrokenPipeError:
        # The controller rejected or cancelled a frame and closed its reader.
        sys.exit(1)
    except Exception as exc:
        print(json.dumps(dict(error=str(exc) if isinstance(exc, ValueError) else
                              '相机采集失败，请检查 Aravis、USB 和设备占用（%s）' % type(exc).__name__)), flush=True)
        sys.exit(1)
