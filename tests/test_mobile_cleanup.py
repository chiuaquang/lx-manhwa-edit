import unittest
import sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageChops, ImageFilter
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from mobile_cleanup import unsafe_cleanup, periodic_repair, restore_screen_tone
from mobile_render import compose_page


def screentone():
    y,x=np.indices((180,260))
    v=np.where((x%4==0)&(y%4==0),45,190).astype(np.uint8)
    return Image.fromarray(v).convert('RGB')


def mask():
    m=Image.new('L',(260,180))
    d=ImageDraw.Draw(m)
    for x in (50,90,130,170):
        d.ellipse((x,65,x+34,120),fill=255)
    return m


def mixed():
    bg=screentone()
    d=ImageDraw.Draw(bg)
    d.rectangle((94,0,140,179),fill=(8,8,8))
    d.rectangle((141,0,183,179),fill=(250,250,250))
    d.line((5,40,256,170),fill=(20,20,20),width=7)
    return bg


def block():
    return {'xyxy':[42,55,214,130], 'text':['ORIGINAL'], 'translation':'XONG RỒI!',
            '_lx_source_cap_height':32, 'fontformat':{'frgb':[0,0,0],'srgb':[255,255,255]}}


class CleanupTest(unittest.TestCase):
    def test_validated_carrier_improves_blurred_screentone(self):
        y,x=np.indices((160,240))
        gray=np.clip(145+65*np.sin(2*np.pi*(.26*x+.28*y))+23*np.cos(2*np.pi*(.26*x-.28*y)),0,255).astype(np.uint8)
        ref=Image.fromarray(gray).convert('RGB')
        mask=Image.new('L',ref.size)
        ImageDraw.Draw(mask).rectangle((80,50,165,110),fill=255)
        source=ref.copy();source.paste((0,0,0),(80,50,166,111))
        clean=ref.copy();clean.paste((145,145,145),(80,50,166,111))
        result=restore_screen_tone(source,clean,mask)
        self.assertIsNotNone(result)
        selected=np.asarray(mask)>0
        expected=np.asarray(ref,dtype=float)
        old=np.asarray(clean,dtype=float)
        new=np.asarray(result,dtype=float)
        self.assertTrue(np.array_equal(new[~selected],old[~selected]))
        self.assertLess(np.mean((new[selected]-expected[selected])**2),
                        .25*np.mean((old[selected]-expected[selected])**2))
    def test_carrier_avoids_colored_art_and_flat_background(self):
        m=mask()
        for bg in (Image.new('RGB',m.size,(200,40,80)),Image.new('RGB',m.size,'white')):
            self.assertIsNone(restore_screen_tone(bg,bg,m))

    def test_mixed_background_glyph_shaped_gray_fill_rejected(self):
        bg=mixed()
        m=mask()
        original=Image.composite(Image.new('RGB',bg.size,'white'),bg,m)
        # Generated fill has substantial artificial edges, enough to fool
        # an aggregate edge mean, but local gray seams and texture loss.
        art=Image.new('RGB',bg.size,(146,146,146))
        d=ImageDraw.Draw(art)
        for x in range(0,260,8):
            d.line((x,0,x+90,180),fill=(96,96,96),width=2)
        bad=Image.composite(art,bg,m)
        self.assertTrue(unsafe_cleanup(original,bad,m))
        self.assertIsNone(periodic_repair(original,m))
        out=compose_page(original,bad,m,[block()],'manga')
        self.assertEqual(out.unsafe_skipped,1)
        self.assertFalse(out.blocks)
        self.assertIsNone(ImageChops.difference(original,out.rendered).getbbox())

    def test_recover_strictly_periodic_screentone_exactly(self):
        bg=screentone()
        m=mask()
        orig=Image.composite(Image.new('RGB',bg.size,'white'),bg,m)
        bad=Image.composite(Image.new('RGB',bg.size,(150,150,150)),bg,m)
        recovered=periodic_repair(orig,m)
        self.assertIsNotNone(recovered)
        self.assertIsNone(ImageChops.difference(bg,recovered).getbbox())
        self.assertFalse(unsafe_cleanup(orig,recovered,m))

    def test_correct_native_line_art_not_rejected(self):
        bg=mixed()
        m=mask()
        original=Image.composite(Image.new('RGB',bg.size,'white'),bg,m)
        self.assertFalse(unsafe_cleanup(original,bg,m))

    def test_flat_balloon_and_no_outside_edits(self):
        bg=Image.new('RGB',(260,180),(240,237,231))
        m=mask()
        orig=Image.composite(Image.new('RGB',bg.size,'black'),bg,m)
        recovered=periodic_repair(orig,m)
        self.assertIsNotNone(recovered)
        self.assertIsNone(ImageChops.difference(bg,recovered).getbbox())
        self.assertFalse(unsafe_cleanup(orig,recovered,m))

if __name__=='__main__':unittest.main()
