"""Check real DLP startup and standby without starting an exposure.

Stop the web service and any other hardware users before running this script.
SPI must be opened/configured before controller startup, as in exposure_worker.
"""
import signal
import time
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import RPi.GPIO as GPIO
import smbus
import spidev
from UV_projector.controller import DLPC1438, Mode


def timed_out(signum, frame):
    raise TimeoutError('Startup diagnostic exceeded its process deadline')


def interrupted(signum, frame):
    raise InterruptedError('Diagnostic stopped')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--result', type=Path)
    args = parser.parse_args()
    result = dict(ok=False, checked_at=datetime.now(timezone.utc).isoformat(),
                  checks={}, startup_seconds=None, error=None)
    stage = 'GPIO'
    signal.signal(signal.SIGALRM, timed_out)
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    signal.alarm(35)
    GPIO.setmode(GPIO.BCM)
    bus = spi = dmd = None
    try:
        stage = 'I2C'
        bus = smbus.SMBus(1)
        result['checks']['I2C'] = '接口已打开，设备通信待验证'
        stage = 'SPI'
        spi = spidev.SpiDev()
        spi.open(0, 0)
        spi.max_speed_hz = 125000000
        spi.mode = 3
        result['checks']['SPI'] = '接口已打开（不验证图像传输）'
        stage = '启动 / I2C通信'
        start = time.monotonic()
        dmd = DLPC1438(bus, spi)
        result['startup_seconds'] = round(time.monotonic() - start, 3)
        result['checks']['I2C'] = '设备寄存器响应正常'
        result['checks']['启动'] = '通过'
        print(f'Startup OK: {time.monotonic() - start:.3f}s', flush=True)
        dmd.stop_exposure()
        stage = '复用'
        start = time.monotonic()
        DLPC1438(bus, spi)
        print(f'Reuse OK: {time.monotonic() - start:.3f}s', flush=True)
        result['checks']['复用'] = '通过'
        stage = '待机'
        dmd.switch_mode(Mode.STANDBY)
        result['checks']['待机'] = '通过'
        result['ok'] = True
        print('Standby OK; no exposure command sent', flush=True)
    except Exception as error:
        result['error'] = f'{stage}: {type(error).__name__}: {error}'
        result['checks'][stage] = '失败'
        raise
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            signal.alarm(8)
            GPIO.setup(DLPC1438.PROJ_ON, GPIO.OUT, initial=GPIO.LOW)
            if spi:
                spi.close()
            if bus:
                bus.close()
            GPIO.cleanup()
            result['checks']['关闭'] = '通过'
        except Exception as error:
            result['ok'] = False
            result['error'] = f"{result['error'] or ''} 关闭: {type(error).__name__}: {error}".strip()
            raise
        finally:
            signal.alarm(0)
            if args.result:
                temporary = args.result.with_suffix('.tmp')
                temporary.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
                temporary.replace(args.result)


if __name__ == '__main__':
    main()
