"""Conservative Latin OCR for black SFX text enclosed by a white outline."""
from dataclasses import dataclass
import csv
import io
import re
import shutil
import subprocess
import unicodedata

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps


@dataclass
class OutlinedText:
    text: str
    confidence: float
    cap_height: float
    all_caps: bool
    mask: Image.Image
    glyph: Image.Image


def _holes(bright):
    padded = ImageOps.expand(bright, border=1, fill=0)
    ImageDraw.floodfill(padded, (0, 0), 128, thresh=0)
    return padded.point(lambda v:255 if v==0 else 0).crop((1,1,bright.width+1,bright.height+1))


def _extract(gray, threshold):
    bright=gray.point(lambda v:255 if v>=threshold else 0)
    bright_fraction=bright.histogram()[255]/(gray.width*gray.height)
    # A normal white balloon is handled by the normal OCR profile.
    if not .035 < bright_fraction < .72:
        return None
    holes=_holes(bright)
    dark=gray.point(lambda v:255 if v<130 else 0)
    glyph=ImageChops.multiply(holes,dark)
    bbox=glyph.getbbox()
    if not bbox:
        return None
    x0,y0,x1,y1=bbox
    glyph_count=glyph.histogram()[255]
    if x1-x0<30 or y1-y0<9 or (x1-x0) < 1.3*(y1-y0) or not .012 < glyph_count/(gray.width*gray.height) < .48:
        return None
    # Enclosed white rings in the artwork (buttons, jewelry, highlights)
    # can be misclassified as tiny black punctuation. Restrict the outline to
    # its own connected component; do not swallow a separate ring just because
    # it happens to be near a real glyph. Real large punctuation retains its
    # whole component. Components without any dark ink are never glyphs.
    cap=y1-y0
    closed=ImageChops.lighter(bright,holes)
    closed_array=np.asarray(closed)>0
    ink_array=np.asarray(glyph)>0
    try:
        import cv2
        count,labels=cv2.connectedComponents(closed_array.astype(np.uint8),connectivity=8)
    except ImportError:
        from scipy.ndimage import label
        labels,n=label(closed_array,np.ones((3,3),dtype=np.uint8))
        count=n+1
    counts=np.bincount(labels[ink_array],minlength=count)
    areas=np.bincount(labels.ravel(),minlength=count)
    keep=counts>0
    keep[0]=False
    # Only prune near-empty, isolated compact outlines at a large cap height;
    # small text, diacritics and significant punctuation remain untouched.
    tiny=max(3,min(12,round(cap*cap*.003)))
    if cap>=35:
        keep &= ~((counts<tiny)&(areas>=4*counts)&(areas<cap*cap*.045))
    if not keep.any():
        return None
    approved=keep[labels]
    glyph=Image.fromarray(np.uint8(ink_array & approved)*255)
    closed=Image.fromarray(np.uint8(approved)*255)
    bbox=glyph.getbbox()
    if bbox is None:
        return None
    # Keep enclosed glyphs, their close white outline and a one-pixel
    # anti-aliased fringe only; never fill an entire bounding rectangle.
    rad=max(3,min(14,round(cap*.15)))
    near=glyph.filter(ImageFilter.MaxFilter(2*rad+1))
    mask=ImageChops.multiply(near,closed)
    fringe=ImageChops.multiply(mask.filter(ImageFilter.MaxFilter(3)),gray.point(lambda v:255 if 170<=v<threshold else 0))
    mask=ImageChops.lighter(mask,fringe)
    bounds=mask.getbbox()
    if bounds is None or min(bounds[0],bounds[1],gray.width-bounds[2],gray.height-bounds[3])<1:
        return None
    if mask.histogram()[255] > gray.width*gray.height*.72:
        return None
    return glyph,mask,bbox


def _read_tsv(text):
    words=[]; confidences=[]; heights=[]
    for row in csv.DictReader(io.StringIO(text), delimiter='\t'):
        word=row.get('text','').strip()
        if not word:
            continue
        try:
            confidence=float(row['conf'])
            height=float(row['height'])/2
        except (ValueError,TypeError,KeyError):
            continue
        if confidence<0:
            continue
        words.append(word);confidences.append(confidence);heights.append(height)
    if not words:
        return None
    text=' '.join(words)
    letters=[c for c in text if c.isalpha()]
    latin_letters=[c for c in letters if 'LATIN' in unicodedata.name(c,'')]
    if len(latin_letters)<4 or len(latin_letters)!=len(letters):
        return None
    # Require at least one word containing four Latin letters, not a series
    # of coincidental SFX strokes. Reject low confidence rather than erase.
    if not any(len([c for c in w if c.isalpha()])>=4 for w in words):
        return None
    score=sum(confidences)/len(confidences)
    uppercase=sum(c.isupper() for c in letters)/len(letters)>=.9
    if score<78:
        return None
    return text,score,max(heights) if uppercase else 0.,uppercase


def _outlined_variants(gray):
    """Return both structurally sound threshold variants before running OCR."""
    if gray.width*gray.height>1_000_000 or gray.width<38 or gray.height<12:
        return None
    choices=[_extract(gray, threshold) for threshold in (214,232)]
    return choices if all(choice is not None for choice in choices) else None


