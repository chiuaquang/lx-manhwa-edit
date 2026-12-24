import base64,io,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image,ImageDraw,ImageFont,ImageChops
from fastapi.testclient import TestClient
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from main import app,editor_block,parse_selected_tsv

def png(im):
    b=io.BytesIO();im.save(b,'PNG');return b.getvalue()

class EditorAPI(unittest.TestCase):
    def setUp(self):
        self.client=TestClient(app)
        self.auth={'Authorization':'Bearer secret'}
        self.img=Image.new('RGB',(60,100),'white');ImageDraw.Draw(self.img).rectangle((20,20,29,29),fill='black')
        self.mask=Image.new('L',self.img.size);ImageDraw.Draw(self.mask).rectangle((16,16,34,34),fill=255)
    def files(self,mask=None):
        return {'image':('page.png',png(self.img),'image/png'),'mask':('mask.png',png(self.mask if mask is None else mask),'image/png')}
    @patch.dict(os.environ,{'BT_MODE':'demo','BT_TOKEN':'secret'})
    def test_auth_invalid_and_demo(self):
        self.assertEqual(self.client.post('/edit/inpaint',files=self.files()).status_code,401)
        self.assertEqual(self.client.post('/edit/inpaint',headers=self.auth,files=self.files(Image.new('L',(9,9),255))).status_code,400)
        self.assertEqual(self.client.post('/edit/inpaint',headers=self.auth,files=self.files(Image.new('L',self.img.size))).status_code,400)
        self.assertEqual(self.client.post('/edit/inpaint',headers=self.auth,files=self.files()).status_code,503)
        self.assertEqual(self.client.post('/translate',headers=self.auth,files={'image':('page.png',png(self.img))},data={'editable':'true'}).status_code,503)
    def test_block_geometry_and_font(self):
        b=editor_block({'xyxy':[-3,7,80,90],'text':['hello'],'translation':'Xin chào','fontformat':{'font_size':18,'frgb':[12,34,56]}},60,100,80,0)
        self.assertEqual((b['x'],b['y'],b['w'],b['h']),(0,87,60,83))
        self.assertEqual(b['size'],18);self.assertEqual(b['color'],[12,34,56])
        self.assertIsNone(editor_block({'xyxy':[4,4,1,1],'translation':'x'},60,100,0,0))
    def test_inpaint_exact_outside_mask(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);(root/'ballontranslator').mkdir();cfg=root/'config.json';cfg.write_text('{}')
            def worker(args,**kwargs):
                Image.new('RGB',self.img.size,'red').save(args[4])
            with patch.dict(os.environ,{'BT_MODE':'engine','BT_TOKEN':'secret','BT_ROOT':t,'BT_CONFIG':str(cfg)}),patch('main.subprocess.run',side_effect=worker):
                r=self.client.post('/edit/inpaint',headers=self.auth,files=self.files())
            self.assertEqual(r.status_code,200,r.text[:200] if r.status_code!=200 else '')
            im=Image.open(io.BytesIO(r.content));self.assertEqual(im.size,self.img.size)
            self.assertEqual(im.getpixel((0,0)),(255,255,255));self.assertEqual(im.getpixel((24,24)),(255,0,0))
    def test_editable_layers(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);(root/'ballontranslator').mkdir();cfg=root/'config.json';cfg.write_text('{}')
            def engine(args,**kwargs):
                folder=Path(args[args.index('--exec_dirs')+1]);(folder/'result').mkdir();(folder/'inpainted').mkdir();(folder/'mask').mkdir()
                self.img.save(folder/'result/page.png')
                Image.new('RGB',self.img.size,'white').save(folder/'inpainted/page.png')
                self.mask.save(folder/'mask/page.png')
                (folder/'imgtrans_pages.json').write_text(json.dumps({'pages':{'page.png':[{'xyxy':[5,5,55,90],'translation':'Xin chào','text':['Hello'],'_lx_source_cap_height':12,'fontformat':{'font_size':20}}]}}))
            with patch.dict(os.environ,{'BT_MODE':'engine','BT_TOKEN':'secret','BT_ROOT':t,'BT_CONFIG':str(cfg)}),patch('main.subprocess.run',side_effect=engine):
                r=self.client.post('/translate',headers=self.auth,files={'image':('page.png',png(self.img))},data={'editable':'true'})
            self.assertEqual(r.status_code,200,r.text[:200]);j=r.json();self.assertEqual(j['blocks'][0]['text'].replace('\n',' '),'Xin chào')
            self.assertEqual(Image.open(io.BytesIO(base64.b64decode(j['clean']))).size,self.img.size)
    @patch.dict(os.environ,{'BT_TOKEN':'secret'})
    def test_selected_translate_validation(self):
        self.assertEqual(self.client.post('/edit/translate',headers=self.auth,data={'text':'hello','model':'bad'}).status_code,400)
        self.assertEqual(self.client.post('/edit/translate',headers=self.auth,data={'text':'   '}).status_code,400)
        self.assertEqual(self.client.post('/edit/ocr',headers=self.auth,data={'language':'../bad'},files={'image':('page.png',png(self.img))}).status_code,400)

