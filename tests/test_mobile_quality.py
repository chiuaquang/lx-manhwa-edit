import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont
from fastapi.testclient import TestClient

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from mobile_render import compose_page, _fit
from main import app, prepare_engine_settings

# Pure OCR helper is independently runnable without loading Qt or PyTorch.
spec=importlib.util.spec_from_file_location('mobile_outline_ocr',ROOT/'engine/source/ballontranslator/utils/lx_outline_ocr.py')
outline=importlib.util.module_from_spec(spec);sys.modules[spec.name]=outline;spec.loader.exec_module(outline)


def png(im):
    b=io.BytesIO();im.save(b,format='PNG');return b.getvalue()


def block(rect,text='XONG RỒI!',src='FINISHED',cap=26,fg=(0,0,0)):
    return {'xyxy':list(rect),'text':[src],'translation':text,
            '_lx_source_cap_height':cap,'fontformat':{'frgb':list(fg),'srgb':[255,255,255]}}


def patterned_page():
    im=Image.new('RGB',(320,220),(170,170,170))
    d=ImageDraw.Draw(im)
    for x in range(0,320,7):
        d.line((x,0,x+80,219),fill=(40,40,40),width=2)
    return im


class MobileQuality(unittest.TestCase):
    def test_original_pixels_preserved_outside_mask_and_glyphs(self):
        # Use a valid candidate on the selected region. Damage outside the
        # accepted mask must still be ignored even when clean contains noise.
        source=Image.new('RGB',(320,220),'white');clean=source.copy()
        ImageDraw.Draw(source).rectangle((22,24,55,55),fill='black')
        ImageDraw.Draw(clean).rectangle((170,100,319,219),fill='black')
        mask=Image.new('L',source.size);d=ImageDraw.Draw(mask)
        d.rectangle((22,24,55,55),fill=255)
        d.rectangle((200,160,250,180),fill=255) # unrelated detector noise
        page=compose_page(source,clean,mask,[block((15,15,150,75))],'manga')
        self.assertEqual(page.rendered.size,source.size)
        self.assertEqual(len(page.blocks),1)
        self.assertEqual(page.skipped,0)
        diff=np.asarray(ImageChops.difference(source,page.background)).any(axis=2)
        self.assertFalse(np.any(diff & ~(np.asarray(page.mask)>0)))
        self.assertFalse(page.mask.crop((190,150,260,190)).getbbox())
        # New text stays wholly within candidate frame; neighboring artwork
        # is pixel-exact even if the mocked engine changed the whole page.
        source_crop=source.crop((170,100,320,220))
        self.assertIsNone(ImageChops.difference(source_crop,page.rendered.crop((170,100,320,220))).getbbox())

    def test_outlined_sfx_uses_natural_wide_italics_and_full_vietnamese(self):
        frame=(20,20,355,130)
        clean=patterned_page().resize((400,220))
        b=block(frame,text='PHẢI!',src='DIREITA!',cap=68)
        b['_lx_source_all_caps']=True
        layout=_fit(b,frame,frame,clean,'manga')
        self.assertIsNotNone(layout)
        self.assertEqual(layout.family,'Nunito Black Italic')
        self.assertEqual(layout.text,'PHẢI!')
        self.assertGreater(layout.font.getlength('PHẢI!'),170)
        self.assertLessEqual(layout.stroke,6)
        b['_lx_source_outlined']=True
        self.assertEqual(_fit(b,frame,frame,clean,'manhwa').family,'Nunito Black Italic')
    def test_no_translation_and_impossible_fit_stay_original(self):
        source=patterned_page();mask=Image.new('L',source.size,255)
        clean=Image.new('RGB',source.size,'white')
        blocks=[block((20,20,105,60),text=''),block((150,100,180,114),text='MỘT CÂU DÀI QUÁ MỨC VÀ KHÔNG VỪA'),
                block((220,20,300,70),text='FINISHED')]
        result=compose_page(source,clean,mask,blocks,'manhwa')
        self.assertEqual(result.skipped,3)
        self.assertEqual(result.blocks,[])
        self.assertIsNone(ImageChops.difference(source,result.rendered).getbbox())

    def test_large_smear_keeps_original_and_reports_unsafe(self):
        source=Image.new('RGB',(320,220),'white')
        draw=ImageDraw.Draw(source)
        for y in range(0,220,3):
            for x in range((y//3)%2*2,320,4):
                draw.point((x,y),fill=(0,0,0))
        # Non-periodic artwork boundaries cross the text. A truly uniform
        # screentone may now be reconstructed exactly rather than rejected.
        draw.rectangle((110,0,145,219),fill=(10,10,10))
        draw.rectangle((185,0,217,219),fill=(80,80,80))
        draw.line((0,0,319,219),fill=(22,22,22),width=5)
        frame=(10,20,290,150)
        mask=Image.new('L',source.size);ImageDraw.Draw(mask).rectangle((20,25,280,140),fill=255)
        clean=Image.new('RGB',source.size,(140,140,140))
        page=compose_page(source,clean,mask,[block(frame)],'manga')
        self.assertEqual(page.unsafe_skipped,1)
        self.assertEqual(page.skipped,1)
        self.assertEqual(page.blocks,[])
        self.assertIsNone(ImageChops.difference(source,page.rendered).getbbox())

    def test_original_detector_geometry_beats_shifted_qt_result(self):
        source=patterned_page();clean=source.copy()
        mask=Image.new('L',source.size);ImageDraw.Draw(mask).rectangle((20,20,44,44),fill=255)
        shifted=block((180,100,300,180));shifted['_lx_source_bbox']=[10,10,155,85]
        page=compose_page(source,clean,mask,[shifted],'manga')
        self.assertEqual(len(page.blocks),1)
        self.assertLess(page.blocks[0]['xyxy'][2],180)
        self.assertIsNone(ImageChops.difference(source.crop((180,100,320,220)),page.rendered.crop((180,100,320,220))).getbbox())

    def test_actual_ink_bounds_include_vietnamese_marks(self):
        clean=Image.new('RGB',(320,220),'white')
        frame=(25,25,235,195)
        for preset in ('manga','manhwa'):
            layout=_fit(block(frame,text='TRỜI ƠI! ĐẾN ĐÂY RỒI. CẬU ĐƯỢC CHỨ?',cap=31),frame,frame,clean,preset)
            self.assertIsNotNone(layout)
            self.assertGreaterEqual(len(layout.positions),2)
            prev=None
            for text,x,y in layout.positions:
                left,top,right,bottom=layout.font.getbbox(text,anchor='ls',stroke_width=layout.stroke)
                self.assertGreaterEqual(x+left,frame[0]+1)
                self.assertLessEqual(x+right,frame[2]-1)
                self.assertGreaterEqual(y+top,frame[1]+1)
                self.assertLessEqual(y+bottom,frame[3]-1)
                if prev is not None:self.assertGreater(y+top,prev)
                prev=y+bottom
            self.assertIn('Ờ',layout.text)
            self.assertIn('Ế',layout.text)
            self.assertIn('Ậ',layout.text)
            self.assertEqual(' '.join(layout.text.split()),'TRỜI ƠI! ĐẾN ĐÂY RỒI. CẬU ĐƯỢC CHỨ?')

    def test_bounded_outline_on_textured_background(self):
        source=patterned_page()
        frame=(20,25,260,115)
        layout=_fit(block(frame,text='PHẢI!',cap=40),frame,frame,source,'manga')
        self.assertIsNotNone(layout)
        self.assertIn(layout.stroke,range(1,5))
        self.assertEqual(layout.stroke_color,(255,255,255))
        plain=Image.new('RGB',source.size,'white')
        no_outline=_fit(block(frame,text='PHẢI!',cap=40),frame,frame,plain,'manga')
        self.assertEqual(no_outline.stroke,0)

    def test_pt_config_uses_real_portuguese_ocr(self):
        cfg=prepare_engine_settings({},'index-2b','manga','pt',1080)
        self.assertEqual(cfg['module']['ocr'],'lx_tesseract_pt')
        self.assertEqual(cfg['module']['translate_source'],'Português')
        self.assertFalse(cfg['module']['check_need_inpaint'])
        self.assertTrue(cfg['module']['filter_mask_by_bboxes'])

    @patch.dict(os.environ,{'BT_MODE':'engine','BT_TOKEN':'secret'})
    def test_whole_page_endpoint_uses_mobile_compositor_not_qt_preview(self):
        source=patterned_page()
        # A real flat text area, instead of a solid white fake inpaint over
        # artwork that the quality gate must now reject.
        draw=ImageDraw.Draw(source)
        draw.rectangle((10,10,165,95),fill='white')
        draw.rectangle((20,20,50,50),fill='black')
        mask=Image.new('L',source.size);ImageDraw.Draw(mask).rectangle((20,20,50,50),fill=255)
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);(root/'ballontranslator').mkdir();cfg=root/'config.json';cfg.write_text('{}')
            def engine(args,**kwargs):
                folder=Path(args[args.index('--exec_dirs')+1])
                for name in ('result','inpainted','mask'):(folder/name).mkdir()
                Image.new('RGB',source.size,'red').save(folder/'result/page.png')
                Image.new('RGB',source.size,'white').save(folder/'inpainted/page.png')
                mask.save(folder/'mask/page.png')
                (folder/'imgtrans_pages.json').write_text(json.dumps({'pages':{'page.png':[block((15,15,155,85))]}}))
                self.assertEqual(kwargs['env']['BT_LX_MOBILE_QUALITY'],'1')
            with patch.dict(os.environ,{'BT_ROOT':t,'BT_CONFIG':str(cfg)}),patch('main.subprocess.run',side_effect=engine):
                r=TestClient(app).post('/translate',headers={'Authorization':'Bearer secret'},data={'font_style':'manga','provider':'index-2b'},files={'image':('page.png',png(source),'image/png')})
            self.assertEqual(r.status_code,200,r.text[:200] if r.status_code!=200 else '')
            self.assertEqual(r.headers['x-bt-blocks-rendered'],'1')
            self.assertEqual(r.headers['x-bt-blocks-skipped'],'0')
            result=Image.open(io.BytesIO(r.content))
            self.assertEqual(result.getpixel((0,0)),source.getpixel((0,0)))
            self.assertNotEqual(result.getpixel((0,0)),(255,0,0))


class OutlinedOCR(unittest.TestCase):
    def setUp(self):
        self.gray=patterned_page().convert('L')
        font=ImageFont.truetype(str(ROOT/'backend/fonts/bangers/Bangers-Regular.ttf'),64)
        ImageDraw.Draw(self.gray).text((40,100),'DIREITA!',font=font,anchor='ls',fill=0,stroke_width=8,stroke_fill=255)

    def test_consensus_and_no_low_confidence(self):
        crop=self.gray.crop((24,22,300,140))
        def response(txt,conf):
            return f'level\ttext\tconf\theight\n5\t{txt}\t{conf}\t94\n'
        result=outline.read_outlined_latin(crop,runner=lambda _:response('DIREITA!',84))
        self.assertIsNotNone(result)
        self.assertEqual(result.text,'DIREITA!')
        self.assertTrue(result.all_caps)
        self.assertIsNone(outline.read_outlined_latin(crop,runner=lambda _:response('DIREITA!',22)))
        replies=iter([response('DIREITA!',84),response('DIRESTA!',84)])
        self.assertIsNone(outline.read_outlined_latin(crop,runner=lambda _:next(replies)))
        self.assertIsNone(outline.read_outlined_latin(Image.new('L',(300,90),255),runner=lambda _:response('DIREITA!',84)))