def _recognize_outlined_variants(variants, lang, runner=None):
    if runner is None:
        if not shutil.which('tesseract'):
            return None
        def runner(image):
            buf=io.BytesIO();image.save(buf,format='PNG')
            return subprocess.run(['tesseract','stdin','stdout','-l',lang,'--psm','7','tsv'],
                                  input=buf.getvalue(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                  timeout=12,check=True).stdout.decode('utf-8',errors='replace')
    choices=[]
    for glyph,mask,bbox in variants:
        clean=ImageOps.invert(glyph.crop(bbox))
        clean=ImageOps.expand(clean.resize((clean.width*2,clean.height*2),Image.Resampling.BICUBIC),border=30,fill=255)
        try:
            parsed=_read_tsv(runner(clean))
        except (OSError,subprocess.SubprocessError,ValueError,TypeError):
            return None
        if parsed is None:
            return None
        text,score,cap,uppercase=parsed
        choices.append(OutlinedText(text,score,cap,uppercase,mask,glyph))
    a,b=choices
    norm=lambda s:' '.join(unicodedata.normalize('NFC',s).casefold().split())
    if norm(a.text)!=norm(b.text):
        return None
    # Threshold agreement gives stronger evidence than a single confident
    # word. Take the union only of close-to-glyph outlines.
    a.mask=ImageChops.lighter(a.mask,b.mask)
    return a


def read_outlined_latin(gray, lang='eng', runner=None):
    """Accept only strong, agreeing OCR on two threshold variants."""
    gray=gray.convert('L')
    variants=_outlined_variants(gray)
    return _recognize_outlined_variants(variants,lang,runner) if variants is not None else None


def _candidate_paddings(height):
    """CTD often detects glyph bodies rather than their outer white strokes.

    Try a few modest expansions proportional to detected line height; prefer
    the smallest crop with two closed outlines. A single fixed 22px limit
    clipped larger bold text despite otherwise valid detector overlap.
    Keep the search bounded independently of page dimensions.
    """
    initial=max(8,min(22,round(height*.22)))
    return sorted({initial,max(initial,min(36,round(height*.34))),
                   max(initial,min(48,round(height*.42))),
                   max(initial,min(56,round(height*.50)))})


def improve_mobile_latin_blocks(img, mask, blocks, lang, *, auto=False):
    """Refine recognized Latin blocks in the headless mobile pipeline only.

    Changes source text and replaces detector's broad pixels exclusively
    after two agreeing OCR variants and substantial detector/glyph overlap.
    Other OCR and non-Latin SFX stay with their original pipeline.
    """
    if mask is None or not blocks:
        return mask,False
    height,width=mask.shape[:2]
    updated=mask.copy()
    changed=False
    count=0
    rectangles=[]
    for blk in blocks:
        try: rectangles.append(tuple(map(int,blk.xyxy)))
        except (TypeError,ValueError):rectangles.append((0,0,0,0))
    for i,blk in enumerate(blocks):
        if count>=16:
            break
        if auto and getattr(blk,'language','') != 'eng':
            # CTD's script label is a classifier, not a language detector.
            # A Latin OCR result is independent evidence even if the detector
            # calls the box unknown or another script. Keep non-Latin boxes out.
            raw = getattr(blk, 'text', '')
            text = ' '.join(raw) if isinstance(raw, (list, tuple)) else str(raw)
            letters = [c for c in text if c.isalpha()]
            if len(letters) < 4 or any('LATIN' not in unicodedata.name(c, '') for c in letters):
                continue
        if getattr(blk,'vertical',False) or abs(getattr(blk,'angle',0))>18:
            continue
        x0,y0,x1,y1=rectangles[i]
        if x1-x0<35 or y1-y0<9 or (x1-x0)<1.25*(y1-y0):
            continue
        count+=1
        chosen=None
        # Start from the native detector rectangle for every candidate; don't
        # compound padding or relax the isolation/overlap gates. Check both
        # structural variants before OCR, so expanded crop searches never
        # multiply expensive Tesseract calls (one consensus per block).
        for p in _candidate_paddings(y1-y0):
            a,b,c,d=max(0,x0-p),max(0,y0-p),min(width,x1+p),min(height,y1+p)
            if a>=c or b>=d or any(a<r[2] and c>r[0] and b<r[3] and d>r[1] for j,r in enumerate(rectangles) if j!=i):
                continue
            crop=img[b:d,a:c]
            image=Image.fromarray(crop[:,:,::-1] if crop.ndim==3 else crop).convert('L')
            variants=_outlined_variants(image)
            if variants is None:
                continue
            old=mask[b:d,a:c]>127
            # Require the original detector to support the glyphs at both
            # thresholds. Additional padded areas cannot authorize unrelated
            # text or nearby artwork.
            supported=True
            for glyph_image,_,_ in variants:
                glyph=np.asarray(glyph_image)>0
                total=np.count_nonzero(glyph)
                if not total or np.count_nonzero(glyph & old)<.55*total:
                    supported=False
                    break
            if supported:
                chosen=(a,b,c,d,variants)
                break
        if chosen is None:
            continue
        x0,y0,x1,y1,variants=chosen
        recognized=_recognize_outlined_variants(variants,lang)
        if recognized is None:
            continue
        replacement=np.asarray(recognized.mask,dtype=np.uint8)
        bounds=recognized.mask.getbbox()
        if not bounds:
            continue
        bx0,by0,bx1,by1=bounds
        updated[y0:y1,x0:x1]=replacement
        left,top,right,bottom=x0+bx0,y0+by0,x0+bx1,y0+by1
        blk.xyxy=[left,top,right,bottom]
        # filter_mask_by_bboxes relies on line geometry, so update the
        # actual detected outline's enclosing polygon as well as xyxy.
        blk.lines=[[[left,top],[right,top],[right,bottom],[left,bottom]]]
        blk.angle=0
        blk._bounding_rect=[left,top,right-left,bottom-top]
        blk.text=[recognized.text]
        blk._lx_source_all_caps=recognized.all_caps
        blk._lx_source_outlined=True
        blk._lx_source_cap_height=recognized.cap_height
        blk.fg_colors=[0,0,0]
        blk.bg_colors=[255,255,255]
        changed=True
    return updated,changed
