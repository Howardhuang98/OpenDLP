"""Pure in-memory OTA demonstration. No network, files, hardware or processes."""
import time


class SimulatedOTA:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.started = None
        self.checked = False
        self.done = False

    def status(self):
        elapsed = self.clock() - self.started if self.started is not None else None
        if elapsed is not None and elapsed >= 6:
            self.done = True
        active = elapsed is not None and not self.done
        phase = ('downloading' if elapsed < 2 else 'installing' if elapsed < 4 else 'verifying') if active else 'done' if self.done else 'idle'
        messages = {'downloading': '模拟下载中…（不连接 GitHub）', 'installing': '模拟安装中…（不修改文件）',
                    'verifying': '模拟启动检查中…（不重启服务）', 'done': '模拟更新完成；没有安装任何软件',
                    'idle': '发现演示版本，可体验安装流程' if self.checked else '点击检查更新，演示完整流程'}
        return dict(simulation=True, repository='Howardhuang98/elegoo-mars-4-dlp-controller', current='v0.2',
                    latest='v0.3' if self.checked else None, notes='仅为演示，不代表 GitHub 存在此版本。' if self.checked else '',
                    enabled=True, busy=active, phase=phase, available=self.checked and not self.done,
                    message=messages[phase], transaction=None)

    def check(self):
        if self.status()['busy']:
            raise RuntimeError('模拟更新中，请稍候')
        self.started = None
        self.done = False
        self.checked = True
        return self.status()

    def install(self, payload):
        state = self.status()
        if state['busy'] or not state['available']:
            raise RuntimeError('请先检查更新，或等待模拟更新完成')
        if payload.get('confirm') is not True or payload.get('version') != 'v0.3':
            raise ValueError('请确认安装演示版本')
        self.started = self.clock()
        return self.status()
