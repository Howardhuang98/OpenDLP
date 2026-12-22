"""Hardware-free image processing shared by the real and simulated consoles."""
import base64
import io
import hashlib
import math

from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError
from calibration_workflow import target_geometry

Image.MAX_IMAGE_PIXELS = 16000000
CANVAS = (2560, 1440)
MAX_PIXELS = 16000000
MAX_SIDE = 8192
UPLOAD_FORMATS = ('PNG', 'JPEG', 'BMP', 'TIFF', 'WEBP', 'GIF')
PATTERNS = {'test', 'checkerboard', 'grid', 'cross', 'stripes', 'dots', 'white', 'black',
            'neural_probe'}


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


def number(options, key, default, low, high, integer=False):
    value = options.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f'{key} 必须为数值')
    if not math.isfinite(value) or not low <= value <= high or (integer and int(value) != value):
        raise ValueError(f'{key} 必须为 {low}–{high}' + (' 的整数' if integer else ''))
    return int(value) if integer else value


def flag(options, key):
    value = options.get(key, False)
    if not isinstance(value, bool):
        raise ValueError(f'{key} 必须为布尔值')
    return value


def editor_options(payload):
    options = payload.get('editor', {})
    if not isinstance(options, dict):
        raise ValueError('editor 必须为对象')
    result = dict(scale=number(options, 'scale', 100, 1, 400),
                  rotation=number(options, 'rotation', 0, -180, 180),
                  x=number(options, 'x', 0, -2560, 2560, True),
                  y=number(options, 'y', 0, -1440, 1440, True),
                  threshold=number(options, 'threshold', 128, 0, 255, True),
                  pattern_step=number(options, 'pattern_step', 128, 8, 512, True),
                  line_width=number(options, 'line_width', 4, 1, 64, True))
    for key in ('fit', 'flip_x', 'flip_y', 'invert', 'binary', 'allow_crop'):
        result[key] = flag(options, key)
    # Retain the legacy boolean field for old clients, but canvas overflow is
    # always allowed. Cropping affects only the output, never the source image.
    result['allow_crop'] = True
    if 'width' in options or 'height' in options:
        if 'width' not in options or 'height' not in options:
            raise ValueError('宽度和高度必须一起设置')
        for key in ('width', 'height'):
            result[key] = number(options, key, 1, 1, 8192, True)
    if options.keys() - result.keys():
        raise ValueError('未知编辑参数：' + ', '.join(sorted(options.keys() - result.keys())))
    if result['line_width'] > result['pattern_step'] // 2:
        raise ValueError('线宽不得超过图案间距的一半')
    return result


def neural_probe():
    """Nine isolated contacts with a fan-in to parallel traces, in source pixels."""
    im = Image.new('L', CANVAS)
    draw = ImageDraw.Draw(im)
    for channel in range(-4, 5):
        pad_y = CANVAS[1] // 2 + channel * 144
        trace_y = CANVAS[1] // 2 + channel * 32
        # Keep the shoulders of the outer traces farther out at the neck.
        neck_x = 1120 + 8 * channel**2
        draw.rounded_rectangle((128, pad_y-47, 768, pad_y+47), radius=12, fill=255)
        draw.polygon([(764, pad_y-34), (800, pad_y-5),
                      (800, pad_y+5), (764, pad_y+34)], fill=255)
        draw.line([(796, pad_y), (824, pad_y), (neck_x, trace_y),
                   (CANVAS[0]-129, trace_y)], fill=255, width=11, joint='curve')
    return im


