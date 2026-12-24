import importlib.util
from pathlib import Path
import unittest
import numpy as np
from PIL import Image, ImageDraw, ImageFont
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('lx_balloon_fallback',ROOT/'engine/source/ballontranslator/utils/lx_balloon_fallback.py')
fallback=importlib.util.module_from_spec(spec);spec.loader.exec_module(fallback)

class FallbackTests(unittest.TestCase):
    def test_large_light_balloon_text_fallback(self):
        im=Image.new('RGB',(720,460),'#808080')
        d=ImageDraw.Draw(im);d.ellipse((40,40,680,410),fill='white',outline='black',width=4)
        font=ImageFont.truetype(str(ROOT/'backend/fonts/bangers/Bangers-Regular.ttf'),68)
        d.text((360,215),'HELLO!\nHOW ARE YOU?',font=font,fill='black',anchor='mm',align='center')
        tsv='level\tblock_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n5\t1\t1\t1\t290\t155\t149\t53\t96\tHELLO!\n5\t2\t1\t1\t196\t220\t112\t51\t96\tHOW\n5\t2\t1\t1\t312\t220\t91\t51\t95\tARE\n5\t2\t1\t1\t414\t220\t117\t52\t96\tYOU?\n'
        blocks,mask=fallback.detect_light_balloon_lines(np.asarray(im),tsv)
        self.assertEqual(len(blocks),1)
        self.assertEqual(blocks[0]['text'],['HELLO!','HOW ARE YOU?'])
        self.assertGreater(np.count_nonzero(mask),1000)
        self.assertFalse(mask[:100].any())
        self.assertFalse(mask[:,600:].any())
        # Strong confidence on a dark artwork background is not enough.
        bad=np.full_like(np.asarray(im),50)
        blocks,mask=fallback.detect_light_balloon_lines(bad,tsv)
        self.assertFalse(blocks);self.assertFalse(mask.any())

if __name__=='__main__':unittest.main()
