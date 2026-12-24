import io, os, sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from main import app, apply_font_preset, prepare_engine_settings, native_page_spans
from fastapi.testclient import TestClient
from PIL import Image
class API(unittest.TestCase):
    def setUp(self):
        self.client=TestClient(app)
        b=io.BytesIO(); Image.new('RGB',(10,10),'white').save(b,'PNG'); self.raw=b.getvalue()
    def send(self,token='secret',raw=None):
        return self.client.post('/translate',headers={'Authorization':'Bearer '+token},files={'image':('page.png',self.raw if raw is None else raw,'image/png')})
    @patch.dict(os.environ,{'BT_MODE':'demo','BT_TOKEN':'secret'})
    def test_demo(self):
        r=self.send(); self.assertEqual(r.status_code,200); self.assertEqual(r.headers['x-bt-mode'],'demo')
    @patch.dict(os.environ,{'BT_TOKEN':'secret'})
    def test_auth(self): self.assertEqual(self.send('wrong').status_code,401)
    @patch.dict(os.environ,{'BT_TOKEN':'secret'})
    def test_invalid(self): self.assertEqual(self.send(raw=b'bad').status_code,400)
    @patch.dict(os.environ,{'BT_TOKEN':'secret','BT_MODE':'engine','BT_ROOT':'/missing','BT_CONFIG':'/missing'})
    def test_unconfigured(self): self.assertEqual(self.send().status_code,503)
    def test_health(self): self.assertFalse(self.client.get('/health').json()['engine_verified'])

    def test_font_presets(self):
        cfg = {}
        apply_font_preset(cfg, 'manhwa')
        self.assertEqual(cfg['global_fontformat']['font_family'], 'Patrick Hand')
        self.assertEqual(cfg['global_fontformat']['letter_spacing'], 1.0)
        self.assertEqual(cfg['let_family_flag'], 1)
        cfg = {}
        apply_font_preset(cfg, 'manga')
        self.assertEqual(cfg['global_fontformat']['font_family'], 'Bangers')
        self.assertEqual(cfg['let_letter_case'], 'uppercase')
        cfg = {}
        apply_font_preset(cfg, 'original')
        self.assertEqual(cfg, {})
    @patch.dict(os.environ,{'BT_MODE':'demo','BT_TOKEN':'secret'})
    def test_invalid_font(self):
        r=self.client.post('/translate', headers={'Authorization':'Bearer secret'}, data={'font_style':'../bad'}, files={'image':('page.png',self.raw,'image/png')})
        self.assertEqual(r.status_code,400)
    def test_preserve_unrecognized_ocr(self):
        cfg = prepare_engine_settings({'restore_ocr_empty': False}, 'google', 'manhwa')
        self.assertTrue(cfg['restore_ocr_empty'])
        self.assertEqual(cfg['module']['translate_target'], 'Tiếng Việt')
        self.assertEqual(cfg['global_fontformat']['font_family'], 'Patrick Hand')

    def test_index_whole_page_profile(self):
        for provider in ('index-2b','index-9b','index-35b'):
            cfg=prepare_engine_settings({},provider,'manhwa','en',1080)
            self.assertEqual(cfg['module']['translator'],'lx_'+provider.replace('-','_'))
            self.assertEqual(cfg['module']['translate_source'],'English')
            self.assertEqual(cfg['module']['translate_target'],'Tiếng Việt')
    
    def test_english_manhwa_profile(self):
        cfg=prepare_engine_settings({},'google','manhwa','en',1440)
        self.assertEqual(cfg['module']['ocr'],'lx_tesseract_en')
        self.assertEqual(cfg['module']['translate_source'],'English')
        self.assertEqual(cfg['global_fontformat']['font_size'],48)
        self.assertEqual(cfg['let_fntsize_flag'],1)
        cfg=prepare_engine_settings({'module':{'ocr':'mit48px'}},'google','manga','auto',1440)
        self.assertEqual(cfg['module']['ocr'],'mit48px')
        self.assertNotIn('let_fntsize_flag',cfg)
    def test_native_split(self):
        im=Image.new('RGB',(100,700),'black')
        spans=native_page_spans(im)
        self.assertGreater(len(spans),1)
        self.assertEqual(spans[0][0],0); self.assertEqual(spans[-1][1],700)
        self.assertTrue(all(a[1]==b[0] for a,b in zip(spans,spans[1:])))
        im=Image.new('RGB',(100,200),'black')
        self.assertEqual(native_page_spans(im),[(0,200)])
    def test_fonts_endpoint(self):
        self.assertEqual([p['id'] for p in self.client.get('/fonts').json()['presets']], ['manhwa','manga','original'])
