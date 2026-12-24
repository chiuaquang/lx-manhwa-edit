"""Opt-in free preview gateway. The shared client code is NOT an admin secret."""
import asyncio
import hmac
import json
import os
import re
import secrets
import tempfile
import time
from collections import deque
from dataclasses import dataclass, field

from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse, FileResponse
from pathlib import Path

from main import app as engine_app
from progress_state import progress_path, STAGES, write_progress

PUBLIC_ROUTES = {
    ('GET', '/health'), ('GET', '/fonts'),
    ('POST', '/translate'), ('POST', '/edit/mask'), ('POST', '/edit/inpaint'),
    ('POST', '/edit/ocr'), ('POST', '/edit/translate'),
}
PUBLIC_CODE = 'lx-manhwa-free-v1'
MAX_BODY = 32 * 1024 * 1024
# 25 MP RGB PNG, or two 12 MP images within editable JSON/base64, fit this
# bound even with poor compression. Results are private temporary files, not RAM
# caches or public object URLs.
MAX_RESULT = 128 * 1024 * 1024
JOB_PATH = '/translate/jobs'
JOB_ROUTE = re.compile(r'^/translate/jobs/([0-9a-f]{48})(/result)?$')
SAFE_HEADERS = {b'content-type', b'x-bt-mode', b'x-bt-changed', b'x-bt-provider',
                b'x-bt-blocks-rendered', b'x-bt-blocks-skipped',
                b'x-bt-blocks-unsafe', b'x-bt-warm'}
TERMINAL = {'done', 'failed', 'cancelled'}


@dataclass
class TranslationJob:
    id: str
    state: str = 'running'
    status_code: int = 502
    path: str | None = None
    size: int = 0
    headers: dict[str, str] = field(default_factory=dict)
    task: asyncio.Task | None = None
    timer: asyncio.TimerHandle | None = None
    finished: float = 0
    cancelled: bool = False
    downloads: int = 0
    forget: bool = False
    progress_file: str | None = None
    created: float = field(default_factory=time.monotonic)


