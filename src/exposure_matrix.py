"""Bounded, disjoint exposure coupons and a server-owned sequential task."""
import base64
import hashlib
import io
import json
import secrets
import subprocess
import threading

from PIL import Image, ImageDraw
from image_preview import CANVAS, number


def plan(payload):
    options = payload.get('matrix')
    keys = {'rows', 'columns', 'width', 'height', 'gap', 'x', 'y', 'first', 'step', 'pwm'}
    if not isinstance(options, dict) or set(options) != keys:
        raise ValueError('请填写完整的曝光矩阵参数')
    p = {k: number(options, k, 0, low, high, integer) for k, low, high, integer in (
        ('rows', 1, 4, True), ('columns', 1, 4, True), ('width', 8, 1000, True),
        ('height', 8, 1000, True), ('gap', 8, 500, True), ('x', -2560, 2560, True),
        ('y', -1440, 1440, True), ('first', .1, 120, False), ('step', 0, 120, False),
        ('pwm', 1, 1023, True))}
    w = p['columns'] * p['width'] + (p['columns']-1)*p['gap']
    h = p['rows'] * p['height'] + (p['rows']-1)*p['gap']
    left, top = (CANVAS[0]-w)//2+p['x'], (CANVAS[1]-h)//2+p['y']
    if min(left, top) < 0 or left+w > CANVAS[0] or top+h > CANVAS[1]:
        raise ValueError('测试矩阵须完整放在画布内，请减小尺寸或偏移')
    cells = []
    for row in range(p['rows']):
        for col in range(p['columns']):
            seconds = p['first'] + len(cells)*p['step']
            if seconds > 120:
                raise ValueError('每格曝光不得超过 120 秒')
            frames = round(seconds*60)
            x, y = left+col*(p['width']+p['gap']), top+row*(p['height']+p['gap'])
            cells.append(dict(index=len(cells)+1, row=row+1, column=col+1, frames=frames,
                              seconds=frames/60, box=[x, y, x+p['width'], y+p['height']]))
    frames = sum(c['frames'] for c in cells)
    if frames > 7200:
        raise ValueError('矩阵累计曝光不得超过 120 秒，请减少格数或时间')
    result = dict(schema=1, parameters=p, cells=cells, total_seconds=frames/60)
    result['hash'] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result


def cell_image(cell):
    image = Image.new('L', CANVAS)
    x, y, right, bottom = cell['box']
    ImageDraw.Draw(image).rectangle((x, y, right-1, bottom-1), fill=255)
    return image


def preview_plan(payload):
    result = plan(payload)
    image = Image.new('L', CANVAS)
    for cell in result['cells']:
        image.paste(cell_image(cell).crop(cell['box']), cell['box'])
    out = io.BytesIO()
    image.save(out, 'PNG')
    return dict(plan=result, png=base64.b64encode(out.getvalue()).decode('ascii'))


def confirmed_plan(payload):
    if set(payload) != {'matrix', 'expected_plan_hash', 'confirm'} or payload.get('confirm') is not True:
        raise ValueError('请预览并确认整组矩阵曝光')
    result = plan(payload)
    if payload.get('expected_plan_hash') != result['hash']:
        raise ValueError('矩阵参数已改变，请重新预览')
    return result


class MatrixJob:
    """One process-compatible reservation, separate immutable history per cell."""
    def __init__(self, specification, launch, history, calibration=None, simulation=False):
        self.plan, self.launch, self.history = specification, launch, history
        self.calibration, self.simulation = calibration, simulation
        self.identity = secrets.token_hex(12)
        self.child, self.code, self.error = None, None, ''
        self.current = self.completed = 0
        self.phase = '准备矩阵'
        self.cancel, self.done = threading.Event(), threading.Event()
        self.gate = threading.Lock()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()

    def poll(self):
        return self.code if self.done.is_set() else None

    def wait(self, timeout=None):
        if not self.done.wait(timeout):
            raise subprocess.TimeoutExpired('exposure matrix', timeout)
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

    def progress(self):
        return dict(id=self.identity, current=self.current, completed=self.completed,
                    total=len(self.plan['cells']), plan=self.plan,
                    stopped=self.cancel.is_set(), error=self.error)

    def run(self):
        try:
            for cell in self.plan['cells']:
                if self.cancel.is_set():
                    break
                image = cell_image(cell)
                meta = dict(source='matrix', canvas=list(CANVAS), sha256=hashlib.sha256(image.tobytes()).hexdigest())
                job = dict(seconds=cell['seconds'], frames=cell['frames'], pwm=self.plan['parameters']['pwm'],
                           image_meta=meta, calibration=self.calibration,
                           matrix=dict(id=self.identity, cell=cell, plan=self.plan))
                with self.gate:
                    if self.cancel.is_set():
                        break
                    self.history.begin(image, job, simulation=self.simulation)
                    self.current = cell['index']
                    self.phase = f'矩阵 {self.current}/{len(self.plan["cells"])} · {cell["seconds"]:g} 秒'
                    self.child = self.launch(image, job)
                try:
                    code = self.child.wait(timeout=cell['seconds']+65)
                except subprocess.TimeoutExpired as exc:
                    raise RuntimeError('矩阵曝光进程超时') from exc
                if self.cancel.is_set():
                    self.history.finish('stopped')
                    break
                if code:
                    raise RuntimeError(f'第 {self.current} 格曝光失败：进程退出 {code}')
                self.history.finish('completed')
                self.completed += 1
        except Exception as exc:
            self.error = str(exc)
        finally:
            try:
                if self.child and self.child.poll() is None:
                    self.child.terminate()
                    try:
                        self.child.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        self.child.kill()
                        self.child.wait(timeout=3)
                if self.history.active_id:
                    self.history.finish('failed' if self.error else 'stopped', self.error)
            except Exception as exc:
                self.error = self.error or str(exc)
            self.code = 1 if self.error else -15 if self.cancel.is_set() else 0
            self.phase = '矩阵失败' if self.error else '矩阵已停止' if self.cancel.is_set() else '矩阵已完成'
            self.done.set()
