"""Conservative mobile comic compositor.

The desktop engine detects/OCRs/translates/inpaints a page. This final
compositor uses its original detection rectangles and saved pixel mask,
not a resized screenshot of a Qt scene. Pillow's actual glyph ink bounds
include Vietnamese diacritics. No pixel outside approved old-text mask or
new glyph ink/outline is modified. Missing/unfittable text stays original.
"""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import math
from statistics import median
import unicodedata

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageStat
from mobile_cleanup import unsafe_cleanup, periodic_repair

FONTS = Path(__file__).resolve().parent / 'fonts'
PRESET_FILES = {
    'manhwa': ('Patrick Hand', FONTS / 'patrickhand/PatrickHand-Regular.ttf'),
    'manga': ('Bangers', FONTS / 'bangers/Bangers-Regular.ttf'),
}
SFX_FONT = ('Nunito Black Italic', FONTS / 'nunito/Nunito-BlackItalic.ttf')
Rect = tuple[int, int, int, int]


@lru_cache(maxsize=64)
def _font(preset, size):
    return ImageFont.truetype(str((SFX_FONT if preset=='sfx' else PRESET_FILES[preset])[1]), size)


def _rect(values, size) -> Rect | None:
    try:
        if len(values) != 4 or not all(math.isfinite(float(v)) for v in values):
            return None
        x0, y0, x1, y1 = map(float, values)
    except (TypeError, ValueError, OverflowError):
        return None
    w, h = size
    x0, y0, x1, y1 = max(0, math.floor(x0)), max(0, math.floor(y0)), min(w, math.ceil(x1)), min(h, math.ceil(y1))
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def _source(block):
    text = block.get('text')
    if isinstance(text, str):
        return text.strip()
    if isinstance(text, (list, tuple)):
        return ' '.join(str(v) for v in text if isinstance(v, str)).strip()
    return ''


def _normalized(text):
    return ' '.join(unicodedata.normalize('NFC', text).split())


def _estimate_cap(block, frame):
    measured = block.get('_lx_source_cap_height')
    try:
        measured = float(measured)
        if math.isfinite(measured) and 6 <= measured <= 300:
            return measured
    except (TypeError, ValueError, OverflowError):
        pass
    # Detection polygons describe individual lines, a better fallback than
    # the overall text block height. For non-English OCR, they are not a
    # true measurement of cap height and must be labeled approximate.
    line_heights = []
    for line in block.get('lines') or []:
        try:
            points = [(float(x), float(y)) for x, y in line]
            if len(points) != 4 or not all(math.isfinite(v) for p in points for v in p):
                continue
            h = (math.dist(points[0], points[3]) + math.dist(points[1], points[2])) / 2
            if 8 <= h <= 360:
                line_heights.append(h)
        except (TypeError, ValueError, OverflowError):
            continue
    if line_heights:
        return max(6., min(160., .78 * median(line_heights)))
    try:
        detected = float(block.get('_detected_font_size', 0))
        if math.isfinite(detected) and 8 <= detected <= 250:
            return .75 * detected
    except (TypeError, ValueError):
        pass
    return max(6., min(52., .42 * (frame[3]-frame[1])))


def _rgb(value, fallback):
    try:
        if len(value) < 3:
            return fallback
        return tuple(max(0, min(255, int(v))) for v in value[:3])
    except (TypeError, ValueError, OverflowError):
        return fallback


def _luma(color):
    return .299*color[0] + .587*color[1] + .114*color[2]


def _colors(block, clean, frame):
    fmt = block.get('fontformat') or {}
    crop = clean.crop(frame)
    crop.thumbnail((128, 128))
    stat = ImageStat.Stat(crop.convert('L'))
    mid, variability = stat.median[0], stat.stddev[0]
    ink = _rgb(fmt.get('frgb'), (0, 0, 0) if mid > 127 else (255, 255, 255))
    # If source color OCR failed on a plain background, ensure readable contrast.
    if variability < 18 and abs(_luma(ink)-mid) < 80:
        ink = (0, 0, 0) if mid > 127 else (255, 255, 255)
    opposite = (255, 255, 255) if _luma(ink) < 127 else (0, 0, 0)
    stroke_color = _rgb(fmt.get('srgb'), opposite)
    if abs(_luma(ink)-_luma(stroke_color)) < 100:
        stroke_color = opposite
    # On flat light balloons the previous default gave tiny letters a broad
    # outline; don't use one when already legible. On complex backgrounds
    # keep a modest contrasting outline independently of source nominal px.
    needs_stroke = variability >= 18 or abs(_luma(ink)-mid) < 80
    return ink, stroke_color, needs_stroke


