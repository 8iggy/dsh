"""Loopback studio. Run python -B studio/web_server.py to serve only."""
import io
import json
import re
import shutil
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

HERE = Path(__file__).resolve().parent
OUTPUT = Path(Path(__file__).resolve().parents[1] / 'local-sd' / 'output')
TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp',
         '.js': 'text/javascript; charset=utf-8', '.html': 'text/html; charset=utf-8',
         '.css': 'text/css; charset=utf-8'}


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def dependencies():
    if __package__:
        from . import engine, prompt
    else:
        import engine, prompt
    return prompt, engine


def image_url(key):
    return '/api/image/' + key


class Studio:
    def __init__(self, data=HERE / '.studio', output=OUTPUT):
        self.uploads = data / 'uploads'
        self.uploads.mkdir(parents=True, exist_ok=True)
        self.db = data / 'history.sqlite3'
        self.lock = threading.Lock()
        self.job = None
        self.stop = threading.Event()
        with self.connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS images(
                id TEXT PRIMARY KEY, path TEXT UNIQUE, prompt TEXT, created REAL,
                favorite INTEGER DEFAULT 0, parent TEXT, upload INTEGER DEFAULT 0)''')
            known = {Path(path): key for key, path in db.execute('SELECT id,path FROM images')}
            parents = []
            for path in output.glob('*'):
                if (path in known or path.suffix.lower() not in ('.png', '.jpg', '.jpeg', '.webp')
                        or path.is_symlink() or not path.is_file()
                        or re.search(r'_(draft|base\d*)$', path.stem, re.I)
                        or path.with_stem(path.stem + '_x4').exists()):
                    continue
                try:
                    created = path.stat().st_mtime
                except OSError:
                    continue
                try:
                    meta = json.loads(path.with_suffix('.json').read_text(encoding='utf-8-sig'))
                except (OSError, ValueError, RecursionError):
                    meta = {}
                if not isinstance(meta, dict):
                    meta = {}
                key = known[path] = uuid4().hex
                text = str(meta.get('text') or meta.get('prompt') or '')
                db.execute('INSERT INTO images(id,path,prompt,created) VALUES(?,?,?,?)',
                           (key, str(path), text, created))
                if isinstance(meta.get('ref'), str):
                    parents.append((Path(meta['ref']), key))
            db.executemany('UPDATE images SET parent=? WHERE id=?',
                           [(known[p], key) for p, key in parents if p in known])

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            yield db

    def state(self):
        with self.lock, self.connect() as db:
            rows = db.execute('''SELECT id,prompt,created,favorite,parent FROM images
                                 WHERE upload=0 ORDER BY created DESC,rowid DESC''')
            items = [dict(id=k, url=image_url(k), prompt=t, created=c, favorite=bool(f), parent=p)
                     for k, t, c, f, p in rows]
            return dict(items=items, job=self.job.copy() if self.job else None)

    def lookup(self, key):
        if not isinstance(key, str):
            raise Problem(400, '图片 ID 无效')
        with self.connect() as db:
            row = db.execute('SELECT path FROM images WHERE id=?', (key,)).fetchone()
        if not row or not Path(row[0]).is_file():
            raise Problem(404, '图片不存在')
        return Path(row[0])

    def save(self, path, text='', parent=None, upload=False):
        key = uuid4().hex
        with self.connect() as db:
            db.execute('INSERT INTO images(id,path,prompt,created,parent,upload) VALUES(?,?,?,?,?,?)',
                       (key, str(path), text, time.time(), parent, upload))
        return key

    def upload(self, raw):
        from PIL import Image
        try:
            with Image.open(io.BytesIO(raw), formats=('PNG', 'JPEG', 'WEBP')) as image:
                if image.width * image.height > 32_000_000:
                    raise Problem(413, '图片超过 3200 万像素')
                suffix = '.' + image.format.lower()
                image.verify()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise Problem(400, '请上传有效的 PNG、JPEG 或 WebP 图片') from None
        path = self.uploads / (uuid4().hex + suffix)
        try:
            path.write_bytes(raw)
            key = self.save(path, upload=True)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return dict(id=key, url=image_url(key))

    def favorite(self, id=None, favorite=None):
        if not isinstance(id, str) or type(favorite) is not bool:
            raise Problem(400, '收藏参数错误')
        with self.connect() as db:
            if not db.execute('UPDATE images SET favorite=? WHERE id=? AND upload=0',
                              (favorite, id)).rowcount:
                raise Problem(404, '作品不存在')
        return dict(id=id, favorite=favorite)

    def generate(self, args):
        text, parent, mask_id = args.get('prompt'), args.get('ref'), args.get('mask')
        count, strength = args.get('count', 1), args.get('strength', 0.45)
        ratio, upscale = args.get('ratio', '1:1'), args.get('upscale', False)
        if not isinstance(text, str) or not text.strip() or len(text) > 8192 or '\0' in text:
            raise Problem(400, '请输入 1 至 8192 字的提示词')
        if type(count) is not int or not 1 <= count <= 4:
            raise Problem(400, '数量应为 1 至 4')
        if type(strength) not in (float, int) or not 0 <= strength <= 1:
            raise Problem(400, '重绘强度应在 0 到 1 之间')
        if ratio not in ('1:1', '2:3', '3:2') or type(upscale) is not bool:
            raise Problem(400, '画幅或高清参数错误')
        if mask_id is not None and parent is None:
            raise Problem(400, '使用蒙版需要参考图')
        ref = self.lookup(parent) if parent is not None else None
        mask = self.lookup(mask_id) if mask_id is not None else None
        with self.lock:
            if self.job and self.job['status'] == 'running':
                raise Problem(409, '已有任务正在运行')
            key = uuid4().hex
            self.job = dict(id=key, status='running', error='', result=None)
            self.stop = threading.Event()
            self.worker = threading.Thread(target=self.run, daemon=False,
                args=(text.strip(), parent, ref, mask, strength, count, ratio, upscale))
            try:
                self.worker.start()
            except RuntimeError as exc:
                self.job.update(status='error', error=str(exc))
                raise
        return dict(id=key)

    def run(self, text, parent, ref, mask, strength, count, ratio, upscale):
        status, error = 'done', ''
        try:
            prompt, engine = dependencies()
            english, _ = prompt.rewrite(text, editing=ref is not None)
            for _ in range(count):
                if self.stop.is_set():
                    break
                path, _, _ = engine.render(english, ref, mask, strength, self.stop,
                    offload=ref is not None, vae_tiling=ref is not None, ratio=ratio, upscale=upscale)
                with self.lock:
                    self.job['result'] = self.save(path, text, parent)
        except Exception as exc:
            status, error = 'error', str(exc) or type(exc).__name__
        with self.lock:
            if self.stop.is_set():
                status, error = 'cancelled', ''
            self.job.update(status=status, error=error)

    def cancel(self):
        with self.lock:
            self.stop.set()
        return {'ok': True}


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def log_message(self, *args):
        pass

    def headers_for(self, status, mime, size):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(size))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()

    def reply(self, obj, status=200):
        raw = json.dumps(obj).encode()
        self.headers_for(status, 'application/json; charset=utf-8', len(raw))
        self.wfile.write(raw)

    def send_error(self, code, message=None, explain=None):
        self.reply({'error': message or '请求错误'}, code)

    def do_GET(self):
        try:
            host = f'127.0.0.1:{self.server.server_port}'
            if self.headers.get_all('Host') != [host]:
                raise Problem(403, 'Host 无效')
            path = self.path.partition('?')[0]
            if self.command == 'POST':
                if (self.headers.get_all('Origin') != ['http://' + host]
                        or self.headers.get_all('X-Studio') != ['1']):
                    raise Problem(403, '请求来源无效')
                return self.reply(self.post(path))
            if path == '/health':
                return self.reply({'app': 'lan-studio'})
            if path == '/api/state':
                return self.reply(self.server.app.state())
            if path.startswith('/api/image/'):
                file = self.server.app.lookup(path[len('/api/image/'):])
            elif path in ('/', '/app.js', '/style.css'):
                file = HERE / 'web' / (path[1:] or 'index.html')
            else:
                file = None
            if not file or not file.is_file() or file.is_symlink():
                raise Problem(404, '资源不存在')
            with file.open('rb') as stream:
                self.headers_for(200, TYPES[file.suffix.lower()], file.stat().st_size)
                shutil.copyfileobj(stream, self.wfile)
        except Problem as exc:
            self.send_error(exc.status, str(exc))
        except (ConnectionError, TimeoutError):
            pass
        except Exception as exc:
            self.send_error(500, str(exc))

    do_POST = do_GET

    def post(self, path):
        app = self.server.app
        lengths = self.headers.get_all('Content-Length', [])
        if ('Transfer-Encoding' in self.headers or len(lengths) != 1
                or not re.fullmatch('[0-9]{1,10}', lengths[0])):
            raise Problem(400, '请求长度错误')
        n = int(lengths[0])
        if n > (32 * 1024 * 1024 if path == '/api/upload' else 128 * 1024):
            raise Problem(413, '请求体过大')
        raw = self.rfile.read(n)
        if len(raw) != n:
            raise Problem(400, '请求不完整')
        if path == '/api/upload':
            return app.upload(raw)
        try:
            args = json.loads(raw)
        except (ValueError, RecursionError):
            raise Problem(400, 'JSON 格式错误') from None
        if not isinstance(args, dict):
            raise Problem(400, '参数必须是 JSON 对象')
        if path == '/api/generate':
            return app.generate(args)
        if path == '/api/favorite':
            return app.favorite(args.get('id'), args.get('favorite'))
        if path == '/api/stop':
            return app.cancel()
        raise Problem(404, '接口不存在')


if __name__ == '__main__':
    with ThreadingHTTPServer(('127.0.0.1', 18764), Handler) as server:
        server.app = Studio()
        print('http://127.0.0.1:18764/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            server.app.cancel()