class PublicGateway:
    def __init__(self, backend, token_getter=None, *, max_body=MAX_BODY,
                 per_minute=24, max_result=MAX_RESULT, max_jobs=3,
                 job_ttl=600, temp_dir=None, max_pending=0, web_root=None):
        self.backend = backend
        self.web_root = Path(web_root).resolve() if web_root is not None else None
        self.token_getter = token_getter or (lambda: os.getenv('BT_TOKEN', ''))
        self.max_body = max_body
        self.per_minute = per_minute
        self.max_result = max_result
        self.max_jobs = max_jobs
        self.job_ttl = job_ttl
        self.temp_dir = temp_dir
        self.active = False
        self.receiving = False
        self.max_pending = max(0,min(2,int(max_pending)))
        self.pending = deque()
        self.times = deque()
        self.jobs: dict[str, TranslationJob] = {}

    def _authorized(self, scope):
        values = [v for k, v in scope['headers'] if k == b'authorization']
        expected = ('Bearer ' + PUBLIC_CODE).encode()
        return len(values) == 1 and hmac.compare_digest(values[0], expected)

    @staticmethod
    def _job_headers():
        # Job IDs are capability URLs. Absolutely do not cache job state or data
        # in a shared CDN cache, browser cache, or intermediary.
        return {'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff',
                'Referrer-Policy': 'no-referrer'}

    def _discard(self, job):
        if job.path:
            try:
                os.unlink(job.path)
            except FileNotFoundError:
                pass
            job.path = None

    def _expire(self, job):
        job.forget = True
        if job.task is not None or job.downloads:
            return
        self._discard(job)
        if job.timer:
            job.timer.cancel()
            job.timer = None
        self.jobs.pop(job.id, None)

    def _make_room(self):
        # Never evict an active or downloading job. Retain completed results
        # until their TTL unless the bounded store needs room for a new result.
        if len(self.jobs) < self.max_jobs:
            return True
        candidates = [j for j in self.jobs.values()
                      if j.task is None and not j.downloads and j.state in TERMINAL]
        if not candidates:
            return False
        self._expire(min(candidates, key=lambda j: j.finished))
        return len(self.jobs) < self.max_jobs

    def _start_next(self):
        if self.active:
            return
        while self.pending:
            job,internal,raw=self.pending.popleft()
            if job.cancelled or job.forget:
                self._expire(job)
                continue
            self.active=True
            job.task=asyncio.create_task(self._run_job(job,internal,raw))
            return

    def _launch_or_queue(self, job, internal, raw):
        if self.active:
            self.pending.append((job,internal,raw))
        else:
            self.active=True
            job.task=asyncio.create_task(self._run_job(job,internal,raw))

    async def _run_job(self, job, internal, raw):
        """Capture a private /translate response after the public POST has returned.

        Cancelling a public job does NOT cancel the sync FastAPI subprocess:
        releasing the single-job gate before it really ends would allow
        concurrent heavy CPU work. Instead discard its output, then release.
        """
        status = 502
        complete = False
        started = False
        consumed = False
        context_token=None
        try:
            with tempfile.NamedTemporaryFile(prefix='lx-progress-',dir=self.temp_dir,delete=False) as status_file:
                job.progress_file=status_file.name
            context_token=progress_path.set(job.progress_file)
            write_progress('starting')
            # NamedTemporaryFile creates a mode 0600 file. Even a failed reply
            # is kept only until the worker exits; no input is written here.
            with tempfile.NamedTemporaryFile(prefix='lx-translation-', dir=self.temp_dir,
                                             delete=False) as output:
                job.path = output.name

                async def receive():
                    nonlocal consumed
                    if not consumed:
                        consumed = True
                        return {'type': 'http.request', 'body': raw, 'more_body': False}
                    # Independent synthetic request, not a disconnected POST.
                    # A streaming ASGI backend may wait for disconnect.
                    await asyncio.Event().wait()

                async def capture(message):
                    nonlocal status, complete, started
                    if message['type'] == 'http.response.start':
                        started = True
                        status = message['status']
                        for key, value in message.get('headers', []):
                            if key.lower() in SAFE_HEADERS:
                                job.headers[key.decode('ascii').lower()] = value.decode('latin-1')
                    elif message['type'] == 'http.response.body':
                        data = message.get('body', b'')
                        if status == 200 and not job.cancelled:
                            if job.size + len(data) > self.max_result:
                                raise ValueError('result too large')
                            if data:
                                await asyncio.to_thread(output.write, data)
                                job.size += len(data)
                        complete = not message.get('more_body', False)

                await self.backend(internal, receive, capture)
                output.flush()
            media = job.headers.get('content-type', '').split(';', 1)[0].strip().lower()
            if job.cancelled:
                job.state = 'cancelled'
            elif (started and complete and status == 200 and job.size and
                  media in ('image/png', 'application/json') and
                  job.headers.get('x-bt-mode') in ('engine', 'demo')):
                job.status_code = 200
                job.state = 'done'
            else:
                job.status_code = status if 400 <= status <= 599 else 502
                job.state = 'failed'
        except asyncio.CancelledError:
            job.cancelled = True
            job.state = 'cancelled'
            raise
        except Exception:
            # Never relay traceback, backend token, internal headers or
            # upstream HTML/error content to someone with the public code.
            job.state = 'cancelled' if job.cancelled else 'failed'
            job.status_code = 502
        finally:
            if context_token is not None:progress_path.reset(context_token)
            if job.progress_file:
                try:os.unlink(job.progress_file)
                except OSError:pass
                try:os.unlink(os.path.splitext(job.progress_file)[0]+'.writing')
                except OSError:pass
                job.progress_file=None
            if job.state != 'done':
                self._discard(job)
                job.size = 0
                job.headers.clear()
            job.finished = time.monotonic()
            job.task = None
            self.active = False
            self._start_next()
            if job.forget:
                self._expire(job)
            else:
                job.timer = asyncio.get_running_loop().call_later(
                    max(0, self.job_ttl), self._expire, job)

    async def _job_request(self, scope, receive, send, match):
        headers = self._job_headers()
        async def error(code, detail):
            await JSONResponse({'detail': detail}, status_code=code,
                               headers=headers)(scope, receive, send)
        if not self._authorized(scope):
            return await error(401, 'Use the public client connection code')
        job = self.jobs.get(match[1])
        if job is None or job.forget:
            return await error(404, 'Translation job unavailable or expired')
        method, result = scope['method'], match[2]
        if method == 'DELETE' and not result:
            job.cancelled = True
            job.state = 'cancelled'
            # Queued jobs own bounded in-memory upload data, not an active
            # worker. Remove that input immediately on cancellation.
            self.pending=deque(entry for entry in self.pending if entry[0] is not job)
            self._expire(job)
            # If the subprocess was already running, keep the single-job gate
            # locked until it finishes even though the ID is now inaccessible.
            return await Response(status_code=204, headers=headers)(scope, receive, send)
        if method != 'GET':
            return await error(405, 'Method not allowed')
        if not result:
            queued=any(entry[0] is job for entry in self.pending)
            stage='queued' if queued else ('starting' if job.state=='running' else job.state)
            if job.progress_file and not queued and job.state=='running':
                try:
                    with open(job.progress_file,'r',encoding='utf-8') as f:
                        value=json.loads(f.read(1024)).get('stage')
                    if value in STAGES:stage=value
                except (OSError,ValueError,TypeError,AttributeError):
                    pass
            return await JSONResponse(
                {'id': job.id, 'state': job.state, 'queued':queued, 'stage':stage,
                 'elapsed_seconds':max(0,int(time.monotonic()-job.created)),
                 'http_status': job.status_code if job.state == 'failed' else None},
                headers=headers)(scope, receive, send)
        if job.state != 'done' or not job.path:
            return await error(409, 'Translation result is not ready')
        if job.downloads >= 2:
            return await error(429, 'Too many simultaneous result downloads')
        try:
            # Open synchronously before any await to avoid a delete/open race.
            handle = open(job.path, 'rb')
        except OSError:
            return await error(404, 'Translation result is unavailable')
        job.downloads += 1
        async def chunks():
            while True:
                part = await asyncio.to_thread(handle.read, 256 * 1024)
                if not part:
                    break
                yield part
        try:
            await StreamingResponse(chunks(), status_code=200,
                    headers={**headers, **job.headers,
                             'content-length': str(job.size)})(scope, receive, send)
        finally:
            handle.close()
            job.downloads -= 1
            if job.forget:
                self._expire(job)

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            if scope['type'] == 'lifespan':
                async def lifecycle_send(message):
                    if message['type'] == 'lifespan.shutdown.complete':
                        for job in list(self.jobs.values()):
                            job.cancelled = True
                            self._expire(job)
                    await send(message)
                await self.backend(scope, receive, lifecycle_send)
            else:
                await self.backend(scope, receive, send)
            return
        async def error(status, detail, headers=None):
            await JSONResponse({'detail': detail}, status_code=status,
                               headers=headers)(scope, receive, send)
        route = (scope['method'], scope['path'])
        if self.web_root is not None and route[0] in ('GET','HEAD'):
            static = {
                '/': ('index.html', 'text/html'),
                '/static/style.css': ('style.css', 'text/css'),
                '/static/app.js': ('app.js', 'text/javascript'),
                '/static/series.js': ('series.js', 'text/javascript'),
                '/static/editor.js': ('editor.js', 'text/javascript'),
                '/static/editor.css': ('editor.css', 'text/css'),
                '/static/translate.js': ('translate.js', 'text/javascript'),
                '/static/lx.svg': ('lx.svg', 'image/svg+xml'),
                '/static/mascot.svg': ('mascot.svg', 'image/svg+xml'),
                '/static/avatar.svg': ('avatar.svg', 'image/svg+xml'),
                '/static/snowbear-avatar.webp': ('snowbear-avatar.webp', 'image/webp'),
                '/static/snowbear-hero.webp': ('snowbear-hero.webp', 'image/webp'),
                '/static/provider-google.png': ('provider-google.png', 'image/png'),
                '/static/provider-index.png': ('provider-index.png', 'image/png'),
                '/static/provider-gemini.png': ('provider-gemini.png', 'image/png'),
                '/static/provider-deepseek.png': ('provider-deepseek.png', 'image/png'),
                '/static/provider-openai.png': ('provider-openai.png', 'image/png'),
                '/static/pose-chapters.png': ('pose-chapters.png', 'image/png'),
                '/static/pose-glossary.png': ('pose-glossary.png', 'image/png'),
                '/static/pose-characters.png': ('pose-characters.png', 'image/png'),
                '/static/pose-project.png': ('pose-project.png', 'image/png'),
                '/static/fonts.js': ('fonts.js', 'text/javascript'),
                '/static/fonts.css': ('fonts.css', 'text/css'),
            }
            fonts = {name: folder for name,folder in (
                ('PatrickHand-Regular.ttf','patrickhand'),
                ('Bangers-Regular.ttf','bangers'),('Nunito-BlackItalic.ttf','nunito'))}
            path = route[1]
            entry=static.get(path)
            file=None
            if entry is not None:
                filename,media=entry
                file=self.web_root/filename
            elif path.startswith('/static/fonts/') and path.rsplit('/',1)[-1] in fonts and path.count('/')==3:
                name=path.rsplit('/',1)[-1]
                file=Path(__file__).resolve().parent/'fonts'/fonts[name]/name
                media='font/ttf'
            if file is not None and file.is_file():
                headers={'Cache-Control':'no-cache', 'X-Content-Type-Options':'nosniff',
                  'Referrer-Policy':'no-referrer',
                  'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; font-src 'self' blob: data:; connect-src 'self' https://generativelanguage.googleapis.com https://api.openai.com https://api.deepseek.com; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"}
                return await FileResponse(file, media_type=media, headers=headers)(scope,receive,send)
        submit = route == ('POST', JOB_PATH)
        job_match = JOB_ROUTE.fullmatch(scope['path'])
        if scope.get('query_string'):
            return await error(404, 'Not available on the public preview')
        if job_match:
            return await self._job_request(scope, receive, send, job_match)
        if not submit and route not in PUBLIC_ROUTES:
            return await error(404, 'Not available on the public preview')
        # Health and font catalogue carry no private token or account information.
        if route[0] == 'GET':
            await self.backend(scope, receive, send)
            return
        headers = dict(scope['headers'])
        if not self._authorized(scope):
            return await error(401, 'Use the public client connection code')
        private = self.token_getter()
        if not private:
            return await error(503, 'Preview server not configured')
        if not headers.get(b'content-type', b'').lower().startswith(b'multipart/form-data;'):
            return await error(415, 'Multipart form required')
        try:
            size = int(headers.get(b'content-length', b'-1'))
        except ValueError:
            return await error(400, 'Invalid content length')
        if size < 0:
            return await error(411, 'Content length required')
        if size > self.max_body:
            return await error(413, 'Preview upload exceeds 32 MiB')
        now = time.monotonic()
        while self.times and now - self.times[0] >= 60:
            self.times.popleft()
        # Keep one executing CPU task, plus at most two explicitly enabled
        # waiting jobs. The bounded upload receiver prevents concurrent body
        # buffering; a waiting job continues to report 'running' to old APKs.
        queue_full=self.active and (not submit or len(self.pending)>=self.max_pending)
        if self.receiving or queue_full or len(self.times) >= self.per_minute:
            return await error(429, 'Free server busy; retry later', {'Retry-After': '10'})
        self.receiving=True
        self.times.append(now)
        transferred = False
        started_sync = False
        try:
            body = bytearray()
            deadline = time.monotonic() + 60
            while True:
                try:
                    item = await asyncio.wait_for(receive(), max(0.001, deadline - time.monotonic()))
                except asyncio.TimeoutError:
                    return await error(408, 'Upload timed out')
                if item['type'] == 'http.disconnect':
                    return
                if item['type'] != 'http.request':
                    continue
                body.extend(item.get('body', b''))
                if len(body) > self.max_body or len(body) > size:
                    return await error(413, 'Preview upload too large')
                if not item.get('more_body', False):
                    break
            if len(body) != size:
                return await error(400, 'Invalid content length')
            raw = bytes(body)
            del body
            async def replay():
                return {'type': 'http.request', 'body': raw, 'more_body': False}
            # Only relay approved free providers, no access to configured paid
            # models or arbitrary endpoints. Reject duplicate selector fields.
            request = Request(scope, replay)
            try:
                async with request.form(max_files=2, max_fields=30) as form:
                    if submit or route[1] == '/translate':
                        vals = form.getlist('provider')
                        if len(vals) > 1 or (vals and vals[0] not in ('google','index-2b','index-9b','index-35b','ocr-only')):
                            return await error(400, 'Public preview supports Google, Index Translate Free, or OCR-only')
                        if vals == ['ocr-only'] and form.getlist('editable') != ['true']:
                            return await error(400, 'OCR-only requires editable=true')
                    if route[1] == '/edit/inpaint':
                        vals = form.getlist('method')
                        # Only expose models explicitly installed by the
                        # operator. No live request downloads weights, changes
                        # device selection or opens arbitrary file paths.
                        allowed={'configured','opencv-tela'}
                        if os.getenv('LX_PUBLIC_NEURAL_INPAINT')=='1':
                            root=os.getenv('BT_ROOT','')
                            for model, filename in (('aot','aot_inpainter.ckpt'),('lama_large_512px','lama_large_512px.ckpt')):
                                if root and os.path.isfile(os.path.join(root,'data','models',filename)):
                                    allowed.add(model)
                        if len(vals) > 1 or (vals and vals[0] not in allowed):
                            return await error(400, 'Inpaint model is not installed or enabled on this server')
            except Exception:
                return await error(400, 'Invalid multipart form')
            # Do not allow the public client to override authorization.
            internal = dict(scope)
            internal['headers'] = [(k, v) for k, v in scope['headers'] if k != b'authorization']
            internal['headers'].append((b'authorization', ('Bearer ' + private).encode()))
            if submit:
                if not self._make_room():
                    return await error(429, 'Result store busy; retry later', {'Retry-After': '10'})
                internal['path'] = '/translate'
                internal['raw_path'] = b'/translate'
                job = TranslationJob(secrets.token_hex(24))
                self.jobs[job.id] = job
                self._launch_or_queue(job,internal,raw)
                transferred = True
                return await JSONResponse({'id': job.id, 'state': 'running'},
                        status_code=202, headers=self._job_headers())(scope, receive, send)
            consumed = False
            async def forwarded_receive():
                nonlocal consumed
                if not consumed:
                    consumed = True
                    return await replay()
                return await receive()
            self.active=True
            started_sync=True
            await self.backend(internal, forwarded_receive, send)
        finally:
            self.receiving=False
            if started_sync:
                self.active=False
                self._start_next()


try:
    _max_pending=int(os.getenv('LX_PUBLIC_MAX_PENDING','0'))
except ValueError:
    _max_pending=0
app = PublicGateway(engine_app,max_pending=_max_pending, web_root=Path(__file__).resolve().parent.parent/'web'/'static')
