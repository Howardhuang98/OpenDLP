"""Transactional exposure snapshots. No credentials, source uploads or hardware access."""
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import re
import sqlite3
import threading
import uuid


def now():
    return datetime.now(timezone.utc).isoformat()


class ExposureHistory:
    def __init__(self, path=None):
        if path is not None:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path) if path else ':memory:', check_same_thread=False, timeout=1)
        try:
            # One owner per archive, including CLI simulators on different ports.
            self.db.execute('PRAGMA locking_mode=EXCLUSIVE')
            self.db.execute('PRAGMA auto_vacuum=FULL')
            self.db.execute('''CREATE TABLE IF NOT EXISTS exposures (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
                created TEXT NOT NULL, finished TEXT, state TEXT NOT NULL,
                simulation INTEGER NOT NULL, config TEXT NOT NULL,
                image BLOB NOT NULL, thumbnail BLOB NOT NULL, error TEXT NOT NULL DEFAULT '')''')
            self.db.execute('''CREATE TABLE IF NOT EXISTS exposure_videos (
                id TEXT PRIMARY KEY, video BLOB NOT NULL, metadata TEXT NOT NULL)''')
            # A restarted controller cannot attest that an unfinished exposure completed.
            with self.db:
                self.db.execute("UPDATE exposures SET state='interrupted', finished=?, error=? WHERE state='running'",
                                (now(), '服务已重启，执行结果未知'))
        except sqlite3.Error:
            self.db.close()
            raise
        self.active_id = None

    @staticmethod
    def validate(identity):
        if not isinstance(identity, str) or not re.fullmatch(r'[a-f0-9]{32}', identity):
            raise ValueError('无效的历史记录编号')
        return identity

    def begin(self, image, job, simulation=False):
        png, thumb = io.BytesIO(), io.BytesIO()
        image.save(png, format='PNG')
        preview = image.copy()
        preview.thumbnail((320, 180))
        preview.save(thumb, format='PNG')
        # Explicit allowlist prevents accidental persistence of upload or network secrets.
        config = {key: job[key] for key in ('seconds', 'frames', 'pwm', 'image_meta', 'calibration', 'record', 'matrix') if key in job}
        identity = uuid.uuid4().hex
        with self.lock:
            if self.active_id:
                raise RuntimeError('上一条曝光记录尚未保存，请重试')
            with self.db:
                self.db.execute('''INSERT INTO exposures
                    (id, created, state, simulation, config, image, thumbnail) VALUES (?, ?, 'running', ?, ?, ?, ?)''',
                    (identity, now(), int(simulation), json.dumps(config, ensure_ascii=False, allow_nan=False),
                     png.getvalue(), thumb.getvalue()))
            self.active_id = identity
        return identity

    def finish(self, state, error=''):
        if state not in ('completed', 'stopped', 'failed', 'interrupted'):
            raise ValueError('无效的执行状态')
        with self.lock:
            with self.db:
                if self.active_id:
                    self.db.execute('UPDATE exposures SET state=?, finished=?, error=? WHERE id=?',
                                    (state, now(), error, self.active_id))
            self.active_id = None

    def list(self, before=None):
        try:
            cursor = int(before) if before is not None else 9223372036854775807
            if not 0 < cursor <= 9223372036854775807:
                raise ValueError()
        except (TypeError, ValueError):
            raise ValueError('无效的分页参数') from None
        with self.lock:
            rows = self.db.execute('''SELECT sequence, id, created, state, simulation, config
                FROM exposures WHERE sequence < ? ORDER BY sequence DESC LIMIT 21''', (cursor,)).fetchall()
        records = []
        for sequence, identity, created, state, simulation, raw in rows[:20]:
            config = json.loads(raw)
            records.append(dict(id=identity, created=created, state=state, simulation=bool(simulation),
                                seconds=config['seconds'], pwm=config['pwm'],
                                source=config.get('image_meta', {}).get('source', '')))
        return dict(records=records, next=rows[19][0] if len(rows) > 20 else None)

    def get(self, identity, asset=None):
        identity = self.validate(identity)
        with self.lock:
            if asset == 'video':
                row = self.db.execute('SELECT video FROM exposure_videos WHERE id=?', (identity,)).fetchone()
                if not row:
                    raise FileNotFoundError('录像不存在')
                return row[0]
            if asset in ('image', 'thumbnail'):
                column = 'image' if asset == 'image' else 'thumbnail'
                row = self.db.execute(f'SELECT {column} FROM exposures WHERE id=?', (identity,)).fetchone()
                if not row:
                    raise FileNotFoundError('记录不存在')
                return row[0]
            row = self.db.execute('SELECT created, finished, state, simulation, config, error FROM exposures WHERE id=?',
                                  (identity,)).fetchone()
            video = self.db.execute('SELECT metadata FROM exposure_videos WHERE id=?', (identity,)).fetchone()
        if not row:
            raise FileNotFoundError('记录不存在')
        return dict(id=identity, created=row[0], finished=row[1], state=row[2], simulation=bool(row[3]),
                    config=json.loads(row[4]), error=row[5], video=json.loads(video[0]) if video else None)

    def save_video(self, identity, video, metadata):
        self.validate(identity)
        if not video or len(video) > 32 * 1024 * 1024:
            raise ValueError('录像大小超出限制')
        with self.lock, self.db:
            if identity != self.active_id:
                raise RuntimeError('录像对应的任务已结束')
            self.db.execute('INSERT INTO exposure_videos VALUES (?, ?, ?)',
                            (identity, video, json.dumps(metadata, ensure_ascii=False)))

    def delete(self, identity):
        identity = self.validate(identity)
        with self.lock, self.db:
            if identity == self.active_id:
                raise RuntimeError('曝光进行中，不能删除此记录')
            self.db.execute('DELETE FROM exposure_videos WHERE id=?', (identity,))
            cursor = self.db.execute('DELETE FROM exposures WHERE id=?', (identity,))
            if not cursor.rowcount:
                raise FileNotFoundError('记录不存在')
        return dict(deleted=identity)

    def close(self):
        with self.lock:
            self.db.close()


def history_response(history, path):
    """Shared authenticated GET dispatcher; caller holds its task lock."""
    from urllib.parse import urlsplit, parse_qs
    url = urlsplit(path)
    if url.path == '/api/history':
        return history.list(parse_qs(url.query).get('before', [None])[0]), 'application/json; charset=utf-8'
    parts = url.path.split('/')
    if len(parts) not in (4, 5) or parts[:3] != ['', 'api', 'history']:
        raise FileNotFoundError('记录不存在')
    asset = parts[4] if len(parts) == 5 else None
    if asset not in (None, 'image', 'thumbnail', 'video'):
        raise FileNotFoundError('记录不存在')
    return history.get(parts[3], asset), ('video/mp4' if asset == 'video' else 'image/png') if asset else 'application/json; charset=utf-8'


# SQLite errors must produce HTTP errors rather than silently skipping archival.
StorageError = sqlite3.Error
