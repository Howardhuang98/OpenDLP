"""One explicit, short-lived camera lease. No background acquisition."""
import math
import secrets
import time


def frame_rate(value, *, focus=False):
    rates = (0.5, 1, 2, 5, 8, 10) if focus else (0.5, 1, 2)
    if type(value) not in (int, float) or value not in rates:
        raise ValueError('相机帧率请选择 ' + '、'.join(map(str, rates)) + ' FPS')
    return value


def observation_options(payload):
    """Validate before starting UV. No implicit consent from a prior camera session."""
    if 'observe' not in payload:
        return None
    options = payload['observe']
    if (not isinstance(options, dict) or options.keys() - {'share', 'fps', 'manual'}
            or options.get('share') is not True or payload.get('source') == 'calibration'
            or not payload.get('expected_image_sha256')):
        raise ValueError('曝光观察需要确认普通图案预览并允许本次传图')
    validate(dict(options, purpose='preview'))
    return dict(purpose='preview', share=True, manual=options.get('manual'),
                fps=frame_rate(options.get('fps', 0.5)))


def local_access(handler):
    host = handler.headers.get('Host', '').lower().partition(':')[0]
    if handler.client_address[0] != '127.0.0.1' or host not in ('localhost','127.0.0.1'):
        raise PermissionError('相机仅允许通过树莓派本机或 SSH 本地转发访问')


def validate(request):
    if request.get('purpose') not in ('snapshot','preview','board','markers'):
        raise ValueError('未知采集方式')
    if 'manual' in request:
        manual = request['manual']
        if not isinstance(manual, dict) or set(manual) != {'exposure_ms', 'gain_db'}:
            raise ValueError('请同时设置相机曝光时间和增益')
        for key, low, high, label in (('exposure_ms', 0.01, 500, '曝光时间（ms）'),
                                      ('gain_db', 0, 16, '增益（dB）')):
            if type(manual[key]) not in (int, float) or not low <= manual[key] <= high:
                raise ValueError(f'相机{label}应在 {low}–{high} 范围内')
    if request.get('purpose') == 'board':
        if 'points' in request:
            from camera_geometry import manual_board_points
            manual_board_points(request['points'])
        for key in ('dx','dy'):
            v = request.get(key)
            if type(v) not in (int,float) or not 0.01 <= v <= 1000:
                raise ValueError('请填写正确的点阵间距（mm）')
    if request.get('purpose') == 'markers':
        for key in ('width','height','tolerance'):
            v = request.get(key)
            if type(v) not in (int,float) or not 0 < v <= (10 if key == 'tolerance' else 1000):
                raise ValueError('请填写标记中心距和对位容差（mm）')


