import importlib.util, os, sys, types, typing, unittest, threading, time
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
class GoogleSpeedTest(unittest.TestCase):
    def test_parallel_blocks_are_ordered_deduplicated_and_errors_isolated(self):
        base=types.ModuleType('fake.base')
        base.Dict,base.List=typing.Dict,typing.List
        base.BaseTranslator=type('BaseTranslator',(),{})
        base.register_translator=lambda name:lambda cls:cls
        requests=types.ModuleType('requests')
        class Session:
            def __init__(self):self.headers={}
            def close(self):pass
        requests.Session=Session
        name='fake.trans_google'
        with patch.dict(sys.modules,{'fake':types.ModuleType('fake'),'fake.base':base,'requests':requests}),patch.dict(os.environ,{'BT_LX_MOBILE_QUALITY':'1','LX_GOOGLE_TRANSLATE_KEY':''}):
            spec=importlib.util.spec_from_file_location(name,ROOT/'engine/source/ballontranslator/modules/translators/trans_google.py')
            mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
            entered=threading.Barrier(2);seen=[];lock=threading.Lock()
            def fake(self,text,source,target):
                with lock:
                    seen.append(text)
                    if len(seen)<=2:sync=True
                    else:sync=False
                if sync:entered.wait(timeout=3)
                if text=='ERROR':raise mod.ProviderError('failure')
                return 'dịch '+text
            with patch.object(mod.GoogleTranslateProviderPython,'_translate_keyless',fake):
                p=mod.GoogleTranslateProviderPython()
                r=p.translate(['A','B','A','ERROR',''], 'vi','en')
            self.assertEqual(r['translations'],['dịch A','dịch B','dịch A','',''])
            self.assertCountEqual(seen,['A','B','ERROR'])