class MaskOptionsAPI(unittest.TestCase):
    def setUp(self):
        self.client=TestClient(app);self.auth={'Authorization':'Bearer secret'}
        self.img=Image.new('RGB',(20,20),'black')
        d=ImageDraw.Draw(self.img);d.rectangle((4,4,6,6),fill='white');d.rectangle((13,13,15,15),fill='white')
        self.selection=Image.new('L',(20,20));ImageDraw.Draw(self.selection).rectangle((2,2,10,10),fill=255)
        self.files={'image':('page.png',png(self.img),'image/png'),'mask':('mask.png',png(self.selection),'image/png')}
    @patch.dict(os.environ,{'BT_TOKEN':'secret'})
    def test_preview_light_text_and_clipped_expansion(self):
        r=self.client.post('/edit/mask',headers=self.auth,files=self.files,data={'mask_mode':'light_text','threshold':180,'expand':2})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.headers['x-bt-mode'],'mask')
        self.assertEqual(int(r.headers['x-bt-selected-pixels']),81)
        self.assertLessEqual(int(r.headers['x-bt-mask-pixels']),81)
        im=Image.open(io.BytesIO(r.content))
        self.assertEqual(im.getpixel((5,5)),255);self.assertEqual(im.getpixel((3,3)),255)
        self.assertEqual(im.getpixel((10,10)),0);self.assertEqual(im.getpixel((14,14)),0)
        self.assertTrue(all(not im.getpixel((x,y)) or self.selection.getpixel((x,y)) for x in range(20) for y in range(20)))
    @patch.dict(os.environ,{'BT_TOKEN':'secret'})
    def test_preview_dark_text_and_errors(self):
        r=self.client.post('/edit/mask',headers=self.auth,files=self.files,data={'mask_mode':'dark_text','threshold':100,'expand':0})
        self.assertEqual(r.status_code,200);im=Image.open(io.BytesIO(r.content))
        self.assertEqual(im.getpixel((2,2)),255);self.assertEqual(im.getpixel((5,5)),0)
        self.assertEqual(self.client.post('/edit/mask',files=self.files).status_code,401)
        for fields in ({'mask_mode':'bad'},{'threshold':0},{'expand':9}):
            self.assertEqual(self.client.post('/edit/mask',headers=self.auth,files=self.files,data=fields).status_code,400)
        self.assertEqual(self.client.post('/edit/inpaint',headers=self.auth,files=self.files,data={'method':'../bad'}).status_code,400)
    def test_selected_model_and_precise_composition(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);(root/'ballontranslator').mkdir();cfg=root/'config.json';original='{"module":{"inpainter":"opencv-tela"}}';cfg.write_text(original)
            def worker(args,**kwargs):
                settings=json.loads(Path(args[5]).read_text())
                self.assertEqual(settings['module']['inpainter'],'aot')
                self.assertEqual(settings['module']['inpainter_params']['aot']['device'],'cpu')
                self.assertNotEqual(Path(args[5]),cfg)
                Image.new('RGB',self.img.size,'red').save(args[4])
            with patch.dict(os.environ,{'BT_MODE':'engine','BT_TOKEN':'secret','BT_ROOT':t,'BT_CONFIG':str(cfg)}),patch('main.subprocess.run',side_effect=worker):
                r=self.client.post('/edit/inpaint',headers=self.auth,files=self.files,data={'method':'aot','mask_mode':'light_text','threshold':180,'expand':0})
            self.assertEqual(r.status_code,200);self.assertEqual(r.headers['x-bt-inpainter'],'aot')
            self.assertEqual(int(r.headers['x-bt-mask-pixels']),9)
            self.assertEqual(int(r.headers['x-bt-preserved-pixels']),391)
            self.assertEqual(cfg.read_text(),original)
            im=Image.open(io.BytesIO(r.content))
            self.assertEqual(im.getpixel((5,5)),(255,0,0));self.assertEqual(im.getpixel((10,10)),(0,0,0));self.assertEqual(im.getpixel((14,14)),(255,255,255))

