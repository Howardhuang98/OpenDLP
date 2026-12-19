"""Read-only host metrics, cached for five seconds; unsupported sensors return null."""
import os
from pathlib import Path
import shutil
import threading
import time


class MachineStatus:
    def __init__(self, disk_path, proc='/proc', thermal='/sys/class/thermal', clock=time.monotonic):
        self.disk_path, self.proc, self.thermal = Path(disk_path), Path(proc), Path(thermal)
        self.clock, self.last, self.cached, self.previous_cpu = clock, None, None, None
        self.lock = threading.Lock()

    def read(self):
        with self.lock:
            tick = self.clock()
            if self.last is not None and tick - self.last < 5:
                return dict(self.cached)
            result = dict(cpu_percent=None, memory_used=None, memory_total=None,
                          temperature_c=None, disk_used=None, disk_total=None, uptime_seconds=None)
            try:
                info = dict(line.split(':', 1) for line in (self.proc/'meminfo').read_text().splitlines() if ':' in line)
                total = int(info['MemTotal'].split()[0]) * 1024
                available = int(info['MemAvailable'].split()[0]) * 1024
                if 0 <= available <= total and total > 0:
                    result.update(memory_total=total, memory_used=total-available)
            except (OSError, ValueError, KeyError, IndexError):
                pass
            try:
                uptime = float((self.proc/'uptime').read_text().split()[0])
                if 0 <= uptime < 1e12:
                    result['uptime_seconds'] = int(uptime)
                values = list(map(int, (self.proc/'stat').read_text().splitlines()[0].split()[1:9]))
                total, idle = sum(values), values[3] + (values[4] if len(values) > 4 else 0)
                if self.previous_cpu:
                    delta, idle_delta = total-self.previous_cpu[0], idle-self.previous_cpu[1]
                    if delta > 0:
                        result['cpu_percent'] = round(max(0, min(100, 100*(delta-idle_delta)/delta)), 1)
                self.previous_cpu = total, idle
            except (OSError, ValueError, IndexError):
                pass
            try:
                for zone in sorted(self.thermal.glob('thermal_zone*')):
                    kind = (zone/'type').read_text().strip().lower()
                    if 'cpu' in kind or 'soc' in kind:
                        temperature = float((zone/'temp').read_text()) / 1000
                        if -40 <= temperature <= 150:
                            result['temperature_c'] = round(temperature, 1)
                            break
            except (OSError, ValueError):
                pass
            try:
                disk = shutil.disk_usage(self.disk_path)
                result.update(disk_used=disk.used, disk_total=disk.total)
            except OSError:
                pass
            if os.name == 'nt':
                self._windows(result)
            self.last, self.cached = tick, result
            return dict(result)

    def _windows(self, result):
        # Local simulator shows the actual development host, never fake Pi values.
        import ctypes
        class Memory(ctypes.Structure):
            _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [
                (key, ctypes.c_ulonglong) for key in ('total', 'available', 'page_total', 'page_available',
                                                    'virtual_total', 'virtual_available', 'extended')]
        try:
            memory = Memory()
            memory.length = ctypes.sizeof(memory)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
                result.update(memory_total=memory.total, memory_used=memory.total-memory.available)
            ctypes.windll.kernel32.GetTickCount64.restype = ctypes.c_ulonglong
            result['uptime_seconds'] = ctypes.windll.kernel32.GetTickCount64() // 1000
            class FileTime(ctypes.Structure):
                _fields_ = [('low', ctypes.c_ulong), ('high', ctypes.c_ulong)]
                def ticks(self):
                    return (self.high << 32) | self.low
            idle, kernel, user = FileTime(), FileTime(), FileTime()
            if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
                total, idle_ticks = kernel.ticks()+user.ticks(), idle.ticks()
                if self.previous_cpu:
                    delta, idle_delta = total-self.previous_cpu[0], idle_ticks-self.previous_cpu[1]
                    if delta > 0:
                        result['cpu_percent'] = round(max(0, min(100, 100*(delta-idle_delta)/delta)), 1)
                self.previous_cpu = total, idle_ticks
        except (AttributeError, OSError):
            pass
