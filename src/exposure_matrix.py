"""Disjoint coupons, concurrent deadlines per PWM, and a server-owned task."""
import base64
import hashlib
import io
import json
import secrets
import subprocess
import threading
import time

from PIL import Image, ImageDraw
from app_settings import MAX_EXPOSURE_SECONDS
from image_preview import CANVAS, flag, number


SHAPES = ('solid', 'ellipse', 'ring', 'cross', 'bars', 'resolution', 'checker', 'dots')


def group_schedule(cells):
    """Stable PWM groups; equal deadlines share a single buffer swap."""
    groups = {}
    for cell in cells:
        groups.setdefault(cell['pwm'], []).append(cell)
    result = []
    for pwm, members in groups.items():
        frames = max(c['frames'] for c in members)
        result.append(dict(index=len(result)+1, pwm=pwm, frames=frames,
                           seconds=frames/60, cells=[c['index'] for c in members],
                           steps=[dict(at_frame=f, off=[c['index'] for c in members if c['frames']==f])
                                  for f in sorted({c['frames'] for c in members})]))
    return result


def tile(p):
    """One binary test target. Rasterize once, then reuse across the grid."""
    w, h, kind = p['width'], p['height'], p['shape']
    im = Image.new('L', (w, h))
    draw = ImageDraw.Draw(im)
    box = (0, 0, w-1, h-1)
    a, b = p['line_x'], p['line_y']
    if kind in ('solid', 'ellipse'):
        (draw.rectangle if kind == 'solid' else draw.ellipse)(box, fill=255)
    elif kind == 'ring':
        draw.ellipse(box, fill=255)
        draw.ellipse((a, b, w-1-a, h-1-b), fill=0)
    elif kind == 'cross':
        x, y = (w-a)//2, (h-b)//2
        draw.rectangle((x, 0, x+a-1, h-1), fill=255)
        draw.rectangle((0, y, w-1, y+b-1), fill=255)
    elif kind == 'resolution':
        for i in range(3):
            dx, dy = a*(i+1), b*(i+1)
            x, y = i*w//3, h//2
            for j in range(3):
                left, top = x+2*j*dx, y+2*j*dy
                draw.rectangle((left, 0, left+dx-1, y-b-1), fill=255)
                draw.rectangle((x, top, (i+1)*w//3-a-1, top+dy-1), fill=255)
    else:
        # Repeating tiles avoid a Python draw call per pixel at 1 px pitch.
        pattern = Image.new('L', (2*a, 2*b))
        brush = ImageDraw.Draw(pattern)
        if kind == 'dots':
            (brush.rectangle if min(a,b)==1 else brush.ellipse)((0, 0, a-1, b-1), fill=255)
        elif kind == 'checker':
            brush.rectangle((0, 0, a-1, b-1), fill=255)
            brush.rectangle((a, b, 2*a-1, 2*b-1), fill=255)
        else:
            brush.rectangle((0, 0, a-1, 2*b-1), fill=255)
        while pattern.width < w or pattern.height < h:
            x, y = pattern.size
            expanded = Image.new('L', (min(w, 2*x), min(h, 2*y)))
            for pos in ((0, 0), (x, 0), (0, y), (x, y)):
                expanded.paste(pattern, pos)
            pattern = expanded
        im.paste(pattern)
    return im


def layout(p, cells):
    # Each lit pixel carries its cell ID. A single nearest-neighbour transform
    # preserves disjointness even at arbitrary rotation angles.
    w, h = p['width'], p['height']
    size = (p['columns']*(w+p['gap'])-p['gap'], p['rows']*(h+p['gap_y'])-p['gap_y'])
    if size[0]**2+size[1]**2 > CANVAS[0]**2+CANVAS[1]**2 or size[0]*size[1] > CANVAS[0]*CANVAS[1]:
        raise ValueError('测试矩阵太大，请减小尺寸或间隔')
    grid = Image.new('L', size)
    mask = tile(p)
    for c in cells:
        x = (c['column']-1)*(w+p['gap'])
        y = (c['row']-1)*(h+p['gap_y'])
        grid.paste(c['index'], (x,y,x+w,y+h), mask)
    if p['flip_x']:
        grid = grid.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if p['flip_y']:
        grid = grid.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    if p['rotation']:
        grid = grid.rotate(-p['rotation'], resample=Image.Resampling.NEAREST, expand=True)
    left, top = (CANVAS[0]-grid.width)//2+p['x'], (CANVAS[1]-grid.height)//2+p['y']
    if min(left, top) < 0 or left+grid.width > CANVAS[0] or top+grid.height > CANVAS[1]:
        raise ValueError('测试矩阵须完整放在画布内，请减小尺寸或偏移')
    labels = Image.new('L', CANVAS)
    labels.paste(grid, (left, top))
    return labels, size, grid.size, (left, top)


def build_plan(payload, vision=None, peer=None, *, starting=False, calibration=None):
    options = payload.get('matrix')
    required = {'rows','columns','width','height','gap','x','y','first','step','pwm'}
    optional = {'gap_y','rotation','flip_x','flip_y','shape','line_x','line_y','mode','pwm_step','custom'}
    if not isinstance(options, dict) or not required <= options.keys() or options.keys()-required-optional:
        raise ValueError('请填写完整的曝光矩阵参数')
    p = {k: number(options, k, 0, low, high, integer) for k, low, high, integer in (
        ('rows', 1, 4, True), ('columns', 1, 4, True), ('width', 8, 1000, True),
        ('height', 8, 1000, True), ('gap', 8, 500, True), ('x', -2560, 2560, True),
        ('y', -1440, 1440, True), ('first', .1, MAX_EXPOSURE_SECONDS, False), ('step', 0, MAX_EXPOSURE_SECONDS, False),
        ('pwm', 1, 1023, True))}
    p.update(gap_y=number(options,'gap_y',p['gap'],8,500,True),
             shape=options.get('shape','solid'), mode=options.get('mode','time'),
             line_x=number(options,'line_x',1,1,500,True), line_y=number(options,'line_y',1,1,500,True),
             pwm_step=number(options,'pwm_step',0,0,1022,True),
             rotation=number(options,'rotation',0,-180,180),
             flip_x=flag(options,'flip_x'), flip_y=flag(options,'flip_y'))
    if p['shape'] not in SHAPES or p['mode'] not in ('time','power','dual','custom'):
        raise ValueError('未知测试图形或曝光方式')
    if p['shape'] not in ('solid','ellipse'):
        nx, ny = (48, 32) if p['shape']=='resolution' else (3, 3)
        if p['width'] < p['line_x']*nx or p['height'] < p['line_y']*ny:
            raise ValueError(f'单格宽高至少需要线宽的 {nx} 倍和 {ny} 倍，请减小线宽')
    if p['mode']=='custom':
        custom = options.get('custom')
        if not isinstance(custom, list) or len(custom)!=p['rows']*p['columns']:
            raise ValueError('请为每格填写时间和 PWM')
    elif 'custom' in options:
        raise ValueError('请先切换到逐格自定义')
    cells = []
    for row in range(p['rows']):
        for col in range(p['columns']):
            i = len(cells)
            seconds = p['first'] + (col if p['mode']=='dual' else i if p['mode']=='time' else 0)*p['step']
            pwm = p['pwm'] + (row if p['mode']=='dual' else i if p['mode']=='power' else 0)*p['pwm_step']
            if p['mode']=='custom':
                value = custom[i]
                if not isinstance(value, dict) or set(value)!={'seconds','pwm'}:
                    raise ValueError('每格需填写时间和 PWM')
                seconds = number(value,'seconds',0,.1,MAX_EXPOSURE_SECONDS)
                pwm = number(value,'pwm',0,1,1023,True)
            if seconds > MAX_EXPOSURE_SECONDS or pwm > 1023:
                raise ValueError(f'每格曝光不得超过 {MAX_EXPOSURE_SECONDS} 秒，PWM 不得超过 1023')
            frames = round(seconds*60)
            cells.append(dict(index=i+1, row=row+1, column=col+1, frames=frames,
                              seconds=frames/60, pwm=pwm))
    groups = group_schedule(cells)
    frames = sum(g['frames'] for g in groups)
    if frames > MAX_EXPOSURE_SECONDS * 60:
        raise ValueError(f'矩阵累计曝光不得超过 {MAX_EXPOSURE_SECONDS} 秒，请减少格数或时间')
    labels, size, transformed, origin = layout(p, cells)
    hist = labels.histogram()
    if any(not hist[c['index']] for c in cells):
        raise ValueError('存在空白测试格，请调整线宽或尺寸')
    image = labels.point([0]+[255]*255)
    lit = CANVAS[0]*CANVAS[1]-hist[0]
    meta = dict(source='matrix', canvas=list(CANVAS), source_size=list(size), transformed_size=list(transformed),
                origin=list(origin), clipped=False, lit_pixels=lit, lit_percent=round(lit*100/(CANVAS[0]*CANVAS[1]),2),
                sha256=hashlib.sha256(image.tobytes()).hexdigest())
    result = dict(schema=3, strategy='simultaneous_by_pwm', parameters=p, cells=cells,
                  groups=groups, total_seconds=frames/60,
                  labels_sha256=hashlib.sha256(labels.tobytes()).hexdigest())
    if calibration:
        result['pitch'] = [calibration['sx'],calibration['sy']]
    if 'vision_photo' in payload:
        if not vision or not isinstance(payload['vision_photo'], str) or not 1 <= len(payload['vision_photo']) <= 128:
            raise ValueError('请重新拍摄工件')
        if starting:
            vision.verify(dict(payload, expected_image_sha256=meta['sha256']), image, meta, peer)
        else:
            vision.annotate(payload, image, meta, peer)
        if 'vision' in meta:
            result['vision'] = meta['vision']
    binding = [result,payload.get('vision_photo')]
    result['hash'] = hashlib.sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest()
    return result, image, meta


def plan(payload):
    return build_plan(payload)[0]


def cell_image(cell, labels):
    return labels.point([255 if i == cell['index'] else 0 for i in range(256)])


def preview_plan(payload, vision=None, peer=None, calibration=None):
    result, image, meta = build_plan(payload, vision, peer, calibration=calibration)
    out = io.BytesIO()
    image.save(out, 'PNG')
    return dict(plan=result, meta=meta, png=base64.b64encode(out.getvalue()).decode('ascii'))


def confirmed_plan(payload, vision=None, peer=None, calibration=None):
    if set(payload)-{'vision_photo'} != {'matrix', 'expected_plan_hash', 'confirm'} or payload.get('confirm') is not True:
        raise ValueError('请预览并确认整组矩阵曝光')
    result = build_plan(payload, vision, peer, starting=True, calibration=calibration)[0]
    if payload.get('expected_plan_hash') != result['hash']:
        raise ValueError('矩阵参数已改变，请重新预览')
    return result


class MatrixJob:
    """One reservation; one history snapshot and bounded child per PWM group."""
    def __init__(self, specification, launch, history, calibration=None, simulation=False):
        self.plan, self.launch, self.history = specification, launch, history
        self.calibration, self.simulation = calibration, simulation
        self.identity = secrets.token_hex(12)
        self.child, self.code, self.error = None, None, ''
        self.current = self.completed = 0
        self.group = None
        self.finished_seconds = 0
        self.cancelled_at = self.final_progress = None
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
            if self.cancelled_at is None:
                self.cancelled_at = time.monotonic()
            self.cancel.set()
            if self.child and self.child.poll() is None:
                self.child.terminate()

    def kill(self):
        self.terminate()
        if self.child and self.child.poll() is None:
            self.child.kill()

    def progress(self):
        with self.gate:
            return self._progress()

    def _progress(self):
        if self.final_progress is not None:
            return self.final_progress
        report = {}
        tick = self.cancelled_at if self.cancelled_at is not None else time.monotonic()
        child, group = self.child, self.group
        if child and group and not self.done.is_set():
            if self.simulation and hasattr(child, 'started'):
                elapsed = max(0, tick-child.started-child.prepare)
                report = dict(started_at=child.started+child.prepare,
                              completed=[c['index'] for c in self.plan['cells']
                                         if c['index'] in group['cells'] and c['seconds']<=elapsed])
            elif callable(getattr(child, 'matrix_status', None)):
                report = child.matrix_status()
        partial = set(report.get('completed', [])) & set(group['cells'] if group else [])
        elapsed = (min(group['seconds'], max(0, tick-report['started_at']))
                   if group and report.get('started_at') is not None else 0)
        return dict(id=self.identity, current=self.current, completed=self.completed+len(partial),
                    group=group['index'] if group else 0, groups=len(self.plan['groups']),
                    remaining_seconds=max(0, self.plan['total_seconds']-self.finished_seconds-elapsed),
                    total=len(self.plan['cells']), plan=self.plan,
                    stopped=self.cancel.is_set(), error=self.error)

    def run(self):
        labels = image = None
        try:
            labels = layout(self.plan['parameters'], self.plan['cells'])[0]
            if hashlib.sha256(labels.tobytes()).hexdigest() != self.plan['labels_sha256']:
                raise RuntimeError('矩阵像素与预览不一致，已停止')
            for group in self.plan['groups']:
                if self.cancel.is_set():
                    break
                with self.gate:
                    self.child = None
                    self.group = group
                image = labels.point([255 if i in group['cells'] else 0 for i in range(256)])
                meta = dict(source='matrix', canvas=list(CANVAS), sha256=hashlib.sha256(image.tobytes()).hexdigest())
                job = dict(seconds=group['seconds'], frames=group['frames'], pwm=group['pwm'],
                           image_meta=meta, calibration=self.calibration,
                           matrix=dict(id=self.identity, group=group, plan=self.plan))
                with self.gate:
                    if self.cancel.is_set():
                        break
                    self.history.begin(image, job, simulation=self.simulation)
                    self.current = group['index']
                    self.phase = f'矩阵组 {self.current}/{len(self.plan["groups"])} · PWM {group["pwm"]}'
                    self.child = self.launch(image, job)
                image.close()
                try:
                    code = self.child.wait(timeout=group['seconds']+65)
                except subprocess.TimeoutExpired as exc:
                    raise RuntimeError('矩阵曝光进程超时') from exc
                if self.cancel.is_set():
                    self.history.finish('stopped')
                    break
                if code:
                    report = self.child.matrix_status() if callable(getattr(self.child, 'matrix_status', None)) else {}
                    raise RuntimeError(report.get('error') or f'第 {self.current} 组曝光失败：进程退出 {code}')
                with self.gate:
                    self.history.finish('completed')
                    self.child = None
                    self.completed += len(group['cells'])
                    self.finished_seconds += group['seconds']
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
            if image is not None:
                image.close()
            if labels is not None:
                labels.close()
            self.code = 1 if self.error else -15 if self.cancel.is_set() else 0
            self.phase = '矩阵失败' if self.error else '矩阵已停止' if self.cancel.is_set() else '矩阵已完成'
            self.final_progress = self.progress()
            self.done.set()
