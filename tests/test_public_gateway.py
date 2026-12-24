import sys
import os
import tempfile
from unittest.mock import patch
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from public_gateway import PublicGateway, PUBLIC_CODE


class GatewayTests(unittest.TestCase):
    def setUp(self):
        backend = FastAPI()
        @backend.get('/health')
        async def health():
            return {'status': 'ok'}
        @backend.post('/translate')
        @backend.post('/edit/inpaint')
        async def translate(request: Request):
            async with request.form() as form:
                self.assertEqual(request.headers.get('authorization'), 'Bearer private-server-token')
                return {'received': list(form.keys())}
        self.gateway = PublicGateway(backend, lambda: 'private-server-token', per_minute=3)
        self.client = TestClient(self.gateway)
        self.auth = {'Authorization': f'Bearer {PUBLIC_CODE}'}

    def send(self, path='/translate', data=None, headers=None):
        return self.client.post(path, data=data or {'provider':'google'},
                                files={'image': ('test.png', b'test', 'image/png')},
                                headers=self.auth if headers is None else headers)

    def test_routes_and_token(self):
        self.assertEqual(self.client.get('/health').status_code, 200)
        self.assertEqual(self.client.get('/docs').status_code, 404)
        self.assertEqual(self.send(headers={}).status_code, 401)
        self.assertEqual(self.send(headers={'Authorization':'Bearer private-server-token'}).status_code, 401)
        self.assertEqual(self.send().status_code, 200)
        self.assertEqual(self.send(data={'provider':'index-2b'}).status_code, 200)

    def test_reject_configured_ai_and_heavy_inpaint(self):
        self.assertEqual(self.send(data={'provider':'configured'}).status_code, 400)
        self.assertEqual(self.send('/edit/inpaint', {'method':'lama_large_512px'}).status_code, 400)
        self.assertEqual(self.send('/edit/inpaint', {'method':'opencv-tela'}).status_code, 200)

    def test_public_neural_choices_require_operator_opt_in_and_weights(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{'LX_PUBLIC_NEURAL_INPAINT':'1','BT_ROOT':d}):
            model=Path(d)/'data/models';model.mkdir(parents=True)
            (model/'aot_inpainter.ckpt').touch()
            self.assertEqual(self.send('/edit/inpaint',{'method':'aot'}).status_code,200)
            self.assertEqual(self.send('/edit/inpaint',{'method':'lama_large_512px'}).status_code,400)
            self.assertEqual(self.send('/edit/inpaint',{'method':'../aot'}).status_code,400)

    def test_public_web_static_allowlist(self):
        self.gateway.web_root = Path(__file__).resolve().parents[1] / 'web' / 'static'
        for path in ('/', '/static/app.js', '/static/editor.js', '/static/series.js',
                     '/static/translate.js', '/static/mascot.svg', '/static/fonts/PatrickHand-Regular.ttf'):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertEqual(r.headers['cache-control'], 'no-cache')
            self.assertIn("default-src 'self'", r.headers['content-security-policy'])
        self.assertEqual(self.client.head('/').status_code, 200)
        self.assertEqual(self.client.get('/static/series.test.mjs').status_code, 404)
        self.assertEqual(self.client.get('/backend/public_gateway.py').status_code, 404)
        self.assertEqual(self.send(headers={}).status_code, 401)

    def test_global_limits(self):
        self.gateway.max_body = 1
        self.assertEqual(self.send().status_code, 413)
        self.gateway.max_body = 10000
        for _ in range(3):
            self.assertEqual(self.send().status_code, 200)
        self.assertEqual(self.send().status_code, 429)


if __name__ == '__main__':
    unittest.main()