def _bbox(font, text, stroke):
    return font.getbbox(text, anchor='ls', stroke_width=stroke)


def _wrap(font, text, max_width, stroke):
    words = text.split()
    if not words:
        return None
    lines, current = [], ''
    for word in words:
        if len(word) > 200:
            return None
        candidate = f'{current} {word}' if current else word
        b = _bbox(font, candidate, stroke)
        if b[2]-b[0] <= max_width:
            current = candidate
            continue
        if not current:
            return None
        lines.append(current)
        current = word
        b = _bbox(font, current, stroke)
        if b[2]-b[0] > max_width:
            return None
    lines.append(current)
    return lines


@dataclass
class Layout:
    frame: Rect
    source_frame: Rect
    text: str
    positions: list[tuple[str, int, int]]
    font: ImageFont.FreeTypeFont
    size: int
    stroke: int
    ink: tuple[int,int,int]
    stroke_color: tuple[int,int,int]
    cap: float
    family: str


def _fit(block, source_frame, frame, clean, preset, *, ocr_only=False):
    source_text = _source(block)
    # OCR-only needs just a conservative typography/frame estimate. No
    # source text is rendered by this branch, and no external API is used.
    translation = ('H' if source_text.casefold() != 'h' else 'A') if ocr_only else block.get('translation', '')
    if not source_text or not isinstance(translation, str) or len(source_text)>8000:
        return None
    text = _normalized(translation)
    if not text or text.casefold() == _normalized(source_text).casefold() or len(text) > 1000:
        return None
    if preset == 'manga' or block.get('_lx_source_all_caps'):
        text = text.upper()
    cap = _estimate_cap(block, source_frame)
    # Naturally broad, heavy italic Latin font for detected outlined manga
    # dialogue/SFX; ordinary manga dialogue keeps the Bangers preset.
    face = 'sfx' if block.get('_lx_source_outlined') or (preset=='manga' and block.get('_lx_source_all_caps')) else preset
    family = (SFX_FONT if face=='sfx' else PRESET_FILES[face])[0]
    font = _font(face, 100)
    metric = _bbox(font, 'H', 0)
    cap_ratio = max(.25, (metric[3]-metric[1])/100)
    target = max(9, min(192, round(cap/cap_ratio)))
    min_size = max(8, min(target, round(target*.55)))
    x0,y0,x1,y1 = frame
    width,height=x1-x0,y1-y0
    ink, stroke_color, needs_stroke = _colors(block, clean, frame)
    if width < 10 or height < 10:
        return None
    for size in range(target, min_size-1, -1):
        font = _font(face, size)
        stroke = max(1,min(6 if face=='sfx' else 4,round(size*(.065 if face=='sfx' else .055)))) if needs_stroke else 0
        gap = max(2, round(cap_ratio*size*.16))
        margin = max(1, round(size*.05))
        lines = _wrap(font, text, width-2*margin, stroke)
        if not lines:
            continue
        boxes = [_bbox(font, line, stroke) for line in lines]
        heights = [b[3]-b[1] for b in boxes]
        used = sum(heights)+(len(lines)-1)*gap
        if used > height-2*margin:
            continue
        # Place each baseline from actual ink extrema; detached grave,
        # circumflex, horn and dot below cannot be cut by a line-height box.
        top = y0+(height-used)//2
        positions = []
        for line, box, ink_h in zip(lines, boxes, heights):
            left = x0+(width-(box[2]-box[0]))//2
            positions.append((line, left-box[0], top-box[1]))
            top += ink_h+gap
        return Layout(frame,source_frame,'\n'.join(lines),positions,font,size,stroke,ink,stroke_color,cap,family)
    return None


