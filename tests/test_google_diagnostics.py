import importlib.util
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch
import typing
try: import requests
except ImportError: requests=None

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from main import app
from fastapi.testclient import TestClient

class GoogleDiagnosticTests(unittest.TestCase):
    def test_worker_import_path_with_actual_subprocess(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            package=root/'ballontranslator/modules/translators'
            package.mkdir(parents=True)
            # Namespace package deliberately available only via trusted cwd.
            (package/'trans_google.py').write_text("""
class ProviderError(Exception):
    code='http_403'
class GoogleTranslateProviderPython:
    def __init__(self, timeout): pass
    def translate(self, texts, target, source):
        assert texts==['Hello today'] and target=='vi'
        if source=='en': return {'translations':['Xin chào hôm nay']}
        raise ProviderError('Sensitive upstream data')
""")
            payload=root/'request.json'; output=root/'reply.json'
            for source, expected in [('en',{'text':'Xin chào hôm nay'}),('auto',{'error':'http_403'})]:
                payload.write_text(json.dumps({'text':'Hello today','source':source}))
                env=dict(os.environ);env.pop('PYTHONPATH',None)
                subprocess.run([sys.executable,str(ROOT/'backend/editor_worker.py'),'google-text',str(payload),str(output)],cwd=root,env=env,check=True)
                self.assertEqual(json.loads(output.read_text()),expected)
    def test_api_maps_sanitized_provider_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/'ballontranslator').mkdir()
            with patch.dict(os.environ,{'BT_TOKEN':'test','BT_MODE':'engine','BT_ROOT':tmp}):
                for code,status in [('engine_import',503),('http_403',503),('http_429',429),('timeout',504),('network',502),('invalid_response',502),('sensitive arbitrary detail',502)]:
                    def worker(args,**kwargs):
                        Path(args[4]).write_text(json.dumps({'error':code}))
                    with patch('main.subprocess.run',side_effect=worker):
                        r=TestClient(app).post('/edit/translate',headers={'Authorization':'Bearer test'},data={'model':'google','text':'Hello today'})
                    self.assertEqual(r.status_code,status)
                    self.assertNotIn('sensitive arbitrary detail',r.text)

if __name__=='__main__': unittest.main()
