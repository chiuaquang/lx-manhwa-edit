import base64,io,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image,ImageDraw,ImageChops
from fastapi.testclient import TestClient
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from main import app

def png(im):
    b=io.BytesIO();im.save(b,'PNG');return b.getvalue()

class OcrOnly(unittest.TestCase):
    def test_ocr_only_never_translates_and_returns_source_and_safe_clean(self):
        source=Image.new('RGB',(160,120),'white')
        draw=ImageDraw.Draw(source);draw.rectangle((45,45,55,55),fill='black');draw.point((4,4),fill='black')
        mask=Image.new('L',source.size);ImageDraw.Draw(mask).rectangle((45,45,55,55),fill=255)
        clean=Image.new('RGB',source.size,'white')
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);(root/'ballontranslator').mkdir();cfg=root/'config.json';cfg.write_text('{"module":{"enable_translate":true}}')
            def engine(args,**kwargs):
                folder=Path(args[args.index('--exec_dirs')+1]);(folder/'inpainted').mkdir();(folder/'mask').mkdir()
                settings=json.loads(Path(args[args.index('--config')+1]).read_text())
                self.assertFalse(settings['module']['enable_translate'])
                self.assertTrue(settings['module']['enable_detect'])
                self.assertTrue(settings['module']['enable_inpaint'])
                self.assertTrue(settings['module']['enable_ocr'])
                clean.save(folder/'inpainted/page.png');mask.save(folder/'mask/page.png')
                (folder/'imgtrans_pages.json').write_text(json.dumps({'pages':{'page.png':[{'xyxy':[25,25,110,90],'text':['Hello today'],'translation':'','_lx_source_cap_height':12,'fontformat':{'font_size':20}}]}}))
            with patch.dict(os.environ,{'BT_MODE':'engine','BT_TOKEN':'secret','BT_ROOT':t,'BT_CONFIG':str(cfg)}),patch('main.subprocess.run',side_effect=engine):
                c=TestClient(app);headers={'Authorization':'Bearer secret'};files={'image':('page.png',png(source),'image/png')}
                self.assertEqual(c.post('/translate',headers=headers,files=files,data={'provider':'ocr-only'}).status_code,400)
                r=c.post('/translate',headers=headers,files=files,data={'provider':'ocr-only','editable':'true'})
            self.assertEqual(r.status_code,200,r.text[:200])
            self.assertEqual(r.headers['x-bt-provider'],'ocr-only')
            j=r.json();self.assertNotIn('preview',j)
            self.assertEqual(j['blocks'][0]['source'],'Hello today')
            self.assertEqual(j['blocks'][0]['text'],'Hello today')
            image=Image.open(io.BytesIO(base64.b64decode(j['clean']))).convert('RGB')
            self.assertEqual(image.size,source.size)
            self.assertEqual(image.getpixel((4,4)),(0,0,0))
            self.assertEqual(image.getpixel((50,50)),(255,255,255))

if __name__=='__main__': unittest.main()