class GoogleSelectedAPI(unittest.TestCase):
    def test_google_selected_worker_and_explicit_failure(self):
        c=TestClient(app);auth={'Authorization':'Bearer secret'}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'ballontranslator').mkdir()
            def worker(args,**kwargs):
                self.assertEqual(args[2],'google-text')
                payload=json.loads(Path(args[3]).read_text())
                self.assertEqual(payload,{'text':'Olá','source':'pt'})
                Path(args[4]).write_text(json.dumps({'text':'Xin chào'}))
            with patch.dict(os.environ,{'BT_TOKEN':'secret','BT_MODE':'engine','BT_ROOT':d}),patch('main.subprocess.run',side_effect=worker):
                r=c.post('/edit/translate',headers=auth,data={'model':'google','source_lang':'pt','text':'Olá'})
                self.assertEqual(r.status_code,200);self.assertEqual(r.json(),{'text':'Xin chào','model':'google'})
                self.assertEqual(c.post('/edit/translate',headers=auth,data={'model':'google','text':'Olá','glossary':'x'}).status_code,400)

class OutlineMaskAPI(unittest.TestCase):
    @patch.dict(os.environ,{'BT_TOKEN':'secret'})
    def test_outline_includes_dark_hole_and_preserves_other_regions(self):
        img=Image.new('RGB',(24,24),'black');d=ImageDraw.Draw(img)
        d.rectangle((6,6,14,14),outline='white',width=2);d.point((20,20),fill='white')
        sel=Image.new('L',img.size);ImageDraw.Draw(sel).rectangle((3,3,18,18),fill=255)
        files={'image':('page.png',png(img)),'mask':('mask.png',png(sel))}
        r=TestClient(app).post('/edit/mask',headers={'Authorization':'Bearer secret'},files=files,data={'mask_mode':'outlined_text','threshold':200,'expand':0})
        self.assertEqual(r.status_code,200);mask=Image.open(io.BytesIO(r.content))
        self.assertEqual(mask.getpixel((10,10)),255);self.assertEqual(mask.getpixel((4,4)),0);self.assertEqual(mask.getpixel((20,20)),0)


