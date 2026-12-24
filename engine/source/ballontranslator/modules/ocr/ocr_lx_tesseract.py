"""Local English comic OCR for clean light-background dialogue blocks."""
import io
import shutil
import subprocess

import numpy as np
import cv2
from PIL import Image

from .base import OCRBase, register_OCR
from ballontranslator.utils.lx_ocr_metrics import parse_tesseract_tsv


@register_OCR('lx_tesseract_en')
class LXTesseractEnglish(OCRBase):
    params = {'description': 'Offline Tesseract English OCR for light speech balloons; uncertain blocks are left unchanged.'}
    lang = 'eng'

    def _ocr_blk_list(self, img, blk_list, *args, **kwargs):
        # CTD may split lines from one balloon into separate text blocks. Group
        # only blocks sharing the same connected neutral-white background.
        # OCR the filled balloon contour to avoid clipping the first/last glyph.
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        white = gray >= 232
        if img.ndim == 3:
            white &= (img.max(axis=2) - img.min(axis=2)) <= 18
        _, labels, stats, _ = cv2.connectedComponentsWithStats(white.astype(np.uint8), connectivity=8)
        height, width = gray.shape
        groups = {}; ungrouped=[]
        for index, blk in enumerate(blk_list):
            x1,y1,x2,y2 = map(int, blk.xyxy)
            x1=max(0,x1); y1=max(0,y1); x2=min(width,x2); y2=min(height,y2)
            if x1>=x2 or y1>=y2 or blk.vertical or abs(blk.angle)>15:
                ungrouped.append((index,blk)); continue
            region=labels[y1:y2,x1:x2]; candidates=region[region>0]
            if candidates.size < region.size * .25:
                ungrouped.append((index,blk)); continue
            ids,counts=np.unique(candidates,return_counts=True); label=int(ids[counts.argmax()]);
            area=int(stats[label, cv2.CC_STAT_AREA]);
            # A balloon is a bounded contiguous light region substantially larger
            # than a detected line. Exclude full-page backgrounds and thin artifacts.
            if counts.max()<region.size*.25 or area<region.size*1.3 or area>width*height*.35:
                ungrouped.append((index,blk)); continue
            groups.setdefault(label,[]).append((index,blk))
        result=[]
        for label, group in groups.items():
            x,y,w,h,_=map(int,stats[label]); component=(labels[y:y+h,x:x+w]==label).astype(np.uint8)
            contours,_=cv2.findContours(component,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
            if not contours:
                ungrouped.extend(group); continue
            mask=cv2.drawContours(np.zeros_like(component),[max(contours,key=cv2.contourArea)],-1,1,thickness=cv2.FILLED)
            crop=gray[y:y+h,x:x+w].copy(); crop[mask==0]=255
            text, cap_height, all_caps = self._recognize(crop)
            if not text:
                ungrouped.extend(group); continue
            index,blk=group[0]
            if len(group)>1:
                boxes=np.array([b.xyxy for _,b in group]);blk.xyxy=[int(boxes[:,0].min()),int(boxes[:,1].min()),int(boxes[:,2].max()),int(boxes[:,3].max())]
                blk.lines=[line for _,b in group for line in b.lines];blk._bounding_rect=None;blk.angle=0;blk.merged=True
            blk.text=text
            blk._lx_source_cap_height = cap_height
            blk._lx_source_all_caps = all_caps
            blk.fg_colors=[0,0,0]
            result.append((index,blk))
        for index,blk in ungrouped:
            # Leave non-balloon artwork and unrecognized text untouched.
            blk.text='';result.append((index,blk))
        return [blk for _,blk in sorted(result,key=lambda row:row[0])]

    def ocr_img(self, img: np.ndarray, **kwargs) -> str:
        return self._recognize(img)[0]

    def _recognize(self, img: np.ndarray):
        if not img.size or not shutil.which('tesseract'):
            return '', 0.0, False
        gray = Image.fromarray(img[:, :, ::-1] if img.ndim == 3 else img).convert('L')
        # The profile is intentionally restricted to dark English text on a light balloon.
        # Avoid destructively treating colored title art, signs or dark bubbles as dialogue.
        if np.median(np.asarray(gray)) < 170:
            return '', 0.0, False
        # Upscale OCR crops only; never resize or soften the rendered page.
        enlarged = gray.resize((gray.width * 2, gray.height * 2), Image.Resampling.LANCZOS)
        canvas = Image.new('L', (enlarged.width + 36, enlarged.height + 36), 255)
        canvas.paste(enlarged, (18, 18))
        png = io.BytesIO()
        canvas.save(png, format='PNG')
        try:
            out = subprocess.run(['tesseract', 'stdin', 'stdout', '-l', self.lang, '--psm', '6', 'tsv'],
                                 input=png.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 timeout=20, check=True)
            return parse_tesseract_tsv(out.stdout.decode('utf-8', errors='replace'))
        except (subprocess.SubprocessError, OSError, ValueError, KeyError):
            return '', 0.0, False


@register_OCR('lx_tesseract_pt')
class LXTesseractPortuguese(LXTesseractEnglish):
    params = {'description': 'Offline Portuguese OCR for light balloons and conservative mobile Latin outline OCR.'}
    lang = 'por'