def _overlap(a,b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _expanded_frame(block, original, others, clean):
    # Allow only modest expansion into a demonstrably uniform speech balloon.
    # Desktop Qt otherwise may fit into the broad region over artwork.
    x0,y0,x1,y1=original; w,h=x1-x0,y1-y0
    candidate=_rect((x0-w*.22,y0-h*.18,x1+w*.22,y1+h*.18),clean.size)
    if not candidate or candidate == original or any(_overlap(candidate,b) for b in others):
        return None
    crop=clean.crop(candidate)
    crop.thumbnail((128,128))
    gray=crop.convert('L')
    stat=ImageStat.Stat(gray)
    if stat.stddev[0] > 9:
        return None
    return candidate


def _severely_smoothed(source, clean, old_mask, frame):
    """Reject a large visibly smoothed repair over a textured/detailed region.

    The detector cannot know hidden line-art. A broad NS/LaMa smear is not an
    acceptable successful translation; compare texture in the untouched local
    ring with the filled mask interior and fail closed on extreme collapse.
    This catches obvious smear, not every bad reconstruction.
    """
    x0,y0,x1,y1=frame
    radius=10
    bounds=(max(0,x0-radius),max(0,y0-radius),min(source.width,x1+radius),min(source.height,y1+radius))
    mask=old_mask.crop(bounds)
    mask_count=mask.histogram()[255]
    if mask_count<1800 or mask_count<.16*(x1-x0)*(y1-y0):
        return False
    # Compare pixels far enough from the seam to avoid counting it as texture.
    interior=mask.filter(ImageFilter.MinFilter(7))
    ring=ImageChops.subtract(mask.filter(ImageFilter.MaxFilter(7)),mask)
    if interior.histogram()[255]<400 or ring.histogram()[255]<120:
        return False
    original=source.crop(bounds).convert('L')
    filled=clean.crop(bounds).convert('L')
    ring_std=ImageStat.Stat(original,ring).stddev[0]
    ring_edges=ImageStat.Stat(original.filter(ImageFilter.FIND_EDGES),ring).mean[0]
    if ring_std<22 or ring_edges<18:
        return False
    interior_edges=ImageStat.Stat(filled.filter(ImageFilter.FIND_EDGES),interior).mean[0]
    return interior_edges < .26*ring_edges


@dataclass
class PageResult:
    rendered: Image.Image
    background: Image.Image
    blocks: list[dict]
    skipped: int
    mask: Image.Image
    unsafe_skipped: int = 0
    rejected_mask: Image.Image | None = None


def compose_page(source, clean, engine_mask, page_blocks, preset, *, ocr_only=False):
    """Return safe background and rendered image, without altering input images.

    Mask edits are permitted only within accepted OCR/translation blocks and
    the saved detector mask. A block that cannot fit is not erased. The text
    glyphs all get their outlines before any foreground is painted, as in
    the Flutter editor. This is not a guarantee of restoring hidden artwork.
    """
    if source.size != clean.size or source.size != engine_mask.size:
        raise ValueError('Mobile layer dimensions changed')
    src, clean = source.convert('RGB'), clean.convert('RGB')
    old_mask = engine_mask.convert('L').point(lambda v: 255 if v > 127 else 0)
    rects = [_rect(block.get('_lx_source_bbox') or block.get('xyxy'), src.size) if isinstance(block, dict) else None for block in page_blocks]
    layout_pairs = []
    skipped = 0
    unsafe_skipped = 0
    rejected_mask = None
    for idx,(block,frame) in enumerate(zip(page_blocks,rects)):
        if frame is None or old_mask.crop(frame).getbbox() is None:
            skipped += 1
            continue
        if not isinstance(block,dict):
            skipped += 1
            continue
        # Slanted/vertical layouts require manual editing; a horizontal render
        # can cover unrelated art. Vertical source lines inside plain balloons
        # can still fit if the safe expansion succeeds.
        try:
            angle = float(block.get('_lx_source_angle') if block.get('_lx_source_angle') is not None else block.get('angle', 0))
            if not math.isfinite(angle) or abs(angle) > 20:
                skipped += 1
                continue
        except (TypeError,ValueError):
            skipped += 1
            continue
        others=[r for j,r in enumerate(rects) if j!=idx and r is not None]
        base=_fit(block,frame,frame,clean,preset,ocr_only=ocr_only)
        expanded=_expanded_frame(block,frame,others,clean)
        if expanded:
            wider=_fit(block,frame,expanded,clean,preset,ocr_only=ocr_only)
            if wider and (base is None or wider.size>base.size):
                base=wider
        if base is None or any(_overlap(base.frame,r) for r in others):
            skipped += 1
            continue
        # Test the actual approved mask in local native-resolution pixels.
        # A global texture average cannot detect glyph-shaped LaMa scars.
        x0,y0,x1,y1=frame
        p=max(10,min(24,round(base.cap*.2)))
        bounds=(max(0,x0-p),max(0,y0-p),min(src.width,x1+p),min(src.height,y1+p))
        local_mask=old_mask.crop(bounds)
        region=Image.new("L",local_mask.size)
        region_draw=ImageDraw.Draw(region)
        pad=max(2,min(8,round(base.cap*.12)))
        region_draw.rectangle((x0-pad-bounds[0],y0-pad-bounds[1],x1+pad-bounds[0]-1,y1+pad-bounds[1]-1),fill=255)
        for r in others:
            region_draw.rectangle((r[0]-bounds[0],r[1]-bounds[1],r[2]-bounds[0]-1,r[3]-bounds[1]-1),fill=0)
        local_mask=ImageChops.multiply(local_mask,region)
        source_crop=src.crop(bounds)
        clean_crop=clean.crop(bounds)
        unsafe = (_severely_smoothed(src,clean,old_mask,frame) or
                  unsafe_cleanup(source_crop,clean_crop,local_mask))
        if unsafe:
            repaired=periodic_repair(source_crop,local_mask)
            if repaired is None or unsafe_cleanup(source_crop,repaired,local_mask):
                skipped += 1
                unsafe_skipped += 1
                if rejected_mask is None:
                    rejected_mask=Image.new("L",src.size)
                # Record only this failed block’s exact approved mask.
                rejected_mask.paste(local_mask,bounds[:2],local_mask)
                continue
            clean.paste(repaired,bounds[:2],local_mask)
        layout_pairs.append((idx,block,base))

    approved=Image.new('L',src.size)
    approved_draw=ImageDraw.Draw(approved)
    rendered_blocks=[]
    accepted={i for i,_,_ in layout_pairs}
    for idx,block,layout in layout_pairs:
        x0,y0,x1,y1=layout.source_frame
        pad=max(2,min(8,round(layout.cap*.12)))
        approved_draw.rectangle((max(0,x0-pad),max(0,y0-pad),min(src.width,x1+pad)-1,min(src.height,y1+pad)-1),fill=255)
        # Editable metadata matches the actual font and region; strokeWidth
        # here is a pixel radius, not the upstream relative-width value.
        item=dict(block,xyxy=list(layout.frame),translation=_source(block) if ocr_only else layout.text,angle=0)
        fmt=dict(block.get('fontformat') or {})
        fmt.update(font_family=layout.family,font_size=layout.size,
                   frgb=list(layout.ink),srgb=list(layout.stroke_color),
                   stroke_width=layout.stroke,letter_spacing=1.0,
                   italic=False,font_weight=400,alignment=1,vertical=False)
        item['fontformat']=fmt
        rendered_blocks.append(item)
    # Even padded edges must not erase unrendered blocks.
    for idx,rect in enumerate(rects):
        if idx not in accepted and rect:
            x0,y0,x1,y1=rect
            approved_draw.rectangle((x0,y0,x1-1,y1-1),fill=0)
    mask=ImageChops.multiply(approved,old_mask)
    background=Image.composite(clean,src,mask)
    if ocr_only:
        return PageResult(src,background,rendered_blocks,skipped,mask,unsafe_skipped,rejected_mask)
    result=background.copy()
    draw=ImageDraw.Draw(result)
    for _,_,layout in layout_pairs:
        if layout.stroke:
            for line,x,y in layout.positions:
                draw.text((x,y),line,font=layout.font,anchor='ls',
                          fill=layout.stroke_color,stroke_width=layout.stroke,
                          stroke_fill=layout.stroke_color)
    for _,_,layout in layout_pairs:
        for line,x,y in layout.positions:
            draw.text((x,y),line,font=layout.font,anchor='ls',fill=layout.ink)
    return PageResult(result,background,rendered_blocks,skipped,mask,unsafe_skipped,rejected_mask)
