"""Run the existing BallonsTranslator inpaint module in its own engine environment."""
import sys, json, os, math
from pathlib import Path
# Launching this file by absolute path makes sys.path[0] backend/, not cwd.
# Both editor jobs run with a trusted engine cwd chosen by the server.
if __name__ == '__main__':
    sys.path.insert(0, str(Path.cwd()))

def native_crop_bounds(bounds, width, height, model_limit=None):
    """Use sufficient surrounding context without needless model resizing.

    For selections that fit the configured neural input, shrink *context*
    rather than source pixels, preserving the original screentone resolution.
    Wide selections that cannot fit plus a 24px margin keep the existing
    context/downscale behavior; operators may configure a larger model size.
    """
    x0,y0,x1,y1=bounds
    extent=max(x1-x0,y1-y0)
    pad=max(48,min(256,extent//2))
    if isinstance(model_limit,int) and model_limit >= extent + 48:
        # LaMa pads a short ROI to a square by *reflection*, which can
        # introduce false repetitions and shift diagonal line art. Use actual
        # image context in that square instead, retaining native resolution.
        # For small/near-square marks keep the former inexpensive crop.
        if extent>=96 and max(x1-x0,y1-y0)>=2*min(x1-x0,y1-y0):
            side=min(model_limit,max(256,64*math.ceil((extent+96)/64)))
            sw,sh=min(width,side),min(height,side)
            left=max(0,min(width-sw,(x0+x1-sw)//2))
            top=max(0,min(height-sh,(y0+y1-sh)//2))
            return left,top,left+sw,top+sh
        pad=min(pad,(model_limit-extent)//2)
    return max(0,x0-pad),max(0,y0-pad),min(width,x1+pad),min(height,y1+pad)


def main():
    import cv2
    import numpy as np
    image, maskfile, output, settings = map(Path, sys.argv[1:])
    from ballontranslator.modules.inpaint.inpaint_default import OpenCVInpainter, LamaLarge, LamaInpainterMPE, AOTInpainter, PatchmatchInpainter
    config = json.loads(settings.read_text())['module']
    name = config.get('inpainter', 'opencv-tela')
    modules = {'opencv-tela': OpenCVInpainter, 'lama_large_512px': LamaLarge, 'lama_mpe': LamaInpainterMPE, 'aot': AOTInpainter, 'patchmatch': PatchmatchInpainter}
    if name not in modules:
        raise ValueError('Unsupported manual inpaint module')
    inpainter = modules[name]()
    # Use configured settings only from the trusted server, never from client.
    params = config.get('inpainter_params', {}).get(name, {})
    for key in ('device','inpaint_size','precision'):
        if key in params and key in inpainter.params:
            value = params[key]
            if isinstance(value, dict): value = value.get('value')
            if value is not None:
                inpainter.params[key]['value'] = value
                setattr(inpainter, key, value)
    source = cv2.imread(str(image), cv2.IMREAD_COLOR)
    mask = cv2.imread(str(maskfile), cv2.IMREAD_GRAYSCALE)
    if source is None or mask is None or source.shape[:2] != mask.shape:
        raise ValueError('Mask dimensions mismatch')
    mask = (mask > 127).astype(np.uint8) * 255
    ys, xs = np.where(mask > 0)
    if not len(xs): raise ValueError('Mask empty')
    x0, y0, x1, y1 = int(xs.min()),int(ys.min()),int(xs.max())+1,int(ys.max())+1
    x0,y0,x1,y1=native_crop_bounds((x0,y0,x1,y1),source.shape[1],source.shape[0],
                                    getattr(inpainter,'inpaint_size',None))
    canvas = source.copy()
    crop = source[y0:y1,x0:x1].copy()
    selection = mask[y0:y1,x0:x1]
    out = inpainter.inpaint(crop,selection.copy())
    if out.shape != crop.shape: raise ValueError('Output dimensions changed')
    # Explicitly preserve every pixel outside the user selection.
    canvas[y0:y1,x0:x1][selection>0] = out[selection>0]
    if not cv2.imwrite(str(output),canvas): raise RuntimeError('Failed to save result')
    print(name)

def google_text():
    # Keep upstream provider errors distinct; never expose request text,
    # credentials, or response bodies to callers/diagnostic output.
    output = Path(sys.argv[3])
    try:
        from ballontranslator.modules.translators.trans_google import GoogleTranslateProviderPython, ProviderError
    except ImportError:
        output.write_text(json.dumps({'error':'engine_import'}),encoding='utf-8')
        return
    req=json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))
    try:
        provider=GoogleTranslateProviderPython(timeout=20)
        # Observe only the HTTP status from the existing upstream provider; its
        # legacy translate() intentionally suppresses failures. Never log its
        # request arguments, body, headers, or upstream error text.
        failure=[None]
        session=getattr(provider,'requests_session',None)
        if session is not None:
            request=session.request
            def observed_request(*args,**kwargs):
                try:
                    response=request(*args,**kwargs)
                    status=getattr(response,'status_code',0)
                    if isinstance(status,int) and status>=400:
                        failure[0]=f'http_{status}'
                    return response
                except Exception as exc:
                    failure[0]='timeout' if 'Timeout' in type(exc).__name__ else 'network'
                    raise
            session.request=observed_request
        reply=provider.translate([req['text']],'vi',req['source'])
        result=reply.get('translations',[])
        if len(result)!=1 or not isinstance(result[0],str) or not result[0].strip():
            output.write_text(json.dumps({'error':failure[0] or 'invalid_response'}),encoding='utf-8')
            return
    except ProviderError as exc:
        output.write_text(json.dumps({'error':getattr(exc,'code','provider_error')}),encoding='utf-8')
        return
    except (ValueError,TypeError,KeyError):
        output.write_text(json.dumps({'error':'invalid_response'}),encoding='utf-8')
        return
    output.write_text(json.dumps({'text':result[0]},ensure_ascii=False),encoding='utf-8')

if __name__ == '__main__':
    if len(sys.argv)==4 and sys.argv[1]=='google-text':google_text()
    else:main()
