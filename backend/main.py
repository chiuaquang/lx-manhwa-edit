import os, sys, subprocess, tempfile, secrets, io, json, logging, shutil, base64, math, csv, unicodedata, time
from statistics import median
from pathlib import Path
from threading import Lock
from fastapi import FastAPI, UploadFile, File, Form, Header, HTTPException
from fastapi.responses import Response
from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageDraw
from mobile_render import compose_page, PRESET_FILES
from mobile_cleanup import restore_screen_tone
from editor_worker import native_crop_bounds
from progress_state import progress_path, write_progress
from warm_engine import engine as warm_engine, WarmEngine

app = FastAPI(title='BallonsTranslator Mobile MVP')
lock = Lock()
Image.MAX_IMAGE_PIXELS = 25_000_000
FONT_PRESETS = {
    'manhwa': {'font_family': 'Patrick Hand', 'letter_spacing': 1.0, 'line_spacing': 1.10, 'font_weight': 400, 'vertical': False, 'alignment': 1},
    'manga': {'font_family': 'Bangers', 'letter_spacing': 1.0, 'line_spacing': 1.05, 'font_weight': 400, 'vertical': False, 'alignment': 1},
}
def apply_font_preset(settings, font_style):
    if font_style in FONT_PRESETS:
        settings.setdefault('global_fontformat', {}).update(FONT_PRESETS[font_style])
        settings.update(let_family_flag=1, let_writing_mode_flag=1, let_alignment_flag=1, let_letter_case='capitalize' if font_style == 'manhwa' else 'uppercase')

def prepare_engine_settings(settings, provider, font_style, source_lang='auto', image_width=None):
    # Preserve the source pixels where OCR could not recognize any text.
    settings['restore_ocr_empty'] = True
    module = settings.setdefault('module', {})
    # Mobile pages should never replace a broad inferred speech-balloon area.
    # Restrict detector masks to text blocks and preserve OCR stroke choices.
    module.update(check_need_inpaint=False, filter_mask_by_bboxes=True)
    settings.update(let_fnteffect_flag=0, let_fntstroke_flag=0, let_fnt_scolor_flag=0,
                    imgsave_ext='.png', intermediate_imgsave_ext='.png')
    if provider == 'google':
        module.update(translator='google', translate_source='Auto', translate_target='Tiếng Việt', enable_translate=True)
    elif provider in ('index-2b','index-9b','index-35b'):
        module.update(translator='lx_'+provider.replace('-','_'), translate_source='Auto', translate_target='Tiếng Việt', enable_translate=True)
    elif provider == 'ocr-only':
        # Never call a translation provider on behalf of a private API account.
        module.update(translator='Copy Source', enable_translate=False, enable_detect=True, enable_ocr=True, enable_inpaint=True)
    apply_font_preset(settings, font_style)
    if source_lang == 'pt':
        module['ocr'] = 'lx_tesseract_pt'
        if provider in ('google','index-2b','index-9b','index-35b'):
            module['translate_source'] = 'Português'
    if source_lang == 'en':
        module['ocr'] = 'lx_tesseract_en'
        if provider in ('google','index-2b','index-9b','index-35b'):
            module['translate_source'] = 'English'
        if font_style == 'manhwa' and image_width:
            settings['global_fontformat']['font_size'] = max(14, min(96, round(image_width / 30)))
            settings.update(let_fntsize_flag=1, let_autolayout_flag=True, let_letter_case="none")
    return settings

def retry_native_cleanup(original, clean, rejected_mask, settings, root, folder, timeout, *, broad=False, alternative_model=None):
    """Retry one small unsafe region with native-pixel context in an isolated worker.

    Only server-configured neural models are eligible. The caller validates
    the retried output again; no worker success alone can approve bad art.
    """
    if rejected_mask is None or timeout < 12:
        return None
    region=rejected_mask.getbbox()
    if region is None:
        return None
    # Operator-only override, never a request field. Keep the primary model
    # and its config untouched, including in the next queued request.
    retry_settings=json.loads(json.dumps(settings))
    module=retry_settings.setdefault('module',{})
    # Glyph-shaped holes can trick a neural model into painting the old
    # outlines back into the background. For a small Latin text block,
    # infer with a contiguous rectangle instead; only the small expanded
    # detector mask may be committed. The installed primary model is used.
    model=alternative_model or (module.get('inpainter') if broad else (os.getenv('LX_NATIVE_INPAINT_MODEL') or module.get('inpainter')))
    known_models={'aot':('aot_inpainter.ckpt',1024),
                  'lama_large_512px':('lama_large_512px.ckpt',512),
                  'lama_mpe':('lama_mpe.ckpt',1024)}
    if model not in known_models:
        return None
    filename,default_size=known_models[model]
    # Weight downloads are not part of a live user job; an operator installs
    # and verifies the official checkpoint before enabling retry.
    if not (root/'data/models'/filename).is_file():
        return None
    params=module.setdefault('inpainter_params',{}).setdefault(model,{})
    param=params.get('inpaint_size',default_size)
    if isinstance(param,dict):param=param.get('value',default_size)
    try:limit=min(768,int(param))
    except (TypeError,ValueError):return None
    module['inpainter']=model
    params['device']='cpu'
    params['inpaint_size']=param
    if model.startswith('lama'):params['precision']='fp32'
    w,h=region[2]-region[0],region[3]-region[1]
    # Multiple dispersed regions or huge text surfaces should not trigger a
    # second expensive inference; leave those blocks original for manual edit.
    if max(w,h)>limit-48 or w*h>160_000:
        return None
    try:
        # Pass actual native context up to the configured model limit, not
        # a short crop padded by mirrored artwork. The worker uses the same
        # size rule so a second crop cannot discard that context.
        write_mask=rejected_mask
        if broad:
            # Three native pixels are enough to clear antialiased halo edges.
            # Do not replace the entire inferred rectangle in the final image.
            write_mask=rejected_mask.filter(ImageFilter.MaxFilter(7))
            infer_mask=Image.new('L',original.size)
            bx0,by0,bx1,by1=write_mask.getbbox()
            ImageDraw.Draw(infer_mask).rectangle((max(0,bx0-1),max(0,by0-1),min(original.width-1,bx1),min(original.height-1,by1)),fill=255)
        else:
            infer_mask=rejected_mask
        box=native_crop_bounds(infer_mask.getbbox(),original.width,original.height,limit)
        mask_crop=infer_mask.crop(box)
        write_crop=write_mask.crop(box)
        with tempfile.TemporaryDirectory(prefix='retry-',dir=folder) as tmp:
            path=Path(tmp)
            original.crop(box).save(path/'image.png')
            mask_crop.save(path/'mask.png')
            local_config=path/'retry-config.json'
            local_config.write_text(json.dumps(retry_settings,ensure_ascii=False),encoding='utf-8')
            # The worker receives a cap no larger than the actual native ROI.
            subprocess.run([os.getenv('BT_PYTHON',sys.executable),str(Path(__file__).with_name('editor_worker.py').resolve()),
                            str(path/'image.png'),str(path/'mask.png'),str(path/'out.png'),str(local_config)],
                            cwd=root,timeout=min(55,timeout),check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                            env={**os.environ,'QT_QPA_PLATFORM':'offscreen','OMP_THREAD_LIMIT':'1'})
            with Image.open(path/'out.png') as img:
                if img.size!=mask_crop.size:return None
                local_clean=img.convert('RGB')
                if os.getenv('LX_SCREENTONE_RESTORE')=='1':
                    # The manual repair already restores verified texture.
                    # Apply the same method to automatic retries using the broad
                    # inference mask, so hidden original glyphs cannot train it.
                    textured=restore_screen_tone(original.crop(box),local_clean,mask_crop)
                    if textured is not None:local_clean=textured
                merged=clean.copy()
                merged.paste(local_clean,box[:2],write_crop)
                return (merged,write_mask) if broad else merged
    except (OSError,ValueError,TypeError,subprocess.SubprocessError) as exc:
        logging.getLogger(__name__).warning('Native inpaint retry not available: %s',type(exc).__name__)
        return None