def test_pattern(kind, step=128, width=4):
    if kind == 'test':
        return pattern()
    if kind == 'neural_probe':
        return neural_probe()
    im = Image.new('L', CANVAS, 255 if kind == 'white' else 0)
    draw = ImageDraw.Draw(im)
    if kind == 'checkerboard':
        for x in range(0, CANVAS[0], step):
            for y in range(0, CANVAS[1], step):
                if (x // step + y // step) % 2 == 0:
                    draw.rectangle((x, y, x+step-1, y+step-1), fill=255)
    elif kind == 'grid':
        for x in range(0, CANVAS[0], step):
            draw.rectangle((x, 0, x+width-1, CANVAS[1]-1), fill=255)
        for y in range(0, CANVAS[1], step):
            draw.rectangle((0, y, CANVAS[0]-1, y+width-1), fill=255)
    elif kind == 'cross':
        x, y = (CANVAS[0]-width)//2, (CANVAS[1]-width)//2
        draw.rectangle((x, 0, x+width-1, CANVAS[1]-1), fill=255)
        draw.rectangle((0, y, CANVAS[0]-1, y+width-1), fill=255)
    elif kind == 'stripes':
        for x in range(0, CANVAS[0], step):
            draw.rectangle((x, 0, x+width-1, CANVAS[1]-1), fill=255)
    elif kind == 'dots':
        for x in range(step//2, CANVAS[0], step):
            for y in range(step//2, CANVAS[1], step):
                draw.ellipse((x, y, x+width-1, y+width-1), fill=255)
    return im


def check_size(size):
    if max(size) > MAX_SIDE or size[0] * size[1] > MAX_PIXELS:
        raise ValueError('图像或变换结果过大：最长边上限 8192，像素总数上限 1600 万；请减小缩放')


def calibration_pattern(stage):
    target = target_geometry(stage)
    im = Image.new('L', CANVAS)
    draw = ImageDraw.Draw(im)
    # Odd-width crosses keep their centre on the exact integer coordinate.
    # Labels are enlarged using the bundled bitmap font, no OS font dependency.
    for label, (x, y) in target['points'].items():
        draw.rectangle((x-24, y-2, x+24, y+2), fill=255)
        draw.rectangle((x-2, y-24, x+2, y+24), fill=255)
        glyph = Image.new('L', (16, 16))
        ImageDraw.Draw(glyph).text((1, 1), label, fill=255)
        im.paste(glyph.resize((64, 64), Image.Resampling.NEAREST), (x+36, y-32))
    # Short direction indicators do not join the crosses or obscure centres.
    a, b, c = (target['points'][key] for key in ('A', 'B', 'C'))
    draw.line((a[0]+100, a[1], b[0]-100, b[1]), fill=100, width=1)
    draw.line((a[0], a[1]+100, c[0], c[1]-100), fill=100, width=1)
    return im, target


def decode_upload(raw):
    """Decode only raster formats, one frame/page, with explicit conversion notes."""
    try:
        with Image.open(io.BytesIO(raw), formats=UPLOAD_FORMATS) as source:
            check_size(source.size)
            image_format, mode = source.format, source.mode
            notes = []
            # Do not enumerate TIFF pages or animation frames (unbounded traversal).
            if image_format in ('GIF', 'TIFF', 'WEBP') or getattr(source, 'is_animated', False):
                notes.append('仅导入第 1 帧／页，不播放动画或逐页曝光。')
            source.seek(0)
            source.load()
            # exif_transpose also copies images with no orientation change.
            if source.getexif().get(274) in (2, 3, 4, 5, 6, 7, 8):
                oriented = ImageOps.exif_transpose(source)
                source.close()
                source = oriented
            if mode.startswith('I;16') or (mode == 'I' and image_format == 'PNG'):
                # Fixed unsigned 16-bit range, not per-image contrast stretching.
                # Convert in strips: two full 32-bit intermediates would each
                # occupy 64 MB at the upload limit. Preserve Pillow's rounding.
                gray = Image.new('L', source.size)
                try:
                    for top in range(0, source.height, 128):
                        with source.crop((0, top, source.width, min(top+128, source.height))) as strip:
                            with strip.convert('I') as integers:
                                with integers.point(lambda v: v / 257) as scaled:
                                    with scaled.convert('L') as converted:
                                        gray.paste(converted, (0, top))
                except Exception:
                    gray.close()
                    raise
                source.close()
                source = gray
                notes.append('16 位灰度按 0–65535 线性映射到 0–255；不自动拉伸对比度。')
            elif mode in ('I', 'F'):
                raise ValueError('暂不支持有符号整数／浮点图像，请先明确灰度范围并转换为 8 位或无符号 16 位 PNG／TIFF')
            if mode == 'CMYK':
                notes.append('CMYK 已转为 RGB 后取灰度；未进行 ICC 色彩管理。')
            try:
                if source.mode == 'CMYK':
                    # Preserve the legacy RGB-rounding path for CMYK imports.
                    converted = source.convert('RGB')
                    source.close()
                    source = converted
                # Palette/tRNS transparency still needs RGBA expansion. Opaque
                # RGB/L files do not need a four-byte-per-pixel intermediary.
                if 'transparency' in source.info or source.mode in ('P', 'PA', 'RGBa', 'La'):
                    converted = source.convert('RGBA')
                    source.close()
                    source = converted
                alpha = source.getchannel('A') if 'A' in source.getbands() else Image.new('L', source.size, 255)
                try:
                    gray = source.convert('L')
                except Exception:
                    alpha.close()
                    raise
                return gray, alpha, dict(format=image_format, mode=mode, notes=notes)
            finally:
                source.close()
    except UnidentifiedImageError as exc:
        raise ValueError('无法识别图片或当前解码器不支持：支持 PNG、JPEG、BMP、TIFF、WebP、GIF；HEIC／SVG／PDF 请先转换为 PNG') from exc
    except Image.DecompressionBombError as exc:
        raise ValueError('图片像素过多，请先缩小到 1600 万像素以内') from exc
    except (OSError, SyntaxError) as exc:
        raise ValueError('图片损坏、压缩方式不支持或解码器缺失，请重新导出为 PNG 后导入') from exc


def transform_layer(layer, size, options):
    """Consume a private layer, releasing each superseded pixel buffer."""
    try:
        operations = []
        if layer.size != size:
            operations.append(lambda image: image.resize(size, Image.Resampling.NEAREST))
        if options['flip_x']:
            operations.append(ImageOps.mirror)
        if options['flip_y']:
            operations.append(ImageOps.flip)
        if options['rotation']:
            operations.append(lambda image: image.rotate(-options['rotation'], resample=Image.Resampling.NEAREST,
                                                         expand=True, fillcolor=0))
        for operation in operations:
            replacement = operation(layer)
            layer.close()
            layer = replacement
        return layer
    except Exception:
        layer.close()
        raise


def render_image(payload):
    """Return the exact projection pixels and metadata; shared by preview/start."""
    if not isinstance(payload, dict):
        raise ValueError('请求必须为 JSON 对象')
    options = editor_options(payload)
    kind = payload.get('source', 'upload' if payload.get('image') else 'test')
    if not isinstance(kind, str) or kind not in PATTERNS | {'upload', 'calibration'}:
        raise ValueError('未知图案来源')
    import_info = None
    target = None
    if kind == 'calibration':
        if payload.get('editor') not in (None, {}) or payload.get('image') is not None:
            raise ValueError('标定图使用固定像素坐标，不能缩放、旋转或替换图片')
        im, target = calibration_pattern(payload.get('calibration_stage'))
        alpha = Image.new('L', im.size, 255)
    elif kind == 'upload':
        encoded = payload.get('image')
        if not isinstance(encoded, str) or not encoded:
            raise ValueError('请先选择图片')
        if len(encoded) > 10666668:
            raise ValueError('图片文件不得超过 8 MB')
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > 8000000:
            raise ValueError('图片文件不得超过 8 MB')
        im, alpha, import_info = decode_upload(raw)
        del raw
    else:
        im = test_pattern(kind, options['pattern_step'], options['line_width'])
        alpha = Image.new('L', im.size, 255)
    source_size = im.size
    base_size = (options.get('width', im.width), options.get('height', im.height))
    factor = options['scale'] / 100
    if options['fit']:
        factor *= min(CANVAS[0] / base_size[0], CANVAS[1] / base_size[1], 1)
    size = (max(1, round(base_size[0] * factor)), max(1, round(base_size[1] * factor)))
    check_size(size)
    radians = math.radians(options['rotation'])
    # Bound allocation before rotate(expand=True), including its rounding margin.
    if options['rotation'] % 90:
        check_size((math.ceil(abs(size[0]*math.cos(radians)) + abs(size[1]*math.sin(radians))) + 2,
                    math.ceil(abs(size[1]*math.cos(radians)) + abs(size[0]*math.sin(radians))) + 2))
    if options['invert']:
        inverted = ImageOps.invert(im)
        im.close()
        im = inverted
    try:
        im = transform_layer(im, size, options)
        alpha = transform_layer(alpha, size, options)
    except Exception:
        im.close()
        alpha.close()
        raise
    transformed_size = im.size
    x = (CANVAS[0]-im.width)//2 + options['x']
    y = (CANVAS[1]-im.height)//2 + options['y']
    clipped = x < 0 or y < 0 or x+im.width > CANVAS[0] or y+im.height > CANVAS[1]
    canvas = Image.new('L', CANVAS)
    try:
        # Only compose pixels that can reach the DLP. Preserve the full
        # transformed extent in metadata; clipping never rescales the artwork.
        left, top = max(0, -x), max(0, -y)
        right, bottom = min(im.width, CANVAS[0]-x), min(im.height, CANVAS[1]-y)
        if left < right and top < bottom:
            box = (left, top, right, bottom)
            cropped = im.crop(box)
            im.close()
            im = cropped
            cropped = alpha.crop(box)
            alpha.close()
            alpha = cropped
            with Image.new('L', im.size) as black:
                composed = Image.composite(im, black, alpha)
            im.close()
            im = composed
            if options['binary']:
                binary = im.point([255 if v >= options['threshold'] else 0 for v in range(256)])
                im.close()
                im = binary
                # Transparent pixels and rotation padding stay black at T=0.
                with alpha.point([0]+[255]*255) as mask:
                    canvas.paste(im, (x+left, y+top), mask)
            else:
                canvas.paste(im, (x+left, y+top))
    except Exception:
        canvas.close()
        raise
    finally:
        im.close()
        alpha.close()
    histogram = canvas.histogram()
    meta = dict(source=kind, source_size=list(source_size), resized_size=list(size), transformed_size=list(transformed_size),
                canvas=list(CANVAS), origin=[x, y], clipped=clipped, editor=options,
                lit_pixels=CANVAS[0]*CANVAS[1]-histogram[0],
                lit_percent=round(100*(CANVAS[0]*CANVAS[1]-histogram[0])/(CANVAS[0]*CANVAS[1]), 2),
                sha256=hashlib.sha256(canvas.tobytes()).hexdigest())
    if import_info is not None:
        meta['import_info'] = import_info
    if target is not None:
        meta['calibration_target'] = target
    return canvas, meta


def get_image(payload):
    return render_image(payload)[0]


def verify_preview(payload, meta):
    """Editor clients must start with the same pixels they last previewed."""
    expected = payload.get('expected_image_sha256')
    if ('editor' in payload or expected is not None or meta['source'] == 'calibration') and expected != meta['sha256']:
        raise ValueError('图案与已确认预览不一致，请重新生成预览并确认')