class CameraSession:
    """State transitions happen under the existing service task lock."""
    def __init__(self, lock, worker, clock=time.monotonic):
        self.lock, self.worker, self.clock = lock, worker, clock
        self.owner = self.peer = self.plane = None
        self.inflight = False
        self.next_frame = 0
        self.deadline = self.preview_end = self.plane_end = 0
        self.share = False
        self.observer = None

    def revoke(self):
        self.observer = None
        self.owner = self.peer = self.plane = None
        self.deadline = self.preview_end = self.plane_end = 0
        self.share = False

    def before_task(self):
        self.revoke()
        if self.inflight or self.worker.running():
            raise RuntimeError('相机正在释放，等待数秒后请重新确认任务')

    def bind_observer(self, options, peer, phase):
        """Called under the task lock. Only the start response carries this handle."""
        key = secrets.token_urlsafe(24)
        self.observer = (key, peer, options, phase)
        self.next_frame = 0
        self.deadline = self.clock()+15
        return key

    def observe(self, data, peer):
        with self.lock:
            current = self.observer
            if not current or current[:2] != (data.get('observer'), peer):
                raise PermissionError('本次观察已结束或不属于当前页面')
            _, _, options, phase = current
            now = self.clock()
            if data.get('close') is True or now >= self.deadline:
                self.observer = None
                return dict(ended=True)
            if self.inflight:
                raise RuntimeError('相机正在采集')
            state = phase()
            if state == 'ended':
                self.observer = None
                return dict(ended=True)
            self.deadline = now+15
            if state != 'active':
                return dict(wait_ms=250)
            if now < self.next_frame:
                return dict(wait_ms=max(20, int(1000*(self.next_frame-now))+1))
            self.inflight = True
            self.next_frame = now+1/options['fps']

        def still_active():
            with self.lock:
                return self.observer is current and self.clock() < self.deadline and phase() == 'active'

        try:
            # Opening USB can take seconds. Check the same task again before triggering.
            report = self.worker.capture(options, guard=still_active)
            if not still_active() or report is None:
                return dict(ended=True)
            report['interval_ms'] = max(report.get('interval_ms', 0), int(1000/options['fps']))
            return report
        finally:
            with self.lock:
                self.inflight = False

    def dispatch(self, path, data, unavailable, peer=None):
        with self.lock:
            now = self.clock()
            if now >= self.deadline:
                self.revoke()
            if path == '/api/camera/session' and data.get('action') == 'open':
                if self.owner or self.inflight or self.worker.running() or unavailable():
                    raise RuntimeError('设备或相机忙，请稍后再试')
                self.observer = None
                if data.get('confirm') is not True:
                    raise ValueError('请先确认安全状态')
                self.owner = secrets.token_urlsafe(24)
                self.peer = peer
                self.share = data.get('share') is True
                self.deadline = now+15
                return dict(session=self.owner, share=self.share)
            if not self.owner or self.peer != peer or data.get('session') != self.owner:
                raise PermissionError('相机会话已过期或不属于此页面')
            if path == '/api/camera/session':
                if data.get('action') == 'close':
                    self.revoke()
                    return dict(closed=True)
                if data.get('action') == 'renew':
                    self.deadline = now+15
                    return dict(active=True)
                raise ValueError('无效会话操作')
            if path == '/api/camera/demo' and hasattr(self.worker, 'demo'):
                if self.inflight or unavailable():
                    raise RuntimeError('任务运行中')
                request = None
                purpose = 'demo'
            else:
                request = self.prepare(path,data,now,unavailable)
                purpose = request['purpose']
            self.inflight = True
            self.deadline = now+15
        try:
            report = self.worker.demo() if request is None else self.worker.capture(request)
            with self.lock:
                if (self.owner != data['session'] or self.clock() >= self.deadline or
                        purpose == 'preview' and self.clock() >= self.preview_end):
                    raise RuntimeError('本次采集已取消或过期')
                if not self.share and purpose != 'demo':
                    report.pop('jpeg',None)
                if purpose == 'board':
                    self.plane = report.pop('plane')
                    report['matrix'] = self.plane['matrix']
                    self.plane['manual'] = request['manual']
                    self.plane_end = self.clock()+120
                if purpose == 'preview':
                    report['interval_ms'] = max(report.get('interval_ms', 0), int(1000/request['fps']))
                    # One in-flight request. Only wait out the remainder of the
                    # interval, including any thermal limit from the worker.
                    self.next_frame = now + report['interval_ms']/1000
                    report['wait_ms'] = max(0, math.ceil(1000*(self.next_frame-self.clock())))
                return report
        finally:
            with self.lock:
                self.inflight = False

    def prepare(self, path, data, now, unavailable):
        if path != '/api/camera/capture':
            raise ValueError('未知相机接口')
        validate(data)
        purpose = data['purpose']
        if self.inflight or now < self.next_frame or unavailable():
            raise RuntimeError('采集过快或有任务运行中')
        if purpose == 'preview':
            if not self.preview_end:
                self.preview_end = now+30
            if now >= self.preview_end:
                raise RuntimeError('预览已到 30 秒上限，请关闭后重新开启')
        if purpose == 'board' or (self.plane and self.plane['manual'] != data.get('manual')):
            self.plane = None
        if purpose == 'markers' and (not self.plane or now>=self.plane_end):
            raise ValueError('请先在本次会话测量同平面的标定板')
        request = dict(purpose=purpose, share=self.share, plane=self.plane, manual=data.get('manual'))
        if purpose == 'board' and 'points' in data:
            request['points'] = data['points']
        if purpose == 'preview':
            request['fps'] = frame_rate(data.get('fps', 0.5), focus=True)
        for k in ('dx','dy','width','height','tolerance'):
            if (purpose == 'board' and k in ('dx','dy')) or (purpose == 'markers' and k in ('width','height','tolerance')):
                request[k] = data[k]
        self.next_frame = now+1/request.get('fps', 2)
        return request
