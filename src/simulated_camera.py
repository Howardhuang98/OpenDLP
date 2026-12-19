"""Synthetic inputs only. This module never opens a USB device."""
import base64
import io
import time
from PIL import Image, ImageDraw, ImageChops
from camera_geometry import simulated_frame, analyze, rehearsal, corrected, locate


class SimulatedCamera:
    def demo(self):
        return demo()

    def running(self):
        return False

    def release(self):
        pass

    def capture(self, request, guard=None):
        if guard is not None and not guard():
            return None
        start = time.monotonic()
        purpose = request['purpose']
        frame = simulated_frame(purpose)
        settings = request.get('manual') or dict(exposure_ms=5, gain_db=0)
        if request.get('manual'):
            factor = settings['exposure_ms']/5 * 10**(settings['gain_db']/20)
            frame = frame.point([min(255, round(i*factor)) for i in range(256)])
        focus = guard is None and purpose == 'preview'
        report = dict(width=frame.width, height=frame.height, format='模拟灰度', bytes=frame.width*frame.height,
                      simulation=True, interval_ms=100 if focus else 500, camera_settings=settings)
        if purpose == 'recording':
            ImageDraw.Draw(frame).text((24, 24), f'SIMULATION {time.monotonic():.1f}', fill=255)
            return dict(report, frame=frame)
        if purpose in ('board','markers'):
            if purpose == 'board' and 'points' in request:
                from camera_geometry import manual_board_points
                report['points'] = manual_board_points(request['points'])
            else:
                report['points'] = locate(frame,purpose)
            analyze(report,request,'simulation')
        if request['share']:
            report['jpeg'] = jpeg(frame.reduce(2))
        report['elapsed_ms'] = round((time.monotonic()-start)*1000,1)
        return report


def jpeg(image):
    stream = io.BytesIO()
    image.save(stream, 'JPEG', quality=75)
    return base64.b64encode(stream.getvalue()).decode('ascii')


def demo():
    result = rehearsal()
    im = Image.new('L',(2560,1440))
    draw = ImageDraw.Draw(im)
    draw.rounded_rectangle((630,400,1930,1040), 80, outline=255, width=18)
    draw.line([(820,840),(820,600),(1440,600),(1440,840),(1710,840)],fill=255,width=25)
    out = corrected(im,result.pop('projector'),result['pose'])
    a,b = im.reduce(4),out.reduce(4)
    overlay = Image.merge('RGB',(a,b,ImageChops.lighter(a,b)))
    return dict(result, jpeg=jpeg(overlay), simulation=True)
