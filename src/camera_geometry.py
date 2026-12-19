"""Small planar fits and fiducial measurements. No hardware access."""
import math
from PIL import Image, ImageDraw

from calibration_workflow import target_geometry, evaluate_manual


def components(image):
    """Join dark runs across neighbouring rows. Bound work on noisy frames."""
    gray = image.reduce(2)
    low, high = gray.getextrema()
    if high-low < 45:
        raise ValueError('对比度不足')
    mask = gray.point([int(i < (low+high)/2) for i in range(256)]).tobytes()
    width = gray.width
    previous, groups = [], {}
    count = 0
    for y in range(gray.height):
        row = mask[y*width:(y+1)*width] + b'\0'
        current = []
        x = row.find(b'\1')
        while x >= 0:
            end = row.index(0, x)
            count += 1
            if count > 6000 or len(current) > 64:
                raise ValueError('背景过于复杂，请使用均匀照明和干净底板')
            touching = {label for a,b,label in previous if a <= end and b >= x}
            label = min(touching, default=count)
            runs = groups.setdefault(label, [])
            for other in touching-{label}:
                runs.extend(groups.pop(other))
                for run in previous+current:
                    if run[2] == other:
                        run[2] = label
            runs.append((x, end, y))
            current.append([x, end, label])
            x = row.find(b'\1', end)
        previous = current
    for runs in groups.values():
        area = sum(b-a for a,b,_ in runs)
        if area < 20:
            continue
        left, right = min(a for a,_,_ in runs), max(b for _,b,_ in runs)
        top, bottom = min(y for _,_,y in runs), max(y for _,_,y in runs)+1
        w, h = right-left, bottom-top
        if (not 0.75 <= w/h <= 1.33 or max(w,h) > 60 or
                min(left, top, gray.width-right, gray.height-bottom) < 2):
            continue
        yield (2*left, 2*top, 2*right, 2*bottom), area/(w*h)


def locate(image, purpose):
    """Upright high-contrast targets only. Measure pixel centres in the raw ROI."""
    from PIL import ImageOps
    cross = purpose in ('measure','verify')
    if cross:
        image = ImageOps.invert(image)
    n = 5 if purpose == 'board' else 2
    found = []
    for box, fill in components(image):
        if not (0.10 < fill < 0.53 if cross else 0.62 < fill < 0.93):
            continue
        x,y,r,b = box
        patch = image.crop((x-2,y-2,r+2,b+2))
        lo,hi = patch.getextrema()
        if hi-lo < 45:
            continue
        # Weight by darkness after reducing the background contribution.
        weights = patch.point([max(0, round(hi-(hi-lo)*0.25-i)) for i in range(256)])
        xs = weights.resize((patch.width,1), Image.Resampling.BOX).tobytes()
        ys = weights.resize((1,patch.height), Image.Resampling.BOX).tobytes()
        def mean(values):
            return sum(i*v for i,v in enumerate(values))/sum(values)
        if sum(xs) and sum(ys):
            found.append((x-2+mean(xs), y-2+mean(ys), (r-x)*(b-y)))
        if len(found) > n*n:
            break
    if len(found) != n*n:
        raise ValueError(f'需要 {n*n} 个清晰独立的标记，找到 {len(found)} 个')
    found.sort(key=lambda p:p[1])
    points = []
    for i in range(0, len(found), n):
        row = sorted(found[i:i+n])
        if i and min(p[1] for p in row)-max(p[1] for p in points[-n:]) < 12:
            raise ValueError('标记行方向不明确')
        if any(b[0]-a[0] < 12 for a,b in zip(row,row[1:])):
            raise ValueError('标记列方向不明确')
        points.extend(row)
    if not cross:
        areas = [p[2] for p in points[1:]]
        if max(areas) > 1.65*min(areas) or points[0][2] < 1.65*max(areas):
            raise ValueError('方向不明确，左上角应为较大的圆点')
    return [[round(x,4),round(y,4)] for x,y,_ in points]


