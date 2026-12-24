import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from warm_engine import WarmEngine

# Fake headless process follows the exact stdin / completion-file protocol.
SCRIPT = """
import json,os,sys
from pathlib import Path
folder=Path(sys.argv[sys.argv.index('--exec_dirs')+1])
while True:
    (folder/'worker-id').write_text(str(os.getpid()))
    (folder/'progress-path').write_text(os.environ.get('BT_LX_JOB_PROGRESS',''))
    (folder/'.lx-warm-complete').touch()
    line=sys.stdin.readline()
    if not line:break
    job=json.loads(line)
    folder=Path(job['folder'])
    os.environ['BT_LX_JOB_PROGRESS']=job['progress']
"""

class WarmTests(unittest.TestCase):
    def test_reuse_and_isolation(self):
        w=WarmEngine()
        try:
            with tempfile.TemporaryDirectory() as t:
                root=Path(t);pkg=root/'ballontranslator';pkg.mkdir()
                (pkg/'__main__.py').write_text(SCRIPT)
                config=root/'config.json';config.write_text('{}')
                env={**os.environ,'BT_LX_JOB_PROGRESS':'one'}
                with patch.dict(os.environ,{'BT_PYTHON':sys.executable}):
                    def run(session, num, expected_reuse, dictionary=None):
                        p=root/str(num);p.mkdir()
                        env['BT_LX_JOB_PROGRESS']=str(num)
                        self.assertEqual(w.run(session,p,config,root,env,dictionary),expected_reuse)
                        self.assertEqual((p/'progress-path').read_text(),str(num))
                        self.assertFalse((p/'.lx-warm-complete').exists())
                        return (p/'worker-id').read_text()
                    a=run('a'*32,1,False)
                    self.assertEqual(a,run('a'*32,2,True))
                    b=run('b'*32,3,False)
                    self.assertNotEqual(a,b)
                    self.assertNotEqual(b,run('b'*32,4,False,{'terms':[]}))
        finally:w.stop()
    def test_opt_in_and_input_validation(self):
        with patch.dict(os.environ,{'LX_WARM_ENGINE':'1'}):
            self.assertTrue(WarmEngine.eligible('f'*32,'google'))
            self.assertFalse(WarmEngine.eligible('../bad','google'))
            self.assertFalse(WarmEngine.eligible('f'*32,'configured'))
        with patch.dict(os.environ,{'LX_WARM_ENGINE':'0'}):
            self.assertFalse(WarmEngine.eligible('f'*32,'google'))
