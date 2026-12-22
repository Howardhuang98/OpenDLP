"""Pixel-level editor tests. No hardware, network, or filesystem output."""
import base64
import hashlib
import io
import unittest

from PIL import Image, ImageDraw, features
from image_preview import CANVAS, PATTERNS, get_image, pattern, render_image, verify_preview


def encoded(im):
    output = io.BytesIO()
    im.save(output, format='PNG')
    return base64.b64encode(output.getvalue()).decode()


class EditorTests(unittest.TestCase):
    def test_exact_dimensions_resize_before_rotation_and_preserve_source(self):
        payload = dict(source='upload', image=encoded(Image.new('L', (40, 20), 255)),
                       editor=dict(width=120, height=80, rotation=90, x=17, y=-9))
        image, meta = render_image(payload)
        self.assertEqual(meta['source_size'], [40, 20])
        self.assertEqual(meta['resized_size'], [120, 80])
        self.assertEqual(meta['transformed_size'], [80, 120])
        self.assertEqual(meta['origin'], [(2560-80)//2+17, (1440-120)//2-9])
        self.assertEqual(image.getbbox(), (1257, 651, 1337, 771))
        verify_preview(dict(payload, expected_image_sha256=meta['sha256']), meta)
        payload['editor']['width'] = 121
        _, changed = render_image(payload)
        with self.assertRaises(ValueError):
            verify_preview(dict(payload, expected_image_sha256=meta['sha256']), changed)

    def test_exact_dimensions_validate_and_scale(self):
        for values in (dict(width=20),dict(width=0,height=20),dict(width=1.5,height=20),
                       dict(width=True,height=20),dict(width=8193,height=20),dict(width=5000,height=5000)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                render_image(dict(source='white',editor=values))
        _, meta = render_image(dict(source='white',editor=dict(width=300,height=100,scale=50)))
        self.assertEqual(meta['resized_size'], [150,50])

    def upload_bytes(self, data):
        return render_image({'image': base64.b64encode(data).decode()})

    def test_raster_import_formats(self):
        for fmt in ('PNG', 'JPEG', 'BMP', 'TIFF', 'GIF', 'WEBP'):
            if fmt == 'WEBP' and not features.check('webp'):
                continue
            with self.subTest(format=fmt):
                out = io.BytesIO()
                Image.new('RGB', (12, 8), 'white').save(out, format=fmt)
                result, meta = self.upload_bytes(out.getvalue())
                self.assertEqual(meta['source_size'], [12, 8])
                self.assertEqual(meta['import_info']['format'], fmt)
                self.assertEqual(result.getpixel((1280, 720)), 255)

    def test_multiframe_import_uses_first_frame_with_notice(self):
        for fmt in ('TIFF', 'GIF', 'PNG'):
            with self.subTest(format=fmt):
                out = io.BytesIO()
                Image.new('RGB', (8, 6), 'white').save(out, format=fmt, save_all=True,
                    append_images=[Image.new('RGB', (8, 6), 'black')])
                result, meta = self.upload_bytes(out.getvalue())
                self.assertEqual(result.getpixel((1280, 720)), 255)
                self.assertTrue(any('第 1 帧' in note for note in meta['import_info']['notes']))

    def test_unsigned_16_bit_uses_fixed_range_not_clipping(self):
        for fmt in ('TIFF', 'PNG'):
            with self.subTest(format=fmt):
                source = Image.frombytes('I;16', (4, 1), b'\x00\x00\x01\x01\x80\x80\xff\xff')
                out = io.BytesIO(); source.save(out, format=fmt)
                result, meta = self.upload_bytes(out.getvalue())
                self.assertEqual(self.region(result, meta), [0, 1, 128, 255])
                self.assertTrue(any('16 位' in note for note in meta['import_info']['notes']))

    def test_cmyk_jpeg_and_palette_transparency(self):
        out = io.BytesIO(); Image.new('CMYK', (8, 6), (0, 0, 0, 0)).save(out, format='JPEG')
        result, meta = self.upload_bytes(out.getvalue())
        self.assertEqual(result.getpixel((1280, 720)), 255)
        self.assertTrue(any('CMYK' in note for note in meta['import_info']['notes']))
        source = Image.new('P', (2, 1)); source.putpalette([255,255,255,255,255,255]+[0]*762)
        source.putdata([0,1]); out=io.BytesIO(); source.save(out, format='GIF', transparency=0, optimize=False)
        result, meta = self.upload_bytes(out.getvalue())
        self.assertEqual(self.region(result, meta), [0,255])

    def test_invalid_and_unsupported_images_have_actionable_errors(self):
        for raw in (b'not an image', b'<svg/>', b'%PDF-1.7'):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, 'PNG'):
                self.upload_bytes(raw)
        out = io.BytesIO(); Image.new('F', (8, 6), 0.5).save(out, format='TIFF')
        with self.assertRaisesRegex(ValueError, '浮点'):
            self.upload_bytes(out.getvalue())

    def render(self, values=(10, 50, 100, 150, 200, 250), size=(3, 2), **editor):
        im = Image.new('L', size)
        im.putdata(values)
        return render_image({'source': 'upload', 'image': encoded(im), 'editor': editor})

    def region(self, im, meta):
        x, y = meta['origin']
        w, h = meta['transformed_size']
        return list(im.crop((x, y, x+w, y+h)).getdata())

    def test_default_is_legacy_pattern(self):
        self.assertEqual(get_image({}).tobytes(), pattern().tobytes())

    def test_neural_probe_has_nine_isolated_continuous_traces(self):
        im, meta = render_image({'source': 'neural_probe'})
        self.assertFalse(meta['clipped'])
        self.assertEqual(set(im.histogram()[1:255]), {0})
        # Erasing one connected pad must remove only its matching trace.
        for channel in range(-4, 5):
            pad = (200, 720 + channel * 144)
            tip = (2431, 720 + channel * 32)
            self.assertEqual(im.getpixel(pad), 255)
            self.assertEqual(im.getpixel(tip), 255)
            ImageDraw.floodfill(im, pad, 0)
            self.assertEqual(im.getpixel(tip), 0)
        self.assertIsNone(im.getbbox())

    def test_scale_and_pixel_offsets(self):
        im, meta = self.render(scale=200, x=7, y=-9)
        self.assertEqual(meta['transformed_size'], [6, 4])
        self.assertEqual(meta['origin'], [(2560-6)//2+7, (1440-4)//2-9])
        self.assertEqual(self.region(im, meta)[:6], [10, 10, 50, 50, 100, 100])

    def test_clockwise_rotation_and_flips(self):
        for options, expected in (({'rotation': 90}, [150, 10, 200, 50, 250, 100]),
                                  ({'flip_x': True}, [100, 50, 10, 250, 200, 150]),
                                  ({'flip_y': True}, [150, 200, 250, 10, 50, 100]),
                                  ({'flip_x': True, 'rotation': 90}, [250, 100, 200, 50, 150, 10])):
            with self.subTest(options=options):
                im, meta = self.render(**options)
                self.assertEqual(self.region(im, meta), expected)

    def test_invert_then_threshold(self):
        im, meta = self.render(values=[0, 127, 128, 255], size=(4, 1), invert=True, binary=True, threshold=128)
        self.assertEqual(self.region(im, meta), [255, 255, 0, 0])
        self.assertEqual(im.getpixel((0, 0)), 0)

    def test_transparency_stays_black_and_alpha_precedes_threshold(self):
        source = Image.new('RGBA', (3, 1))
        source.putdata([(255, 255, 255, 0), (0, 0, 0, 255), (0, 0, 0, 64)])
        payload = {'image': encoded(source), 'editor': {'invert': True, 'binary': True, 'threshold': 128}}
        im, meta = render_image(payload)
        self.assertEqual(self.region(im, meta), [0, 255, 0])
        payload['editor']['threshold'] = 0
        im, meta = render_image(payload)
        self.assertEqual(self.region(im, meta), [0, 255, 255])

    def test_rotation_padding_remains_black_with_zero_threshold(self):
        source = Image.new('L', (20, 20), 100)
        im, meta = render_image({'image': encoded(source), 'editor': {'rotation': 45, 'binary': True, 'threshold': 0}})
        self.assertEqual(im.getpixel(tuple(meta['origin'])), 0)
        self.assertEqual(im.getpixel((1280, 720)), 255)
        self.assertEqual(set(im.getdata()), {0, 255})

    def test_large_image_crops_by_default_and_fit_is_optional(self):
        payload = {'image': encoded(Image.new('L', (3000, 1000), 255))}
        im, meta = render_image(payload)
        self.assertTrue(meta['clipped'])
        self.assertEqual(meta['transformed_size'], [3000, 1000])
        self.assertEqual(im.size, CANVAS)
        payload['editor'] = {'fit': True}
        im, meta = render_image(payload)
        self.assertEqual(meta['transformed_size'], [2560, 853])
        self.assertEqual(im.size, CANVAS)
        self.assertFalse(meta['clipped'])

    def test_crop_is_automatic_and_can_be_completely_offscreen(self):
        payload = {'source': 'white', 'editor': {'x': 10}}
        im, meta = render_image(payload)
        self.assertTrue(meta['clipped'])
        self.assertEqual(im.getpixel((9, 500)), 0)
        self.assertEqual(im.getpixel((10, 500)), 255)
        payload['editor']['x'] = 2560
        im, meta = render_image(payload)
        self.assertEqual(meta['lit_pixels'], 0)

    def test_crop_is_nondestructive_for_uploads_and_legacy_flags(self):
        payload = {'image': encoded(Image.new('L', (12, 8), 123)), 'editor': {}}
        original, original_meta = render_image(payload)
        for flag in (False, True):
            payload['editor'] = {'x': 2560, 'allow_crop': flag}
            outside, meta = render_image(payload)
            self.assertTrue(meta['clipped'])
            self.assertEqual(outside.getbbox(), None)
            payload['expected_image_sha256'] = meta['sha256']
            verify_preview(payload, meta)
            payload['editor']['x'] = 0
            restored, restored_meta = render_image(payload)
            self.assertEqual(restored.tobytes(), original.tobytes())
            self.assertEqual(restored_meta['sha256'], original_meta['sha256'])
            with self.assertRaises(ValueError):
                verify_preview(payload, restored_meta)

    def test_translation_rotation_and_zoom_allow_overflow(self):
        for editor in ({'x': -233, 'y': -41}, {'x': 233, 'y': 41},
                       {'rotation': 45}, {'scale': 150}):
            with self.subTest(editor=editor):
                im, meta = render_image({'source': 'white', 'editor': editor})
                self.assertTrue(meta['clipped'])
                self.assertEqual(im.size, CANVAS)
                self.assertGreater(meta['lit_pixels'], 0)
                if 'x' in editor:
                    self.assertEqual(meta['lit_pixels'], (2560-233)*(1440-41))

    def test_patterns_and_spacing(self):
        for kind in PATTERNS:
            with self.subTest(kind=kind):
                im, meta = render_image({'source': kind})
                self.assertEqual(im.size, CANVAS)
                self.assertEqual(im.mode, 'L')
                self.assertEqual(meta['source'], kind)
        im, _ = render_image({'source': 'stripes', 'editor': {'pattern_step': 16, 'line_width': 2}})
        self.assertEqual([im.getpixel((x, 10)) for x in (0, 1, 2, 15, 16)], [255, 255, 0, 0, 255])

    def test_malformed_editor_and_sources_rejected(self):
        for payload in ([], {'editor': []}, {'editor': {'scale': '50'}}, {'editor': {'scale': True}},
                        {'editor': {'scale': float('nan')}}, {'editor': {'scale': 0}}, {'editor': {'scale': 401}},
                        {'editor': {'rotation': 181}}, {'editor': {'x': 1.5}}, {'editor': {'binary': 'false'}},
                        {'editor': {'unexpected': 1}}, {'editor': {'line_width': 9, 'pattern_step': 8}},
                        {'source': []}, {'source': 'unknown'}, {'source': 'upload'}, {'editor': {'threshold': 256}}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                render_image(payload)

    def test_transformed_memory_bound(self):
        with self.assertRaises(ValueError):
            render_image({'source': 'white', 'editor': {'scale': 400, 'allow_crop': True}})

    def test_preview_digest_and_guard(self):
        payload = {'source': 'grid', 'editor': {'scale': 50}}
        im, meta = render_image(payload)
        self.assertEqual(meta['sha256'], hashlib.sha256(im.tobytes()).hexdigest())
        with self.assertRaises(ValueError):
            verify_preview(payload, meta)
        payload['expected_image_sha256'] = meta['sha256']
        verify_preview(payload, meta)
        payload['editor']['x'] = 1
        with self.assertRaises(ValueError):
            verify_preview(payload, render_image(payload)[1])
        verify_preview({}, meta)  # Legacy API clients without editor remain supported.

    def test_exif_orientation_applied(self):
        im = Image.new('RGB', (3, 2), 'white')
        exif = im.getexif()
        exif[274] = 6
        output = io.BytesIO()
        im.save(output, format='PNG', exif=exif)
        _, meta = render_image({'image': base64.b64encode(output.getvalue()).decode()})
        self.assertEqual(meta['source_size'], [2, 3])


if __name__ == '__main__':
    unittest.main()