def native_page_spans(im):
    """Split a very tall image only across broad, uniform blank rows."""
    width, height = im.size
    if height <= 3 * width:
        return [(0, height)]
    row_width = min(64, width)
    preview = im.convert('L').resize((row_width, height), Image.Resampling.BOX).tobytes()
    blank = []
    for y in range(height):
        row = preview[y * row_width:(y + 1) * row_width]
        blank.append(max(row) < 24 or min(row) > 232)
    cuts=[]; start=0; y=0
    while y < height:
        if not blank[y]:
            y += 1; continue
        a=y
        while y < height and blank[y]: y += 1
        if y-a >= max(8, width//100):
            cuts.append((a,y))
    spans=[]
    while height-start > 3 * width:
        target=start+round(2.5*width)
        candidates=[]
        for a,b in cuts:
            lo=max(a+4,target-width//2,start+width)
            hi=min(b-4,target+width//2,height-width//2)
            if lo<=hi: candidates.append(max(lo,min(hi,target)))
        if not candidates: break
        cut=min(candidates,key=lambda c: abs(c-target))
        if cut <= start: break
        spans.append((start,cut)); start=cut
    spans.append((start,height))
    return spans

@app.get('/fonts')
def fonts():
    return {'default': 'manhwa', 'presets': [{'id': 'manhwa', 'name': 'Manhwa', 'family': 'Patrick Hand'}, {'id': 'manga', 'name': 'Manga', 'family': 'Bangers'}, {'id': 'original', 'name': 'Gốc', 'family': 'Tự động'}]}

@app.get('/health')
def health():
    mode = os.getenv('BT_MODE', 'engine')
    configured = (Path(os.getenv('BT_ROOT', '')) / 'ballontranslator').is_dir() and Path(os.getenv('BT_CONFIG', '')).is_file()
    return {'status': 'ok', 'mode': mode, 'engine_configured': configured, 'token_configured': bool(os.getenv('BT_TOKEN')), 'engine_verified': False}

@app.post('/translate')
def translate(image: UploadFile = File(...), authorization: str = Header(default=''), provider: str = Form('google'), font_style: str = Form('manhwa'), source_lang: str = Form('auto'), editable: bool = Form(False), dictionary: str = Form(''), warm_session: str = Form('')):
    token = os.getenv('BT_TOKEN', '')
    if not token or not secrets.compare_digest(authorization, 'Bearer '+token):
        raise HTTPException(401, 'Unauthorized')
    if provider not in ('google', 'configured','index-2b','index-9b','index-35b','ocr-only'): raise HTTPException(400, 'Unsupported provider')
    ocr_only = provider == 'ocr-only'
    if ocr_only and (not editable or font_style not in FONT_PRESETS):raise HTTPException(400,'OCR-only requires editable layers and Manhwa/Manga preset')
    if font_style not in (*FONT_PRESETS, 'original'): raise HTTPException(400, 'Unsupported font preset')
    if source_lang not in ('auto', 'en', 'pt'): raise HTTPException(400, 'Unsupported source language')
    raw = image.file.read(15*1024*1024+1)
    if len(raw)>15*1024*1024: raise HTTPException(413, 'Image too large')
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.format not in ('PNG','JPEG','WEBP') or im.width*im.height>25_000_000: raise ValueError()
            source = im.convert('RGB')
            buf=io.BytesIO(); source.save(buf, format='PNG'); clean=buf.getvalue()
    except Exception: raise HTTPException(400, 'Invalid image')
    if editable and source.width*source.height>12_000_000:raise HTTPException(413,'Editable pages limited to 12 megapixels')
    if editable and os.getenv('BT_MODE')=='demo':raise HTTPException(503,'Editable layers require real engine')
    if os.getenv('BT_MODE')=='demo':
        return Response(clean, media_type='image/png', headers={'X-BT-Mode':'demo'})
    if source_lang in ('en','pt'):
        if not shutil.which('tesseract'):
            raise HTTPException(503, 'Selected Tesseract OCR language not installed')
        try:
            lang = {'en':'eng','pt':'por'}[source_lang]
            installed = subprocess.run(['tesseract','--list-langs'],capture_output=True,
                                       text=True,timeout=8,check=True).stdout.splitlines()
            if lang not in installed:
                raise HTTPException(503, 'Selected Tesseract OCR language not installed')
        except (OSError,subprocess.SubprocessError):
            raise HTTPException(503, 'Unable to verify selected OCR language')
    root=Path(os.environ.get('BT_ROOT','')).resolve()
    config=Path(os.environ.get('BT_CONFIG','')).resolve()
    dictionary_data=None
    if dictionary:
        if provider not in ('google','index-2b','index-9b','index-35b'):
            raise HTTPException(400,'Dictionary not supported by provider')
        try:
            import importlib.util
            spec=importlib.util.spec_from_file_location('lx_series_dictionary', root/'ballontranslator/utils/lx_series_dictionary.py')
            if spec is None or spec.loader is None:raise ValueError()
            adapter=importlib.util.module_from_spec(spec);spec.loader.exec_module(adapter)
            dictionary_data=adapter.validate_dictionary(dictionary)
        except (ImportError,OSError,ValueError,TypeError):raise HTTPException(400,'Invalid series dictionary')
    if not (root/'ballontranslator').is_dir() or not config.is_file(): raise HTTPException(503,'Engine not configured')
    if not lock.acquire(blocking=False): raise HTTPException(429,'Engine busy')
    try:
        with tempfile.TemporaryDirectory(prefix='bt-') as tmp:
            started=time.monotonic()
            retry_used=False
            warm_hit=False
            folder=Path(tmp)/'pages'; folder.mkdir()
            spans = native_page_spans(source) if source_lang in ('en','pt') else [(0,source.height)]
            for i,(a,b) in enumerate(spans):
                name = 'page' if len(spans)==1 else f'page{i:03d}'
                source.crop((0,a,source.width,b)).save(folder/f'{name}.png')
            try:
                settings = json.loads(config.read_text(encoding='utf-8'))
                prepare_engine_settings(settings, provider, font_style, source_lang, source.width)
                local_config = Path(tmp) / 'mobile-config.json'
                local_config.write_text(json.dumps(settings, ensure_ascii=False), encoding='utf-8')
                run_env={**os.environ,'QT_QPA_PLATFORM':'offscreen','OMP_THREAD_LIMIT':'1','BT_LX_MOBILE_QUALITY':'1','BT_LX_MOBILE_SOURCE':source_lang}
                # Explicitly clear inherited stale dictionary context.
                run_env.pop('BT_LX_SERIES_DICTIONARY',None)
                if dictionary_data is not None:
                    dict_path=Path(tmp)/'series-dictionary.json'
                    dict_path.write_text(json.dumps(dictionary_data,ensure_ascii=False),encoding='utf-8')
                    run_env['BT_LX_SERIES_DICTIONARY']=str(dict_path)
                if progress_path.get():run_env['BT_LX_JOB_PROGRESS']=progress_path.get()
                write_progress('detect')
                if WarmEngine.eligible(warm_session,provider):
                    warm_hit=warm_engine.run(warm_session,folder,local_config,root,run_env,dictionary_data)
                else:
                    warm_engine.stop()
                    subprocess.run([os.getenv('BT_PYTHON',sys.executable),'-m','ballontranslator','--headless','--exec_dirs',str(folder),'--config',str(local_config)],cwd=root,input=b'exit\n',stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=600,check=True,env=run_env)
                write_progress('render')
            except (subprocess.SubprocessError,OSError,ValueError,TypeError,AttributeError) as exc:
                logging.getLogger(__name__).error('Engine failure: %s (exit=%s)', type(exc).__name__, getattr(exc, 'returncode', None))
                raise HTTPException(502,'Engine failed or timed out')
            rendered = Image.new('RGB',source.size)
            background = Image.new('RGB',source.size) if editable else None
            blocks=[]
            use_mobile = font_style in PRESET_FILES
            skipped = rendered_count = unsafe = 0
            if editable or use_mobile:
                try: pages=json.loads((folder/'imgtrans_pages.json').read_text(encoding='utf-8'))['pages']
                except (OSError,ValueError,KeyError): raise HTTPException(502,'Engine project metadata missing')
            for i,(a,b) in enumerate(spans):
                name = 'page' if len(spans)==1 else f'page{i:03d}'
                results=list((folder/'result').glob(f'{name}.*'))
                if not results and not ocr_only: raise HTTPException(502,'No rendered image')
                dims = (source.width,b-a)
                original = source.crop((0,a,source.width,b))
                if use_mobile:
                    page_blocks=pages.get(name+'.png')
                    if not isinstance(page_blocks,list):raise HTTPException(502,'Engine page metadata missing')
                    if page_blocks:
                        clean_files=list((folder/'inpainted').glob(f'{name}.*'))
                        mask_files=list((folder/'mask').glob(f'{name}.*'))
                        if not clean_files or not mask_files:
                            raise HTTPException(502,'Engine pixel mask or inpaint layer missing')
                        with Image.open(clean_files[0]) as im:
                            if im.size != dims: raise HTTPException(502,'Inpaint layer dimensions changed')
                            clean_page=im.convert('RGB')
                        with Image.open(mask_files[0]) as im:
                            if im.size != dims: raise HTTPException(502,'Mask dimensions changed')
                            page_mask=im.convert('L')
                        try:
                            output=compose_page(original,clean_page,page_mask,page_blocks,font_style,ocr_only=ocr_only)
                            if output.unsafe_skipped and not retry_used and os.getenv('LX_NATIVE_INPAINT_RETRY')=='1':
                                retry_used=True
                                # Neural retry needs the memory budget of the whole server.
                                warm_engine.stop()
                                write_progress('refine')
                                # Try a second installed neural architecture if
                                # the default candidate still fails validation.
                                primary=settings.get('module',{}).get('inpainter')
                                models=[None]
                                if primary=='lama_large_512px':models.append('aot')
                                elif primary=='aot':models.append('lama_large_512px')
                                else:models.extend(['lama_large_512px','aot'])
                                for alternative in models:
                                    candidate=retry_native_cleanup(original,clean_page,output.rejected_mask,
                                                                   settings,root,folder,550-(time.monotonic()-started),broad=True,alternative_model=alternative)
                                    if candidate is None:continue
                                    retried,expanded_mask=candidate
                                    checked=compose_page(original,retried,ImageChops.lighter(page_mask,expanded_mask),page_blocks,font_style,ocr_only=ocr_only)
                                    if checked.unsafe_skipped<output.unsafe_skipped and len(checked.blocks)>len(output.blocks):
                                        output=checked
                                        break
                        except (OSError,ValueError,TypeError,AttributeError):
                            raise HTTPException(502,'Mobile text layout failed')
                        write_progress('render')
                        rendered.paste(output.rendered,(0,a))
                        rendered_count += len(output.blocks); skipped += output.skipped
                        unsafe += output.unsafe_skipped
                        if editable:
                            background.paste(output.background,(0,a))
                            for block in output.blocks:
                                item=editor_block(block,source.width,b-a,a,len(blocks))
                                if item:blocks.append(item)
                    else:
                        rendered.paste(original,(0,a))
                        if editable:background.paste(original,(0,a))
                    continue
                with Image.open(results[0]) as im:
                    if im.size != dims: raise HTTPException(502,'Rendered image dimensions changed')
                    rendered.paste(im.convert('RGB'),(0,a))
                if editable:
                    page_blocks=pages.get(name+'.png')
                    if not isinstance(page_blocks,list):raise HTTPException(502,'Engine page metadata missing')
                    clean_files=list((folder/'inpainted').glob(f'{name}.*'))
                    if clean_files:
                        with Image.open(clean_files[0]) as im:
                            if im.size != dims:raise HTTPException(502,'Inpaint layer dimensions changed')
                            background.paste(im.convert('RGB'),(0,a))
                    elif page_blocks:raise HTTPException(502,'Engine inpaint layer missing')
                    else:background.paste(original,(0,a))
                    for block in page_blocks:
                        item=editor_block(block,source.width,b-a,a,len(blocks))
                        if item:blocks.append(item)
            # Report identical output honestly: it can mean a page without text or a failed OCR/translator.
            changed = '1' if ImageChops.difference(source, rendered).getbbox() else '0'
            headers={'X-BT-Mode':'engine','X-BT-Changed':changed,'X-BT-Warm':'1' if warm_hit else '0'}
            if ocr_only:headers['X-BT-Provider']='ocr-only'
            if use_mobile:
                headers.update({'X-BT-Blocks-Rendered':str(rendered_count),'X-BT-Blocks-Skipped':str(skipped),'X-BT-Blocks-Unsafe':str(unsafe)})
            if editable:
                def png64(im):
                    f=io.BytesIO();im.save(f,'PNG');return base64.b64encode(f.getvalue()).decode('ascii')
                return Response(json.dumps({'width':source.width,'height':source.height,'clean':png64(background),'blocks':blocks, **({} if ocr_only else {'preview':png64(rendered)})},ensure_ascii=False),media_type='application/json',headers=headers)
            buf=io.BytesIO(); rendered.save(buf,format='PNG')
            return Response(buf.getvalue(),media_type='image/png',headers=headers)
    except BaseException:
        warm_engine.stop()
        raise
    finally: lock.release()

def editor_block(block,width,height,offset,index):
    """Expose supported editable attributes; keep source geometry clamped."""
    try:
        raw=block.get('xyxy')
        if len(raw)!=4 or not all(math.isfinite(float(v)) for v in raw):return None
        x0,y0,x1,y1=map(float,raw)
        x0,y0=max(0,x0),max(0,y0)
        x1,y1=min(width,x1),min(height,y1)
        if x1-x0<1 or y1-y0<1:return None
        text=block.get('translation','')
        if not isinstance(text,str) or not text.strip():return None
        fmt=block.get('fontformat',{})
        def rgb(key,default):
            v=fmt.get(key,default)
            if not isinstance(v,list) or len(v)<3:return default
            return [max(0,min(255,int(c))) for c in v[:3]]
        try:cap=float(block.get('_lx_source_cap_height') or 0)
        except (TypeError,ValueError):cap=0
        if not math.isfinite(cap) or not 5<=cap<=300:cap=0
        return {'id':str(index),'x':x0,'y':y0+offset,'w':x1-x0,'h':y1-y0,
                'sourceCapHeight':cap,
                'source':block.get('text','') if isinstance(block.get('text'),str) else ' '.join(map(str,block.get('text',[]))),'text':text,
                'font':str(fmt.get('font_family','Patrick Hand')),
                'size':max(6,min(300,float(fmt.get('font_size',24)))),
                'color':rgb('frgb',[0,0,0]),'stroke':rgb('srgb',[255,255,255]),
                'strokeWidth':max(0,min(20,float(fmt.get('stroke_width',0)))),
                'angle':float(block.get('angle',0)),'italic':bool(fmt.get('italic',False)),
                'bold':float(fmt.get('font_weight',400))>=600,'underline':bool(fmt.get('underline',False)),
                'alignment':int(fmt.get('alignment',1)),'lineSpacing':float(fmt.get('line_spacing',1.12)),'letterSpacing':0,'opacity':float(fmt.get('opacity',1)),'shadow':0}
    except (TypeError,ValueError,AttributeError,OverflowError):return None

def editor_authorize(authorization):
    token = os.getenv('BT_TOKEN', '')
    if not token or not secrets.compare_digest(authorization, 'Bearer '+token):
        raise HTTPException(401, 'Unauthorized')

def read_editor_image(upload, mask=False):
    raw = upload.file.read(15*1024*1024+1)
    if len(raw)>15*1024*1024: raise HTTPException(413,'Image too large')
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.format not in (('PNG',) if mask else ('PNG','JPEG','WEBP')) or im.width*im.height>25_000_000:
                raise ValueError()
            return im.convert('L' if mask else 'RGB')
    except Exception:
        raise HTTPException(400,'Invalid image or mask')

MANUAL_INPAINTERS = ('configured','opencv-tela','aot','lama_large_512px')
MASK_MODES = ('area','dark_text','dark_text_tight','light_text','outlined_text','outlined_text_tight')


def _binary_components(raw, width, height, diagonals=True):
    """Iterate connected components in a bounded cropped binary mask."""
    left=bytearray(1 if v else 0 for v in raw)
    for start in range(len(left)):
        if not left[start]:continue
        left[start]=0
        stack=[start]
        component=[]
        while stack:
            p=stack.pop()
            component.append(p)
            x=p%width;y=p//width
            for yy in range(max(0,y-1),min(height,y+2)):
                for xx in range(max(0,x-1),min(width,x+2)):
                    if not diagonals and xx!=x and yy!=y:continue
                    q=yy*width+xx
                    if left[q]:
                        left[q]=0;stack.append(q)
        yield component


def _enclosed_holes(binary):
    """Return holes not connected to outside, with explicit one-pixel border."""
    w,h=binary.size
    padded=ImageOps.expand(binary,border=1,fill=0)
    ImageDraw.floodfill(padded,(0,0),128,thresh=0)
    return padded.point(lambda v:255 if v==0 else 0).crop((1,1,w+1,h+1))


def _bounded_grow(binary, radius):
    # A small repeated filter avoids a large rank-filter kernel on CPU.
    for _ in range(radius):
        binary=binary.filter(ImageFilter.MaxFilter(3))
    return binary


def _tight_white_outline(gray, selection, threshold, halo_width, expand):
    """Mask closed white halos attached to dark lettering, not arbitrary white art.

    Detect dark holes in the bright outline, reject speckles and unsafe edge
    components, then keep only the halo close to those holes.
    This is conservative morphology, not semantic text detection: a similar
    enclosed drawing can still match. Inspect the exact mask before inpaint.
    """
    w,h=gray.size
    if w*h>1_500_000:
        raise HTTPException(400,'Tight outline: select a smaller region (maximum 1.5 MP)')
    if threshold<170:
        raise HTTPException(400,'Tight outline: brightness threshold must be at least 170')
    bright=ImageChops.multiply(gray.point(lambda v:255 if v>=threshold else 0),selection)
    holes=ImageChops.multiply(_enclosed_holes(bright),selection)
    values=gray.tobytes()
    dark_limit=min(160,threshold-40)
    plausible=bytearray(w*h)
    for comp in _binary_components(holes.tobytes(),w,h,diagonals=False):
        dark_count=sum(values[i]<=dark_limit for i in comp)
        # A real letter body (or punctuation) needs several dark pixels, not
        # a single screentone/codec dot or a mostly light isolated region.
        if dark_count<4 or dark_count*10 < len(comp)*4:continue
        for i in comp:plausible[i]=255
    if not any(plausible):
        raise HTTPException(400,'Tight outline: no enclosed dark glyphs; select around complete lettering')
    # Closed components are evaluated with all their holes to avoid splitting
    # inner counters (e.g. O). Keep components whose actual glyph neighborhood
    # is entirely within the selection.
    closed=ImageChops.lighter(bright,holes)
    sel=selection.tobytes()
    # Pixels at an irregular brush edge are just as unsafe as a rectangle edge.
    edge=ImageChops.subtract(selection,selection.filter(ImageFilter.MinFilter(3))).tobytes()
    accepted=bytearray(w*h);accepted_holes=bytearray(w*h)
    # Local support also permits a thin white art line connected to the halo:
    # evaluate the actual near-glyph footprint, not the total length of the
    # connected bright component. Do not trust a broad white background.
    all_seed=Image.frombytes('L',(w,h),bytes(plausible))
    all_seed=ImageChops.lighter(all_seed,_enclosed_holes(all_seed))
    local_support=_bounded_grow(all_seed,halo_width).tobytes()
    def touches_edge(i):
        return edge[i] or i%w in (0,w-1) or i//w in (0,h-1) or not sel[i]
    for comp in _binary_components(closed.tobytes(),w,h):
        seeds=[i for i in comp if plausible[i]]
        if not seeds:continue
        if any(touches_edge(i) for i in comp):
            local=[i for i in comp if local_support[i]]
            # The actual glyph neighborhood must be safely interior. If most
            # of a boundary-connected component is unrelated white background,
            # fail closed instead of converting its contours into 'text'.
            if not local or len(local)*2<len(comp) or any(touches_edge(i) for i in local):
                continue
        for i in comp:accepted[i]=255
        for i in seeds:accepted_holes[i]=255
    if not any(accepted_holes):
        raise HTTPException(400,'Tight outline: no safely enclosed outline; widen selection or inspect regular mode')
    valid=Image.frombytes('L',(w,h),bytes(accepted))
    seed=Image.frombytes('L',(w,h),bytes(accepted_holes))
    # A black O has a bright counter inside its body. Preserve a complete
    # removal silhouette even when that counter exceeds the halo limit.
    seed=ImageChops.lighter(seed,_enclosed_holes(seed))
    seed=ImageChops.multiply(seed,valid)
    near=_bounded_grow(seed,halo_width)
    ink=ImageChops.multiply(valid,near)
    if expand:
        # Grow into plausible gray anti-aliased edge only, never other pure
        # white components or neighboring dark artwork by simple dilation.
        fringe=gray.point(lambda v:255 if max(170,threshold-40)<=v<threshold else 0)
        grown=ImageChops.multiply(_bounded_grow(ink,expand),selection)
        ink=ImageChops.lighter(ink,ImageChops.multiply(grown,fringe))
    return ImageChops.multiply(ink,selection)


def refine_selection(source, selection, mask_mode='area', threshold=None, expand=1, halo_width=6):
    """Refine foreground ink within the explicit user selection; never expand beyond it."""
    if threshold is None:threshold=230 if mask_mode=='outlined_text_tight' else 128
    if source.size!=selection.size or not selection.getbbox():
        raise HTTPException(400,'Mask must match the image and contain a selection')
    if mask_mode not in MASK_MODES or not 1<=threshold<=254 or not 0<=expand<=8 or not 1<=halo_width<=16:
        raise HTTPException(400,'Invalid mask settings')
    if mask_mode=='area': return selection
    bounds=selection.getbbox()
    local_selection=selection.crop(bounds)
    gray=source.crop(bounds).convert('L')
    if mask_mode=='outlined_text_tight':
        ink=_tight_white_outline(gray,local_selection,threshold,halo_width,expand)
        if not ink.getbbox():raise HTTPException(400,'No matching foreground ink in the selection')
        result=Image.new('L',source.size);result.paste(ink,bounds[:2]);return result
    if mask_mode in ('dark_text','dark_text_tight'):
        ink=gray.point(lambda v:255 if v<=threshold else 0)
    else:
        ink=gray.point(lambda v:255 if v>=threshold else 0)
    ink=ImageChops.multiply(ink,local_selection)
    if mask_mode=='outlined_text':
        # Fill dark glyph interiors enclosed by the bright stroke. Background flood
        # fill starts outside the image; the final intersection protects the selection.
        # Discard isolated screentone dots before filling an enclosed glyph.
        ink=ImageChops.multiply(ink.filter(ImageFilter.MedianFilter(3)),local_selection)
        pad=ImageOps.expand(ink,border=1,fill=0)
        ImageDraw.floodfill(pad,(0,0),128,thresh=0)
        ink=ImageChops.multiply(pad.point(lambda v:0 if v==128 else 255).crop((1,1,gray.width+1,gray.height+1)),local_selection)
    if expand:
        grown=ImageChops.multiply(ink.filter(ImageFilter.MaxFilter(2*expand+1)),local_selection)
        if mask_mode=='dark_text_tight':
            # For dark lettering on a near-white knockout, grow only into
            # plausible anti-alias/codec fringe, not clean white background.
            # Existing dark artwork within the selection still needs review.
            fringe=gray.point(lambda v:255 if threshold < v < 245 else 0)
            ink=ImageChops.lighter(ink,ImageChops.multiply(grown,fringe))
        else:
            ink=grown
    if not ink.getbbox():raise HTTPException(400,'No matching foreground ink in the selection')
    result=Image.new('L',source.size);result.paste(ink,bounds[:2]);return result

@app.post('/edit/mask')
def edit_mask(image: UploadFile=File(...), mask: UploadFile=File(...), mask_mode: str=Form('area'), threshold: int|None=Form(None), expand: int=Form(1), halo_width: int=Form(6), authorization: str=Header(default='')):
    editor_authorize(authorization)
    source=read_editor_image(image)
    selection=read_editor_image(mask,mask=True).point(lambda x:255 if x>127 else 0)
    selected_pixels=selection.histogram()[255]
    selection=refine_selection(source,selection,mask_mode,threshold,expand,halo_width)
    b=io.BytesIO();selection.save(b,'PNG')
    return Response(b.getvalue(),media_type='image/png',headers={'X-BT-Mode':'mask','X-BT-Selected-Pixels':str(selected_pixels),'X-BT-Mask-Pixels':str(selection.histogram()[255])})

@app.post('/edit/inpaint')
def edit_inpaint(image: UploadFile=File(...), mask: UploadFile=File(...), method: str=Form('configured'), mask_mode: str=Form('area'), threshold: int|None=Form(None), expand: int=Form(1), halo_width: int=Form(6), authorization: str=Header(default='')):
    editor_authorize(authorization)
    if method not in MANUAL_INPAINTERS:raise HTTPException(400,'Unsupported inpaint method')
    source=read_editor_image(image)
    selection=read_editor_image(mask,mask=True).point(lambda x: 255 if x>127 else 0)
    selected_pixels=selection.histogram()[255]
    selection=refine_selection(source,selection,mask_mode,threshold,expand,halo_width)
    if os.getenv('BT_MODE')=='demo': raise HTTPException(503,'Manual inpaint requires real engine')
    root=Path(os.environ.get('BT_ROOT','')).resolve()
    config=Path(os.environ.get('BT_CONFIG','')).resolve()
    if not (root/'ballontranslator').is_dir() or not config.is_file(): raise HTTPException(503,'Engine not configured')
    # The explicit neural choices are for one bounded region on the CPU VPS.
    # Check checkpoint availability before invoking the upstream loader.
    if os.getenv('LX_PUBLIC_NEURAL_INPAINT')=='1' and method in ('aot','lama_large_512px'):
        name={'aot':'aot_inpainter.ckpt','lama_large_512px':'lama_large_512px.ckpt'}[method]
        if not (root/'data/models'/name).is_file():
            raise HTTPException(503,'Selected inpainting model is not installed')
        bounds=selection.getbbox()
        if not bounds or max(bounds[2]-bounds[0],bounds[3]-bounds[1])>768 or selection.histogram()[255]>180_000:
            raise HTTPException(413,'Choose a smaller inpaint region on the free CPU server')
    if not lock.acquire(blocking=False): raise HTTPException(429,'Engine busy')
    try:
        warm_engine.stop()
        with tempfile.TemporaryDirectory(prefix='bt-edit-') as tmp:
            p=Path(tmp); source.save(p/'image.png');selection.save(p/'mask.png')
            try:
                settings=json.loads(config.read_text(encoding='utf-8'))
                module=settings.setdefault('module',{})
                chosen=module.get('inpainter','opencv-tela') if method=='configured' else method
                if method!='configured':
                    module['inpainter']=method
                    # Work at practical CPU resolutions unless the trusted server already
                    # supplies a configuration for this model. Never accept GPU paths or
                    # model paths from client and never overwrite server settings.
                    defaults={'aot':{'device':'cpu','inpaint_size':1024},'lama_large_512px':{'device':'cpu','inpaint_size':512,'precision':'fp32'},'opencv-tela':{}}
                    params=module.setdefault('inpainter_params',{})
                    params[method]={**defaults[method],**params.get(method,{})}
                local_config=p/'editor-config.json'
                local_config.write_text(json.dumps(settings,ensure_ascii=False),encoding='utf-8')
                subprocess.run([os.getenv('BT_PYTHON',sys.executable),str(Path(__file__).with_name('editor_worker.py').resolve()),str(p/'image.png'),str(p/'mask.png'),str(p/'out.png'),str(local_config)],cwd=root,timeout=600,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env={**os.environ,'QT_QPA_PLATFORM':'offscreen','OMP_THREAD_LIMIT':'1'})
                with Image.open(p/'out.png') as im:
                    if im.size!=source.size:raise ValueError('Output dimensions changed')
                    clean=im.convert('RGB')
                    if os.getenv('LX_SCREENTONE_RESTORE')=='1' and chosen in ('aot','lama_large_512px'):
                        bounds=selection.getbbox()
                        if bounds:
                            x0,y0,x1,y1=bounds
                            region=(max(0,x0-60),max(0,y0-60),min(source.width,x1+60),min(source.height,y1+60))
                            if (region[2]-region[0])*(region[3]-region[1])<=350_000:
                                textured=restore_screen_tone(source.crop(region),clean.crop(region),selection.crop(region))
                                if textured is not None:clean.paste(textured,region[:2])
                    result=Image.composite(clean,source,selection)
            except (OSError,ValueError,TypeError,AttributeError,subprocess.SubprocessError):
                raise HTTPException(502,'Inpainting failed or timed out; verify selected model is installed')
            b=io.BytesIO();result.save(b,'PNG')
            return Response(b.getvalue(),media_type='image/png',headers={'X-BT-Mode':'engine','X-BT-Inpainter':chosen,'X-BT-Selected-Pixels':str(selected_pixels),'X-BT-Mask-Pixels':str(selection.histogram()[255]),'X-BT-Preserved-Pixels':str(source.width*source.height-selection.histogram()[255])})
    finally:lock.release()

def _word_ink_height(source, row, word_height):
    """Estimate the body from separate native glyphs, excluding accents/dots.

    Whole-word boxes can include the protruding Q tail or punctuation. Use
    the median of plausible tall connected ink components when safe; otherwise
    leave the OCR's approximate height unchanged.
    """
    if source is None:return word_height
    try:x,y,w,h=(int(row[k]) for k in ('left','top','width','height'))
    except (KeyError,ValueError,TypeError):return word_height
    if not (w>0 and h>0 and w*h<=100_000 and 0<=x<=source.width-w and 0<=y<=source.height-h):
        return word_height
    data=source.crop((x,y,x+w,y+h)).convert('L').tobytes()
    dark=sum(v<128 for v in data)<=len(data)/2
    remaining=bytearray(1 if (v<128 if dark else v>127) else 0 for v in data)
    sizes=[]
    for i in range(len(remaining)):
        if not remaining[i]:continue
        remaining[i]=0
        stack=[i]
        xmin=xmax=i%w;ymin=ymax=i//w;area=0
        while stack:
            j=stack.pop();u=j%w;v=j//w;area+=1
            xmin=min(xmin,u);xmax=max(xmax,u);ymin=min(ymin,v);ymax=max(ymax,v)
            for yy in range(max(0,v-1),min(h,v+2)):
                for xx in range(max(0,u-1),min(w,u+2)):
                    k=yy*w+xx
                    if remaining[k]:
                        remaining[k]=0;stack.append(k)
        gh=ymax-ymin+1;gw=xmax-xmin+1
        if gh>=.57*h and gw>=max(2,.09*h) and area>=gh*.7:sizes.append(gh)
    return float(median(sizes)) if len(sizes)>=2 else word_height

def parse_selected_tsv(tsv: str, source=None):
    """Return OCR text with line breaks, and a conservative cap-height estimate.

    Word heights containing accented letters are not cap height; punctuation at
    the ends of otherwise unaccented words is allowed. A single confident word
    of four or more letters is enough for an effect such as DIREITA!.
    """
    lines = {}
    caps = []
    letters = []
    for r in csv.DictReader(io.StringIO(tsv), delimiter='\t'):
        word = (r.get('text') or '').strip()
        if not word or r.get('level', '5') != '5':
            continue
        key = tuple(r.get(k, '') for k in ('page_num', 'block_num', 'par_num', 'line_num'))
        lines.setdefault(key, []).append(word)
        alpha = [c for c in word if c.isalpha()]
        letters.extend(alpha)
        # Only unaccented letters. A grave/circumflex stacked above a capital
        # must not be counted as the source's capital-body height.
        try:
            h, conf = float(r['height']), float(r['conf'])
        except (KeyError, TypeError, ValueError):
            continue
        if (math.isfinite(h) and 5 <= h <= 300 and conf >= 75
                and len(alpha) >= 2 and all(c.isascii() and c.isupper() for c in alpha)
                and all(not unicodedata.category(c).startswith('M') for c in word)):
            caps.append((_word_ink_height(source,r,h), len(alpha)))
    text = '\n'.join(' '.join(words) for words in lines.values())
    all_caps = bool(letters) and sum(c.isupper() for c in letters) / len(letters) >= .9
    height = float(median(h for h,_ in caps)) if all_caps and (
        len(caps) >= 2 or any(n >= 4 for _,n in caps)) else 0.0
    return text, height

@app.post('/edit/ocr')
def edit_ocr(image: UploadFile=File(...), language: str=Form('eng'), authorization: str=Header(default='')):
    editor_authorize(authorization)
    source=read_editor_image(image)
    if language not in ('eng','por','jpn','kor','chi_sim','chi_tra','vie','fra','spa','ind','tha'):
        raise HTTPException(400,'Unsupported OCR language')
    if not shutil.which('tesseract'):raise HTTPException(503,'Tesseract not installed')
    # Client sends only its selected crop; no entire page is transmitted for OCR.
    try:
        b=io.BytesIO();source.save(b,'PNG')
        r=subprocess.run(['tesseract','stdin','stdout','-l',language,'--psm','6','tsv'],input=b.getvalue(),capture_output=True,timeout=60,check=True)
        text,cap_height=parse_selected_tsv(r.stdout.decode('utf-8'),source)
        return {'text':text,'sourceCapHeight':cap_height}
    except (OSError,subprocess.SubprocessError,UnicodeError):
        raise HTTPException(502,'OCR failed; verify language pack')

@app.post('/edit/translate')
def edit_translate(text: str=Form(...), model: str=Form('Index-Translate-35B-A3B'), glossary: str=Form(''), source_lang: str=Form('auto'), authorization: str=Header(default='')):
    editor_authorize(authorization)
    if model not in ('google','Index-Translate-2B','Index-Translate-9B','Index-Translate-35B-A3B'):raise HTTPException(400,'Unsupported translation model')
    if not text.strip() or len(text)>8000 or len(glossary)>8000:raise HTTPException(400,'Invalid text/terminology')
    if source_lang not in ('auto','en','pt','ja','ko','zh-CN','zh-TW','vi','fr','es','id','th'):
        raise HTTPException(400,'Unsupported translation source language')
    if model=='google':
        if glossary.strip():raise HTTPException(400,'Google text translation does not accept glossary; select Index or clear glossary')
        root=Path(os.environ.get('BT_ROOT','')).resolve()
        if os.getenv('BT_MODE')=='demo' or not (root/'ballontranslator').is_dir():
            raise HTTPException(503,'Google translator engine not configured')
        if not lock.acquire(blocking=False):raise HTTPException(429,'Engine busy')
        try:
            warm_engine.stop()
            with tempfile.TemporaryDirectory(prefix='bt-text-') as t:
                p=Path(t);(p/'request.json').write_text(json.dumps({'text':text,'source':source_lang},ensure_ascii=False),encoding='utf-8')
                try:
                    subprocess.run([os.getenv('BT_PYTHON',sys.executable),str(Path(__file__).with_name('editor_worker.py').resolve()),'google-text',str(p/'request.json'),str(p/'result.json')],cwd=root,timeout=60,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env={**os.environ,'QT_QPA_PLATFORM':'offscreen'})
                    reply=json.loads((p/'result.json').read_text(encoding='utf-8'))
                    if isinstance(reply,dict) and 'error' in reply:
                        code=reply['error']
                        failures={
                            'engine_import':(503,'Google engine import failed; verify server installation'),
                            'http_401':(503,'Google Free access rejected by provider (401); no automatic fallback'),
                            'http_403':(503,'Google Free access rejected by provider (403); no automatic fallback'),
                            'http_429':(429,'Google Free rate limited; retry later'),
                            'timeout':(504,'Google Free request timed out; retry later'),
                            'network':(502,'Google Free connection failed; no automatic fallback'),
                            'invalid_response':(502,'Google Free returned invalid or empty translation; no automatic fallback'),
                        }
                        status,detail=failures.get(code,(502,'Google Free provider failed; no automatic fallback')) if isinstance(code,str) else (502,'Google Free provider failed; no automatic fallback')
                        logging.getLogger(__name__).warning('Google selected translation failed: %s',detail)
                        raise HTTPException(status,detail)
                    answer=reply['text']
                    if not isinstance(answer,str) or not answer.strip():raise ValueError()
                    return {'text':answer.strip(),'model':'google'}
                except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):raise HTTPException(502,'Google Free failed; no automatic fallback')
        finally:lock.release()
    # Import the pure standard-library adapter from the trusted engine
    # checkout, without starting Qt/PyTorch or accepting a user-defined path.
    import importlib.util
    relative=Path('ballontranslator/utils/lx_index_translation.py')
    candidates=(Path(__file__).resolve().parent.parent/'engine'/'source'/relative,
                Path(os.environ.get('BT_ROOT',''))/relative,
                Path(__file__).with_name('lx_index_translation.py'))
    helper=next((candidate for candidate in candidates if candidate.is_file()),None)
    if helper is None:
        raise HTTPException(503,'Index translation adapter not installed')
    try:
        spec=importlib.util.spec_from_file_location('lx_index_selected_helper',helper)
        adapter=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(adapter)
        answer=adapter.translate_selected_index(text,model,source_lang,glossary)
        return {'text':answer,'model':model}
    except (OSError,ValueError,KeyError,IndexError,TypeError,ImportError):
        raise HTTPException(502,'Index-Translate failed; no paid fallback used')