def project(matrix, points):
    import numpy as np
    p = np.asarray(points, dtype=float)
    v = np.c_[p,np.ones(len(p))] @ np.asarray(matrix).T
    if not np.isfinite(v).all() or (v[:,2] < 1e-8).any():
        raise ValueError('平面映射超出有效区')
    return v[:,:2]/v[:,2,None]


def fit(source, target):
    import numpy as np
    rows = []
    for (x,y),(u,v) in zip(source,target,strict=True):
        rows.extend(([x,y,1,0,0,0,-u*x,-u*y],[0,0,0,x,y,1,-v*x,-v*y]))
    params, _, rank, singular = np.linalg.lstsq(rows,np.ravel(target),rcond=None)
    h = np.append(params,1).reshape(3,3)
    if rank != 8 or singular[0]/singular[-1] > 1e10 or np.linalg.det(h) <= 1e-12:
        raise ValueError('标记退化或镜像')
    project(h,source)
    return h


def board(points, dx, dy):
    import numpy as np
    if len(points) != 25 or not all(0.01 <= x <= 1000 for x in (dx,dy)):
        raise ValueError('请填写 5 × 5 点阵两轴相邻中心距')
    mm = np.array([[(i%5-2)*dx,(i//5-2)*dy] for i in range(25)])
    fit_ids = [0,2,4,6,8,10,12,14,16,18,20,22,24]
    checks = [i for i in range(25) if i not in fit_ids]
    h = fit(np.asarray(points)[fit_ids],mm[fit_ids])
    error = np.linalg.norm(project(h,points)-mm,axis=1)
    return dict(matrix=h.tolist(), check_mm=float(max(error[checks])), max_mm=float(max(error)))


def manual_board_points(points):
    import numpy as np
    p = np.asarray(points, dtype=float)
    if (p.shape != (25, 2) or not np.isfinite(p).all() or (p < 0).any()
            or (p >= [1280, 1024]).any() or len(np.unique(p, axis=0)) != 25):
        raise ValueError('请按从左到右、从上到下填写 25 个相机像素坐标')
    return p.tolist()


def rigid(design, measured, tolerance):
    import numpy as np
    a,b = np.asarray(design,dtype=float),np.asarray(measured,dtype=float)
    if (a.shape != (4,2) or b.shape != a.shape or not np.isfinite([a,b]).all()
            or not 0 < tolerance <= 10):
        raise ValueError('需要四个标记及正数容差')
    for pts in (a,b):
        x,y = pts[1]-pts[0],pts[2]-pts[0]
        if x[0]*y[1]-x[1]*y[0] <= 1e-4 or min(math.dist(p,q) for i,p in enumerate(pts) for q in pts[:i]) <= 2*tolerance:
            raise ValueError('标记过近、镜像或方向错误')
    ca,cb = a[:3].mean(0),b[:3].mean(0)
    u,_,vt = np.linalg.svd((a[:3]-ca).T @ (b[:3]-cb))
    rotation = vt.T @ u.T
    offset = cb-rotation@ca
    angle = math.degrees(math.atan2(rotation[1,0],rotation[0,0]))
    errors = np.linalg.norm(a@rotation.T + offset-b,axis=1)
    if (np.linalg.det(rotation)<0 or abs(angle)>10 or max(abs(offset))>5
            or max(errors)>tolerance):
        raise ValueError('工件方向、偏移量或独立检查误差超限')
    return dict(dx=float(offset[0]), dy=float(offset[1]), angle=angle,
                check_mm=float(errors[3]), max_mm=float(max(errors)))


def simulated_frame(purpose):
    """Synthetic fixture with a known 100 mm wide projection and a shifted part."""
    from image_preview import calibration_pattern
    if purpose in ('measure','verify'):
        frame = Image.new('L',(1280,1024),16)
        target,_ = calibration_pattern(purpose)
        frame.paste(target.resize((1152,648),Image.Resampling.BOX),(64,188))
        return frame
    frame = Image.new('L',(1280,1024),225)
    draw = ImageDraw.Draw(frame)
    if purpose == 'board':
        points = [(x*25,y*14) for y in range(-2,3) for x in range(-2,3)]
    else:
        angle = math.radians(1.5)
        c,s = math.cos(angle),math.sin(angle)
        points = [(c*x-s*y+1.2,s*x+c*y-0.6) for x,y in DESIGN]
    for i,(x,y) in enumerate(points):
        r = 17 if i==0 else 10
        u,v = round(640+x*11.52),round(512+y*11.52)
        draw.ellipse((u-r,v-r,u+r,v+r),fill=25)
    return frame


DESIGN = ((-36,-18),(36,-18),(-36,18),(36,18))


def rehearsal():
    """Simulation only. Never publish these synthetic observations as a profile."""
    import numpy as np
    camera = board(locate(simulated_frame('board'),'board'),25,14)
    measured = {}
    for stage in ('measure','verify','markers'):
        measured[stage] = project(camera['matrix'],locate(simulated_frame(stage),stage))
    spans = [math.dist(p[0],p[i]) for p in (measured['measure'],measured['verify']) for i in (1,2)]
    scale = evaluate_manual(*spans,0.5)
    targets = lambda stage: list(target_geometry(stage)['points'].values())
    hp = fit(targets('measure'),measured['measure'])
    error = np.linalg.norm(project(hp, targets('verify'))-measured['verify'],axis=1)
    if camera['max_mm']>0.15 or not scale['passed'] or max(error)>0.15:
        raise ValueError('模拟标定复核失败')
    return dict(scale=scale, projector=hp.tolist(), independent_mm=float(max(error)),
                pose=rigid(DESIGN,measured['markers'],0.15), points=measured['markers'].tolist())


def analyze(report, request, identity):
    """Keep the measured plane private to the server, never accept a client matrix."""
    if request['purpose'] == 'board':
        result = board(report['points'],request['dx'],request['dy'])
        report.update(plane=dict(identity=identity, half_width=2*request['dx'], half_height=2*request['dy'], **result),
                      check_mm=result['check_mm'], max_mm=result['max_mm'])
    elif request['purpose'] == 'markers':
        plane = request['plane']
        if plane['identity'] != identity or plane['max_mm'] >= request['tolerance']:
            raise ValueError('设备已变更或点阵误差超过容差，请重新标定')
        observed = project(plane['matrix'],report['points'])
        if any(abs(x)>plane['half_width'] or abs(y)>plane['half_height'] for x,y in observed):
            raise ValueError('标记超出标定板覆盖区域')
        w,h = request['width']/2,request['height']/2
        ideal = [[-w,-h],[w,-h],[-w,h],[w,h]]
        report.update(pose=rigid(ideal,observed,request['tolerance']-plane['max_mm']))
    return report


def corrected(image, hp, pose):
    """Inverse sample an upright, centred design. Reject clipping before rendering."""
    import numpy as np
    from image_preview import CANVAS
    angle = math.radians(pose['angle'])
    c,s = math.cos(angle),math.sin(angle)
    rigid_map = np.array([[c,-s,pose['dx']],[s,c,pose['dy']],[0,0,1]])
    forward = np.linalg.inv(hp) @ rigid_map @ hp
    box = image.getbbox()
    if not box:
        raise ValueError('空图案')
    l,t,r,b = box
    corners = project(forward,[(l,t),(r,t),(l,b),(r,b)])
    if (corners < 0).any() or (corners > CANVAS).any():
        raise ValueError('校正后图案超出投影边界')
    # Pillow addresses pixel edges; the calibration uses pixel centres.
    shift = np.array([[1,0,.5],[0,1,.5],[0,0,1]])
    inv = shift @ np.linalg.inv(forward) @ np.linalg.inv(shift)
    return image.transform(CANVAS, Image.Transform.PERSPECTIVE,
                           (inv/inv[2,2]).ravel()[:8], Image.Resampling.NEAREST)
