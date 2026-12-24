"""Regression for clipped CTD glyph boxes; no private manga image fixtures."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'adaptive_outline_ocr',
    ROOT / 'engine/source/ballontranslator/utils/lx_outline_ocr.py')
outline = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = outline
spec.loader.exec_module(outline)


class AdaptiveOutline(unittest.TestCase):
    def setUp(self):
        # A generated bold Latin word on textured grayscale artwork, with an
        # enclosing white outline much larger than CTD's interior glyph box.
        self.gray = Image.new('L', (620, 300), 170)
        draw = ImageDraw.Draw(self.gray)
        for x in range(0, 620, 7):
            draw.line((x, 0, x + 130, 300), fill=40, width=2)
        font = ImageFont.truetype(
            str(ROOT / 'backend/fonts/bangers/Bangers-Regular.ttf'), 80)
        point, text = (110, 155), 'TESTANDO!'
        draw.text(point, text, font=font, anchor='ls', fill=0,
                  stroke_width=11, stroke_fill=255)
        glyph = Image.new('L', self.gray.size)
        ImageDraw.Draw(glyph).text(point, text, font=font, anchor='ls', fill=255)
        x0,y0,x1,y1 = glyph.getbbox()
        # Simulate a box trimmed by detector thresholds.
        self.rect = (x0+4,y0+4,x1-4,y1-4)
        a,b,c,d = self.rect
        self.mask = np.zeros((300,620), np.uint8)
        self.mask[b:d,a:c] = np.asarray(glyph)[b:d,a:c]
        self.image = np.repeat(np.asarray(self.gray)[:,:,None],3,axis=2)

    def block(self, rect=None, **kwargs):
        return SimpleNamespace(xyxy=list(rect or self.rect), vertical=False,
                               angle=0, language='eng', **kwargs)

    @staticmethod
    def tsv(text='TESTANDO!', confidence=92):
        return SimpleNamespace(stdout=(
            f'level\ttext\tconf\theight\n5\t{text}\t{confidence}\t114\n'
        ).encode())

    def test_adaptive_padding_recovers_complete_outline_with_two_calls(self):
        a,b,c,d = self.rect
        old = max(8,min(22,round((d-b)*.22)))
        clipped = self.gray.crop((a-old,b-old,c+old,d+old))
        self.assertIsNone(outline._outlined_variants(clipped))
        blk = self.block()
        with patch.object(outline.shutil, 'which', return_value='/usr/bin/tesseract'), \
             patch.object(outline.subprocess, 'run', return_value=self.tsv()) as ocr:
            new, refined = outline.improve_mobile_latin_blocks(
                self.image,self.mask,[blk],'por')
        self.assertTrue(refined)
        self.assertEqual(ocr.call_count,2)
        self.assertEqual(blk.text,['TESTANDO!'])
        left,top,right,bottom = blk.xyxy
        self.assertLess(left,a)
        self.assertLess(top,b)
        self.assertGreater(right,c)
        self.assertGreater(bottom,d)
        self.assertGreater(np.count_nonzero(new),np.count_nonzero(self.mask))
        # New pixels are contained in the refined native block.
        outside = new.copy(); outside[top:bottom,left:right]=0
        self.assertFalse(np.any(outside))

    def test_auto_latin_ocr_accepts_unknown_detector_script(self):
        blk = self.block(text=['TESTANDO!'])
        blk.language = 'unknown'
        with patch.object(outline.shutil,'which',return_value='/usr/bin/tesseract'), \
             patch.object(outline.subprocess,'run',return_value=self.tsv()) as ocr:
            new, refined = outline.improve_mobile_latin_blocks(self.image,self.mask,[blk],'eng',auto=True)
        self.assertTrue(refined)
        self.assertEqual(ocr.call_count,2)
        self.assertTrue(blk._lx_source_outlined)

    def test_auto_non_latin_ocr_does_not_change_mask(self):
        blk = self.block(text=['日本語'])
        blk.language = 'unknown'
        with patch.object(outline.subprocess,'run') as ocr:
            new, refined = outline.improve_mobile_latin_blocks(self.image,self.mask,[blk],'eng',auto=True)
        self.assertFalse(refined)
        self.assertTrue(np.array_equal(new,self.mask))
        ocr.assert_not_called()

    def test_tiny_separate_white_ring_is_not_text_outline(self):
        gray=Image.new('L',(500,160),125)
        d=ImageDraw.Draw(gray)
        font=ImageFont.truetype(str(ROOT/'backend/fonts/bangers/Bangers-Regular.ttf'),90)
        text='TESTANDO!'
        d.text((30,110),text,font=font,anchor='ls',fill=0,stroke_width=8,stroke_fill=255)
        right=d.textbbox((30,110),text,font=font,anchor='ls',stroke_width=8)[2]
        # Separate white ring beside the exclamation mark with a tiny dark
        # center. It is a graphical object, not a character.
        x,y=right+5,102
        d.ellipse((x-3,y-4,x+5,y+4),fill=255)
        d.ellipse((x,y-1,x+2,y+1),fill=0)
        for threshold in (214,232):
            data=outline._extract(gray,threshold)
            self.assertIsNotNone(data)
            glyph,mask,_=data
            self.assertEqual(mask.getpixel((x+1,y)),0)
            self.assertEqual(mask.getpixel((x+4,y)),0)
            self.assertGreater(mask.histogram()[255],1000)

    def test_no_overlap_or_nearby_block_does_not_trigger_ocr(self):
        a,b,c,d = self.rect
        cases = [
            (np.zeros_like(self.mask), [self.block()]),
            # Extra padding would touch this unrelated detected box; reject
            # overlapping crops, not an invitation to erase neighbor artwork.
            (self.mask, [self.block(), self.block(rect=(a-29,b-15,a-18,b+5))]),
        ]
        for mask,blocks in cases:
            with self.subTest(blocks=len(blocks)), \
                 patch.object(outline.shutil,'which',return_value='/usr/bin/tesseract'), \
                 patch.object(outline.subprocess,'run',return_value=self.tsv()) as ocr:
                new,refined = outline.improve_mobile_latin_blocks(
                    self.image,mask,blocks,'por')
                self.assertFalse(refined)
                self.assertEqual(ocr.call_count,0)
                self.assertTrue(np.array_equal(mask,new))
                self.assertEqual(blocks[0].xyxy,list(self.rect))

    def test_disagreement_does_not_retry_larger_crops_or_erase(self):
        blk=self.block()
        with patch.object(outline.shutil,'which',return_value='/usr/bin/tesseract'), \
             patch.object(outline.subprocess,'run',side_effect=[self.tsv(),self.tsv('TESTADO!')]) as ocr:
            new,refined=outline.improve_mobile_latin_blocks(self.image,self.mask,[blk],'por')
        self.assertFalse(refined)
        self.assertEqual(ocr.call_count,2)
        self.assertTrue(np.array_equal(self.mask,new))
        self.assertFalse(hasattr(blk,'text'))

if __name__=='__main__':
    unittest.main()
