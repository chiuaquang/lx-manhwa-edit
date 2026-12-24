import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from main import retry_native_cleanup

class NativeRetry(unittest.TestCase):
    def test_operator_aot_with_separate_config_and_exact_mask(self):
        source=Image.new('RGB',(250,180),'black')
        previous=Image.new('RGB',source.size,'red')
        mask=Image.new('L',source.size)
        ImageDraw.Draw(mask).rectangle((35,55,150,90),fill=255)
        cfg={'module':{'inpainter':'lama_large_512px'}}
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'data/models').mkdir(parents=True)
            (root/'data/models/aot_inpainter.ckpt').touch()
            def worker(args,**kw):
                retry=json.loads(Path(args[-1]).read_text())
                self.assertEqual(retry['module']['inpainter'],'aot')
                self.assertEqual(retry['module']['inpainter_params']['aot']['device'],'cpu')
                with Image.open(args[2]) as im:
                    self.assertLessEqual(max(im.size),768)
                    Image.new('RGB',im.size,'blue').save(args[-2])
            with patch.dict(os.environ,{'LX_NATIVE_INPAINT_MODEL':'aot'}),patch('main.subprocess.run',side_effect=worker) as run:
                out=retry_native_cleanup(source,previous,mask,cfg,root,root,50)
                self.assertEqual(run.call_count,1)
            self.assertEqual(out.getpixel((50,70)),(0,0,255))
            self.assertEqual(out.getpixel((10,20)),(255,0,0))
            self.assertEqual(cfg,{'module':{'inpainter':'lama_large_512px'}})
    def test_broad_inference_preserves_visible_art_outside_native_expansion(self):
        source=Image.new('RGB',(250,180),'black')
        previous=Image.new('RGB',source.size,'red')
        mask=Image.new('L',source.size)
        d=ImageDraw.Draw(mask)
        d.rectangle((35,55,65,90),fill=255)
        d.rectangle((115,55,150,90),fill=255)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'data/models').mkdir(parents=True)
            (root/'data/models/lama_large_512px.ckpt').touch()
            def worker(args,**kw):
                with Image.open(args[3]) as infer:
                    self.assertEqual(infer.histogram()[255], (150-35+9)*(90-55+9))
                with Image.open(args[2]) as crop:
                    Image.new('RGB',crop.size,'blue').save(args[-2])
            cfg={'module':{'inpainter':'lama_large_512px'}}
            with patch('main.subprocess.run',side_effect=worker):
                out,expanded=retry_native_cleanup(source,previous,mask,cfg,root,root,50,broad=True)
            self.assertEqual(out.getpixel((35,53)),(0,0,255))
            self.assertEqual(out.getpixel((90,70)),(255,0,0))
            self.assertEqual(expanded.getpixel((90,70)),0)
            self.assertEqual(out.getpixel((35,50)),(255,0,0))
    def test_automatic_retry_uses_manual_texture_restore_and_alternate_model(self):
        source=Image.new('RGB',(250,180),'black')
        previous=Image.new('RGB',source.size,'red')
        mask=Image.new('L',source.size)
        ImageDraw.Draw(mask).rectangle((35,55,150,90),fill=255)
        cfg={'module':{'inpainter':'lama_large_512px'}}
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'data/models').mkdir(parents=True)
            (root/'data/models/aot_inpainter.ckpt').touch()
            def worker(args,**kw):
                conf=json.loads(Path(args[-1]).read_text())
                self.assertEqual(conf['module']['inpainter'],'aot')
                with Image.open(args[2]) as im:Image.new('RGB',im.size,'blue').save(args[-2])
            def textured(source_crop,clean_crop,mask_crop):
                self.assertEqual(source_crop.size,mask_crop.size)
                return Image.new('RGB',clean_crop.size,'green')
            with patch.dict(os.environ,{'LX_SCREENTONE_RESTORE':'1'}),patch('main.subprocess.run',side_effect=worker),patch('main.restore_screen_tone',side_effect=textured) as restore:
                out,expanded=retry_native_cleanup(source,previous,mask,cfg,root,root,50,broad=True,alternative_model='aot')
                restore.assert_called_once()
            self.assertEqual(out.getpixel((50,70)),(0,128,0))
            self.assertEqual(out.getpixel((10,20)),(255,0,0))
            self.assertEqual(cfg,{'module':{'inpainter':'lama_large_512px'}})

    def test_missing_model_never_downloaded_and_never_runs_worker(self):
        im=Image.new('RGB',(100,100))
        mask=Image.new('L',im.size,255)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with patch.dict(os.environ,{'LX_NATIVE_INPAINT_MODEL':'aot'}),patch('main.subprocess.run') as run:
                self.assertIsNone(retry_native_cleanup(im,im,mask,{},root,root,40))
                run.assert_not_called()

if __name__=='__main__':unittest.main()