class TypesettingMetricsAPI(unittest.TestCase):
    @patch.dict(os.environ,{'BT_TOKEN':'secret'})
    def test_selected_ocr_reports_native_cap_height(self):
        tsv = ('level\tpage_num\tblock_num\tpar_num\tline_num\theight\tconf\ttext\n'
               '5\t1\t1\t1\t1\t31\t95\tESQUERDA!\n')
        with patch('main.shutil.which',return_value='tesseract'),patch('main.subprocess.run') as run:
            run.return_value.stdout=tsv.encode()
            im=Image.new('RGB',(100,80),'white')
            r=TestClient(app).post('/edit/ocr',headers={'Authorization':'Bearer secret'},files={'image':('page.png',png(im),'image/png')},data={'language':'por'})
            self.assertEqual(run.call_args.args[0][-1],'tsv')
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json(),{'text':'ESQUERDA!','sourceCapHeight':31.0})

    def test_word_body_height_excludes_tail_and_punctuation(self):
        im=Image.new('RGB',(120,70),'white')
        d=ImageDraw.Draw(im)
        for left in (5,30,55):
            d.rectangle((left,12,left+12,42),fill='black')
        d.rectangle((80,12,91,49),fill='black')
        d.rectangle((98,36,102,42),fill='black')
        tsv=('level\tpage_num\tblock_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n'
             '5\t1\t1\t1\t1\t5\t12\t98\t38\t95\tABCD!\n')
        self.assertEqual(parse_selected_tsv(tsv,im),('ABCD!',31.0))

    def test_accented_source_not_measured_as_cap(self):
        tsv=('level\tpage_num\tblock_num\tpar_num\tline_num\theight\tconf\ttext\n'
             '5\t1\t1\t1\t1\t60\t95\tTÔI\n'
             '5\t1\t1\t1\t2\t54\t95\tRỒI.\n')
        self.assertEqual(parse_selected_tsv(tsv),('TÔI\nRỒI.',0.0))

    def test_editor_block_passes_valid_cap_metadata(self):
        src={'xyxy':[5,5,80,55],'text':['DIREITA!'],'translation':'PHẢI!','_lx_source_cap_height':31}
        self.assertEqual(editor_block(src,100,100,0,0)['sourceCapHeight'],31)
        for invalid in (-5,float('nan'),'bad',301):
            self.assertEqual(editor_block({**src,'_lx_source_cap_height':invalid},100,100,0,0)['sourceCapHeight'],0)

    @patch.dict(os.environ,{'BT_TOKEN':'secret'})
    def test_tight_dark_text_mask_excludes_white_pixels(self):
        im=Image.new('RGB',(30,30),'white')
        d=ImageDraw.Draw(im);d.rectangle((8,8,15,15),fill='black')
        d.line((7,9,7,14),fill=(180,180,180),width=1)
        sel=Image.new('L',im.size);ImageDraw.Draw(sel).rectangle((4,4,19,19),fill=255)
        files={'image':('page.png',png(im),'image/png'),'mask':('mask.png',png(sel),'image/png')}
        r=TestClient(app).post('/edit/mask',headers={'Authorization':'Bearer secret'},files=files,data={'mask_mode':'dark_text_tight','threshold':128,'expand':2})
        self.assertEqual(r.status_code,200)
        mask=Image.open(io.BytesIO(r.content))
        self.assertEqual(mask.getpixel((7,10)),255)
        self.assertEqual(mask.getpixel((6,10)),0)
        self.assertEqual(mask.getpixel((16,10)),0)
        self.assertEqual(int(r.headers['x-bt-mask-pixels']),70)


