import asyncio
import io
import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import Response
from PIL import Image

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from public_gateway import PublicGateway, PUBLIC_CODE
from main import app as engine_app
from progress_state import write_progress

AUTH = {'Authorization': f'Bearer {PUBLIC_CODE}'}
JOB_PATH = '/translate/jobs'


class AsyncJobTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.calls = 0
        self.result = b'engine rendered result'
        self.output_status = 200
        self.output_headers = {'X-BT-Mode': 'engine', 'X-BT-Changed': '1',
                               'X-BT-Blocks-Rendered': '2',
                               'X-BT-Blocks-Skipped': '1',
                               'X-BT-Provider': 'ocr-only',
                               'X-Private-Header': 'private-server-token'}
        backend = FastAPI()

        @backend.post('/translate')
        @backend.post('/edit/inpaint')
        async def translate(request: Request):
            self.calls += 1
            self.assertEqual(request.headers.get('authorization'), 'Bearer private-server-token')
            async with request.form() as form:
                self.assertIn(form.get('provider'), ('google', 'index-2b', None))
                self.assertEqual(await form['image'].read(), b'original')
            write_progress("ocr")
            self.entered.set()
            await self.release.wait()
            if self.output_status != 200:
                # Ensure the public error body is sanitized.
                raise HTTPException(self.output_status, 'private-server-token')
            return Response(self.result, media_type='image/png', headers=self.output_headers)

        self.gateway = PublicGateway(backend, lambda: 'private-server-token',
                                     temp_dir=self.temp.name, job_ttl=60,
                                     max_jobs=2, per_minute=100)
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.gateway), base_url='https://lx.test')
        self.addAsyncCleanup(self.http.aclose)

    async def asyncTearDown(self):
        self.release.set()
        tasks = [j.task for j in self.gateway.jobs.values() if j.task]
        if tasks:
            await asyncio.gather(*tasks)
        for j in list(self.gateway.jobs.values()):
            self.gateway._expire(j)

    async def submit(self, path=JOB_PATH, headers=AUTH, data=None):
        return await self.http.post(path, headers=headers,
                                    data=data or {'provider':'index-2b'},
                                    files={'image': ('page.png', b'original', 'image/png')})

    async def finished(self, job):
        for _ in range(400):
            response = await self.http.get(f'{JOB_PATH}/{job}', headers=AUTH)
            if response.status_code != 200 or response.json()['state'] != 'running':
                return response
            await asyncio.sleep(.005)
        self.fail('worker did not finish')

    async def test_post_returns_before_worker_and_result_headers_bytes(self):
        accepted = await asyncio.wait_for(self.submit(), timeout=.5)
        self.assertEqual(accepted.status_code, 202)
        job = accepted.json()['id']
        self.assertRegex(job, r'^[0-9a-f]{48}$')
        self.assertIn('no-store', accepted.headers['cache-control'])
        await asyncio.wait_for(self.entered.wait(), timeout=1)
        state=(await self.http.get(JOB_PATH+'/'+job,headers=AUTH)).json()
        self.assertEqual(state['state'],'running')
        self.assertEqual(state['stage'],'ocr')
        self.assertIsInstance(state['elapsed_seconds'],int)
        self.assertEqual((await self.http.get(JOB_PATH+'/'+job+'/result',
                                              headers=AUTH)).status_code, 409)
        self.assertEqual((await self.submit()).status_code, 429)
        self.assertEqual((await self.submit('/edit/inpaint')).status_code, 429)
        self.release.set()
        status = await self.finished(job)
        self.assertEqual(status.json()['state'], 'done')
        result = await self.http.get(JOB_PATH+'/'+job+'/result', headers=AUTH)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.content, self.result)
        self.assertEqual(result.headers['x-bt-mode'], 'engine')
        self.assertEqual(result.headers['x-bt-changed'], '1')
        self.assertEqual(result.headers['x-bt-provider'], 'ocr-only')
        self.assertEqual(result.headers['x-bt-blocks-rendered'], '2')
        self.assertNotIn('x-private-header', result.headers)
        self.assertIn('no-store', result.headers['cache-control'])
        self.assertEqual(len(list(Path(self.temp.name).glob('*'))), 1)
        path = JOB_PATH+'/'+job
        self.assertEqual((await self.http.delete(path, headers=AUTH)).status_code, 204)
        self.assertEqual((await self.http.get(path, headers=AUTH)).status_code, 404)
        self.assertEqual(list(Path(self.temp.name).glob('*')), [])

    async def test_auth_and_provider_allowlist(self):
        self.assertEqual((await self.submit(headers={})).status_code, 401)
        self.assertEqual((await self.submit(headers={'Authorization':'Bearer private-server-token'})).status_code, 401)
        self.assertEqual((await self.submit(data={'provider':'configured'})).status_code, 400)
        self.assertEqual((await self.submit(data={'provider':['index-2b','configured']})).status_code, 400)
        accepted = await self.submit()
        path = JOB_PATH+'/'+accepted.json()['id']
        for suffix in ('','/result'):
            self.assertEqual((await self.http.get(path+suffix)).status_code, 401)
        self.assertEqual((await self.http.delete(path)).status_code, 401)
        self.assertEqual((await self.http.get(JOB_PATH+'/invalid', headers=AUTH)).status_code, 404)
        self.assertEqual((await self.http.get(path+'?secret=1', headers=AUTH)).status_code, 404)
        self.assertEqual((await self.http.get(JOB_PATH+'/'+'a'*48, headers=AUTH)).status_code, 404)

    async def test_cancel_running_job_keeps_gate_until_backend_releases(self):
        accepted = await self.submit()
        job = accepted.json()['id']
        await asyncio.wait_for(self.entered.wait(), timeout=1)
        self.assertEqual((await self.http.delete(JOB_PATH+'/'+job, headers=AUTH)).status_code, 204)
        self.assertTrue(self.gateway.active)
        self.assertEqual((await self.http.get(JOB_PATH+'/'+job, headers=AUTH)).status_code, 404)
        self.assertEqual((await self.submit()).status_code, 429)
        self.release.set()
        await asyncio.wait_for(self.gateway.jobs[job].task, timeout=1)
        self.assertFalse(self.gateway.active)
        self.assertNotIn(job, self.gateway.jobs)
        self.assertEqual(list(Path(self.temp.name).glob('*')), [])
        self.assertEqual((await self.submit()).status_code, 202)

    async def test_bounded_waiting_queue_keeps_single_worker_and_old_status(self):
        self.gateway.max_pending=1
        first=(await self.submit()).json()['id']
        await asyncio.wait_for(self.entered.wait(),timeout=1)
        second=await self.submit()
        self.assertEqual(second.status_code,202)
        sid=second.json()['id']
        state=(await self.http.get(JOB_PATH+'/'+sid,headers=AUTH)).json()
        self.assertEqual(state['state'],'running')
        self.assertTrue(state['queued'])
        self.assertEqual(self.calls,1)
        self.assertEqual((await self.submit()).status_code,429)
        self.release.set()
        self.assertEqual((await self.finished(first)).json()['state'],'done')
        self.assertEqual((await self.finished(sid)).json()['state'],'done')
        self.assertEqual(self.calls,2)
    async def test_cancel_queued_job_drops_input_without_releasing_active(self):
        self.gateway.max_pending=1
        first=(await self.submit()).json()['id']
        await asyncio.wait_for(self.entered.wait(),timeout=1)
        sid=(await self.submit()).json()['id']
        self.assertEqual(len(self.gateway.pending),1)
        self.assertEqual((await self.http.delete(JOB_PATH+'/'+sid,headers=AUTH)).status_code,204)
        self.assertEqual(len(self.gateway.pending),0)
        self.assertTrue(self.gateway.active)
        self.release.set()
        self.assertEqual((await self.finished(first)).json()['state'],'done')
        self.assertEqual(self.calls,1)

    async def test_error_is_sanitized_and_expired(self):
        self.output_status = 502
        self.gateway.job_ttl = .05
        self.release.set()
        job = (await self.submit()).json()['id']
        status = await self.finished(job)
        self.assertEqual(status.json()['state'], 'failed')
        self.assertEqual(status.json()['http_status'], 502)
        self.assertNotIn('private-server-token', status.text)
        self.assertEqual(list(Path(self.temp.name).glob('*')), [])
        await asyncio.sleep(.1)
        self.assertEqual((await self.http.get(JOB_PATH+'/'+job, headers=AUTH)).status_code, 404)

    async def test_result_cap_and_bounded_store(self):
        self.gateway.max_result = 1
        self.release.set()
        first = (await self.submit()).json()['id']
        self.assertEqual((await self.finished(first)).json()['state'], 'failed')
        self.assertEqual(list(Path(self.temp.name).glob('*')), [])
        self.gateway.max_result = 1024
        second = (await self.submit()).json()['id']
        self.assertEqual((await self.finished(second)).json()['state'], 'done')
        third = (await self.submit()).json()['id']
        self.assertEqual((await self.finished(third)).json()['state'], 'done')
        self.assertNotIn(first, self.gateway.jobs)
        self.assertEqual(len(self.gateway.jobs), 2)
        self.assertEqual(len(list(Path(self.temp.name).glob('*'))), 2)

    async def test_real_engine_endpoint_demo_synthetic_png_not_claimed_engine(self):
        # Use actual FastAPI translate implementation with a generated fixture;
        # inactive demo mode is explicitly labelled by the existing API.
        original = io.BytesIO()
        Image.new('RGB', (21, 13), color=(40, 60, 80)).save(original, format='PNG')
        with patch.dict(os.environ, {'BT_MODE':'demo', 'BT_TOKEN':'dummy-only-for-test'}):
            gateway = PublicGateway(engine_app, temp_dir=self.temp.name)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway),
                                        base_url='https://lx.test') as client:
                response = await client.post(JOB_PATH, headers=AUTH,
                    files={'image':('page.png', original.getvalue(), 'image/png')},
                    data={'source_lang':'auto', 'provider':'index-2b'})
                self.assertEqual(response.status_code, 202)
                job = response.json()['id']
                if gateway.jobs[job].task:
                    await gateway.jobs[job].task
                result = await client.get(JOB_PATH+'/'+job+'/result', headers=AUTH)
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.headers['x-bt-mode'], 'demo')
                with Image.open(io.BytesIO(result.content)) as image:
                    self.assertEqual(image.size, (21, 13))
                    self.assertEqual(image.getpixel((1,1)), (40,60,80))
                await client.delete(JOB_PATH+'/'+job, headers=AUTH)


if __name__ == '__main__':
    unittest.main()