class TightWhiteOutlineAPI(unittest.TestCase):
    """Synthetic artwork with a closed halo, competing lines and screentone."""
    def setUp(self):
        self.client=TestClient(app)
        self.auth={'Authorization':'Bearer secret'}

    def fixture(self, textured):
        img=Image.new('RGB',(110,72),(70,70,70) if not textured else (145,145,145))
        d=ImageDraw.Draw(img)
        if textured:
            for y in range(1,72,4):
                for x in range(1,110,4):
                    d.point((x,y),fill=(248,248,248))
                    d.point((x+1,y+1),fill=(30,30,30))
        # Dark O with a closed white stroke and a large interior counter.
        d.rounded_rectangle((14,13,47,50),radius=6,fill='white')
        d.rounded_rectangle((18,17,43,46),radius=4,fill='black')
        d.rounded_rectangle((25,24,36,39),radius=3,fill='white')
        # White branch connected to the halo, but far from dark glyph body.
        d.rectangle((47,27,65,29),fill='white')
        # Isolated bright line art in the same selected rectangle.
        d.line((72,10,72,60),fill='white',width=2)
        # A tiny dark screentone dot within a second white patch should not
        # be mistaken for a complete black character body.
        d.rectangle((79,18,88,27),fill='white')
        d.point((84,23),fill='black')
        # Near-gray anti-alias pixel and adjacent dark ink.
        d.point((13,29),fill=(210,210,210))
        d.point((12,29),fill=(20,20,20))
        sel=Image.new('L',img.size)
        ImageDraw.Draw(sel).rectangle((6,5,97,64),fill=255)
        return img,sel

    def files(self,img,sel):
        return {'image':('page.png',png(img),'image/png'),
                'mask':('mask.png',png(sel),'image/png')}

    def fields(self,**kwargs):
        return {'mask_mode':'outlined_text_tight','threshold':230,
                'halo_width':5,'expand':1,**kwargs}

    @patch.dict(os.environ,{'BT_TOKEN':'secret'})
    def test_tight_halo_preserves_neighboring_art_for_flat_and_screentone(self):
        for textured in (False,True):
            img,sel=self.fixture(textured)
            r=self.client.post('/edit/mask',headers=self.auth,files=self.files(img,sel),data=self.fields())
            self.assertEqual(r.status_code,200,r.text if r.status_code!=200 else '')
            mask=Image.open(io.BytesIO(r.content))
            # Body, enclosed counter, halo, and a plausible anti-aliased gray pixel.
            for point in ((20,24),(31,30),(15,28),(13,29)):
                self.assertEqual(mask.getpixel(point),255,point)
            # Distant branch and standalone white art, tiny noise, nearby black ink,
            # and untouched screentone dots are not in the mask.
            for point in ((59,28),(72,20),(84,23),(85,22),(12,29),(53,17),(1,1)):
                self.assertEqual(mask.getpixel(point),0,(textured,point))
            # Every output mask pixel lies inside explicit user selection.
            self.assertTrue(all(not p or q for p,q in zip(mask.tobytes(),sel.tobytes())))
            broad=self.client.post('/edit/mask',headers=self.auth,files=self.files(img,sel),
                                   data={'mask_mode':'outlined_text','threshold':230,'expand':1})
            self.assertEqual(broad.status_code,200)
            self.assertLess(int(r.headers['x-bt-mask-pixels']),int(broad.headers['x-bt-mask-pixels']))

    @patch.dict(os.environ,{'BT_TOKEN':'secret'})
    def test_actual_bangers_outline_over_crossing_art_and_screentone(self):
        w,h,scale=340,125,4
        bg=Image.new('RGB',(w,h),(125,125,125));d=ImageDraw.Draw(bg)
        for y in range(1,h,4):
            for x in range(1,w,4):
                d.point((x,y),fill=(245,245,245));d.point((x+1,y+1),fill=(25,25,25))
        d.line((8,20,320,130),fill='black',width=1)
        d.line((10,115,300,5),fill='white',width=2)
        overlay=Image.new('RGBA',(w*scale,h*scale),(0,0,0,0))
        font=ImageFont.truetype(str(Path(__file__).resolve().parents[1] /
                                    'backend/fonts/bangers/Bangers-Regular.ttf'),48*scale)
        ImageDraw.Draw(overlay).text((50*scale,22*scale),'OUTLINE!',font=font,fill='black',
                                     stroke_width=4*scale,stroke_fill='white')
        overlay=overlay.resize((w,h),Image.Resampling.LANCZOS)
        known=overlay.getchannel('A').point(lambda x:255 if x>=128 else 0)
        img=Image.alpha_composite(bg.convert('RGBA'),overlay).convert('RGB')
        sel=Image.new('L',(w,h));ImageDraw.Draw(sel).rectangle((30,10,306,105),fill=255)
        r=self.client.post('/edit/mask',headers=self.auth,files=self.files(img,sel),
                           data=self.fields(halo_width=6))
        self.assertEqual(r.status_code,200,r.text if r.status_code!=200 else '')
        mask=Image.open(io.BytesIO(r.content));overlap=ImageChops.multiply(mask,known).histogram()[255]
        # The exact synthetic source footprint is known; real artwork has no
        # recoverable ground truth for occluded details.
        self.assertGreater(overlap/mask.histogram()[255],.95)
        self.assertGreater(overlap/known.histogram()[255],.95)
        # White crossing line far from the source lettering is preserved.
        self.assertEqual(mask.getpixel((280,13)),0)
        self.assertEqual(known.getpixel((280,13)),0)

    @patch.dict(os.environ,{'BT_TOKEN':'secret'})
    def test_plain_white_background_is_not_inferred_as_outline(self):
        img=Image.new('RGB',(140,90),'white')
        d=ImageDraw.Draw(img);d.rectangle((55,35,75,55),fill='black')
        sel=Image.new('L',img.size);ImageDraw.Draw(sel).rectangle((5,5,135,85),fill=255)
        r=self.client.post('/edit/mask',headers=self.auth,files=self.files(img,sel),data=self.fields())
        self.assertEqual(r.status_code,400)

    @patch.dict(os.environ,{'BT_TOKEN':'secret'})
    def test_threshold_halo_limit_and_incomplete_ring_fail_closed(self):
        img,sel=self.fixture(False)
        for fields in (self.fields(halo_width=0),self.fields(halo_width=17),self.fields(threshold=169)):
            self.assertEqual(self.client.post('/edit/mask',headers=self.auth,files=self.files(img,sel),data=fields).status_code,400)
        default=self.client.post('/edit/mask',headers=self.auth,files=self.files(img,sel),data={'mask_mode':'outlined_text_tight'})
        self.assertEqual(default.status_code,200)
        # Bright component touches the explicit mask edge. Reject instead
        # of treating connected white background/line art as lettering.
        cut=Image.new('L',img.size)
        ImageDraw.Draw(cut).rectangle((14,10,50,56),fill=255)
        r=self.client.post('/edit/mask',headers=self.auth,files=self.files(img,cut),data=self.fields())
        self.assertEqual(r.status_code,400)
        # Irregular selection edge is also recognized.
        irregular=sel.copy()
        ImageDraw.Draw(irregular).rectangle((14,12,17,24),fill=0)
        r=self.client.post('/edit/mask',headers=self.auth,files=self.files(img,irregular),data=self.fields())
        self.assertEqual(r.status_code,400)

    @patch.dict(os.environ,{'BT_TOKEN':'secret'})
    def test_halo_width_effect_and_exact_inpaint_mask(self):
        img,sel=self.fixture(True)
        small=self.client.post('/edit/mask',headers=self.auth,files=self.files(img,sel),
                               data=self.fields(halo_width=2,expand=0))
        larger=self.client.post('/edit/mask',headers=self.auth,files=self.files(img,sel),data=self.fields())
        self.assertEqual(small.status_code,200)
        self.assertEqual(larger.status_code,200)
        self.assertLess(int(small.headers['x-bt-mask-pixels']),int(larger.headers['x-bt-mask-pixels']))
        preview=Image.open(io.BytesIO(larger.content)).copy()
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);(root/'ballontranslator').mkdir()
            cfg=root/'config.json';cfg.write_text('{}')
            def worker(args,**kwargs):
                mask=Image.open(args[3])
                self.assertEqual(mask.tobytes(),preview.tobytes())
                Image.new('RGB',img.size,'red').save(args[4])
            with patch.dict(os.environ,{'BT_MODE':'engine','BT_TOKEN':'secret','BT_ROOT':t,'BT_CONFIG':str(cfg)}),patch('main.subprocess.run',side_effect=worker):
                r=self.client.post('/edit/inpaint',headers=self.auth,files=self.files(img,sel),data=self.fields())
            self.assertEqual(r.status_code,200)
            out=Image.open(io.BytesIO(r.content))
            self.assertEqual(out.size,img.size)
            self.assertEqual(r.headers['x-bt-mask-pixels'],larger.headers['x-bt-mask-pixels'])
            for old,new,marked in zip(img.getdata(),out.getdata(),preview.getdata()):
                self.assertEqual(new,(255,0,0) if marked else old)
