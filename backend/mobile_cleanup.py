"""Local validation of inpaint output; fail closed when hidden art is uncertain.

Only known, strictly periodic/single-tone background samples can be copied to
repair a failed model candidate. Artwork and user-supplied pixels are never
changed outside the accepted detector mask.
"""
from PIL import Image
import numpy as np


def _box_sum(values, radius):
    # Exact integral-image sums, without quantizing low texture or rescaling.
    k = 2 * radius + 1
    padded = np.pad(values.astype(np.float64), radius)
    sums = np.pad(padded.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    return sums[k:, k:] - sums[:-k, k:] - sums[k:, :-k] + sums[:-k, :-k]


def _seam_discontinuity(source, clean, mask):
    """Catch old-glyph-shaped patches across mixed black/gray/white regions.

    Compare *local* mean values on both sides of the original mask, excluding
    original text pixels from the neighborhood estimates. Global edge mean
    alone can incorrectly approve a page with strong edges elsewhere.
    """
    if np.count_nonzero(mask) < 600:
        return False
    known = ~mask
    for radius in (3, 7):
        area = (2 * radius + 1) ** 2
        n = _box_sum(mask, radius)
        o = _box_sum(known, radius)
        valid = (n >= area*.25) & (o >= area*.25)
        if np.count_nonzero(valid) < 100:
            continue
        inside = _box_sum(clean*mask, radius)/np.maximum(n, 1)
        outside = _box_sum(source*known, radius)/np.maximum(o, 1)
        mismatch = np.abs(inside-outside)[valid]
        if np.mean(mismatch > 50) >= .28 and np.mean(mismatch > 65) >= .17:
            return True
    return False


def _lost_local_texture(source, clean, mask):
    """Reject systematic local collapse of screentone, not just global blur."""
    # Only compare neighboring edges entirely within the two regions, not
    # original text/white halo pixels or the compositing seam.
    known = ~mask
    for axis in (0, 1):
        a = (slice(1, None), slice(None)) if axis == 0 else (slice(None), slice(1, None))
        b = (slice(None, -1), slice(None)) if axis == 0 else (slice(None), slice(None, -1))
        outer = known[a] & known[b]
        inner = mask[a] & mask[b]
        edge_source = np.abs(source[a] - source[b]) * outer
        edge_clean = np.abs(clean[a] - clean[b]) * inner
        outer_num = _box_sum(outer, 8)
        inner_num = _box_sum(inner, 8)
        outer_mean = _box_sum(edge_source, 8) / np.maximum(outer_num, 1)
        inner_mean = _box_sum(edge_clean, 8) / np.maximum(inner_num, 1)
        samples = (outer_num >= 55) & (inner_num >= 55) & (outer_mean >= 23)
        if np.count_nonzero(samples) < 100:
            continue
        if np.mean((inner_mean[samples] < .35*outer_mean[samples])) >= .45:
            return True
    return False


def unsafe_cleanup(source, clean, mask):
    src = np.asarray(source.convert('L'), dtype=np.float32)
    dst = np.asarray(clean.convert('L'), dtype=np.float32)
    selected = np.asarray(mask) > 127
    if not np.any(selected):
        return False
    if selected.size > 1_000_000:
        # Avoid allocating several analysis buffers for huge detector errors.
        return True
    return _seam_discontinuity(src, dst, selected) or _lost_local_texture(src, dst, selected)


def periodic_repair(source, mask):
    """Copy proven local background phase samples, never invent new line art.

    A candidate is eligible only if virtually every observed surrounding
    pixel agrees with a low-period repeated pattern and each phase has at
    least six samples. Mixed line art, gradients, and unseen/ambiguous phase
    return None. The selected image area must remain small enough on CPU.
    """
    rgb = np.asarray(source.convert('RGB'), dtype=np.int16)
    selected = np.asarray(mask) > 127
    known = ~selected
    if not selected.any() or known.sum() < 120 or rgb.shape[0]*rgb.shape[1] > 500_000:
        return None
    sample = rgb[known]
    med = np.median(sample, axis=0)
    # A truly uniform balloon may need no inpainting model.
    if np.max(np.abs(sample-med)) <= 10:
        out = rgb.copy()
        out[selected] = np.rint(med).astype(np.int16)
        return Image.fromarray(out.astype(np.uint8))
    # Repeating screen-tone only, not colored manhwa textures and gradients.
    if np.percentile(np.ptp(sample, axis=1), 99) > 12:
        return None
    tone = rgb.mean(axis=2)
    if np.std(tone[known]) < 12:
        return None

    periods = []
    for axis in (0, 1):
        valid_periods = []
        for shift in range(1, min(12, rgb.shape[axis]//3)+1):
            a = (slice(shift, None),slice(None)) if axis == 0 else (slice(None),slice(shift,None))
            b = (slice(None,-shift),slice(None)) if axis == 0 else (slice(None),slice(None,-shift))
            both = known[a] & known[b]
            if both.sum() < 120:
                continue
            err = np.abs(tone[a]-tone[b])[both]
            if np.mean(err) <= 6 and np.percentile(err, 95) <= 15:
                valid_periods.append(shift)
        if not valid_periods:
            return None
        periods.append(valid_periods[0])
    ph,pw=periods
    if ph==pw==1:
        return None
    # Estimate each exact pixel phase from trusted samples. A high-confidence
    # periodicity test is not a license to bridge across an artwork boundary.
    yy,xx=np.indices(selected.shape)
    out=rgb.copy()
    for y in range(ph):
        for x in range(pw):
            phase=(yy%ph==y)&(xx%pw==x)
            colors=rgb[phase&known]
            if len(colors)<6:
                return None
            color=np.median(colors,axis=0)
            err=np.max(np.abs(colors-color),axis=1)
            if np.percentile(err,95)>15 or np.max(err)>35:
                return None
            out[phase&selected]=np.rint(color).astype(np.int16)
    return Image.fromarray(out.astype(np.uint8))


def restore_screen_tone(source, clean, mask):
    """Recover a *verified* native screen carrier in blurred gray interiors.

    This supplements the neural model's low-frequency structure. It never
    reconstructs unseen lines, repositions shapes, or changes colored art.
    The sinusoidal carrier is fit from unaffected original pixels only;
    independent held-out pixels must confirm phase and amplitude. It is
    deliberately conservative when the candidate already retains texture.
    """
    rgb=np.asarray(source.convert('RGB'),dtype=np.float32)
    dst=np.asarray(clean.convert('RGB'),dtype=np.float32)
    selected=np.asarray(mask)>127
    if selected.size>350_000 or selected.sum()<400 or (~selected).sum()<1600:
        return None
    if np.percentile(np.ptp(rgb[~selected],axis=1),99)>12:
        return None
    h,w=selected.shape
    Y,X=np.indices(selected.shape)
    gray=rgb.mean(2)
    outgray=dst.mean(2)
    known=~selected
    n=_box_sum(known,3)
    base=_box_sum(gray*known,3)/np.maximum(n,1)
    gy,gx=np.gradient(base)
    flat=known&(n==49)&(np.hypot(gx,gy)<5)&(base>35)&(base<220)
    residual=gray-base
    if flat.sum()<800 or np.std(residual[flat])<18:
        return None
    spectrum=np.abs(np.fft.rfft2(residual*flat))
    fy=np.fft.fftfreq(h)[:,None];fx=np.fft.rfftfreq(w)[None,:]
    spectrum[((fx*fx+fy*fy)<.10**2)|((fx*fx+fy*fy)>.60**2)]=0
    # Bounded coordinate refinement estimates sub-bin frequency to avoid
    # texture phase drifting across a long glyph selection.
    ys=Y[flat];xs=X[flat];rr=residual[flat]
    stride=max(1,len(rr)//8000)
    ys,xs,rr=ys[::stride],xs[::stride],rr[::stride]
    peaks=[]
    for _ in range(4):
        iy,ix=np.unravel_index(np.argmax(spectrum),spectrum.shape)
        if not spectrum[iy,ix]:break
        cx,cy=float(fx[0,ix]),float(fy[iy,0])
        for shrink in (1.,.35,.12):
            candidates=[(cx+dx*shrink/w,cy+dy*shrink/h) for dx in (-.5,0,.5) for dy in (-.5,0,.5)]
            def energy(p):
                phase=2*np.pi*(p[0]*xs+p[1]*ys)
                return np.dot(rr,np.sin(phase))**2+np.dot(rr,np.cos(phase))**2
            cx,cy=max(candidates,key=energy)
        peaks.append((cx,cy))
        spectrum[((fx-cx)**2+(fy-cy)**2)<.035**2]=0
    if not peaks:return None
    def design(x,y):
        return np.stack([fn(2*np.pi*(fx*x+fy*y)) for fx,fy in peaks for fn in (np.sin,np.cos)],axis=-1)
    feature=design(X[selected],Y[selected])
    n2=_box_sum(np.ones_like(selected),3)
    dstbase=_box_sum(outgray,3)/np.maximum(n2,1)
    dstres=outgray-dstbase
    dstvar=np.sqrt(np.maximum(_box_sum(dstres*dstres,3)/np.maximum(n2,1),0))
    gdy,gdx=np.gradient(dstbase)
    weights=np.zeros(selected.sum(),dtype=float)
    prediction=np.zeros_like(weights)
    amount=np.zeros_like(weights)
    for band in range(48,216,24):
        valid=flat&(np.abs(base-band)<14)
        if valid.sum()<250:continue
        train=valid&((X+Y)%3!=0);test=valid&~train
        if test.sum()<60:continue
        A=design(X[train],Y[train]);B=design(X[test],Y[test])
        coef=np.linalg.lstsq(A,residual[train],rcond=None)[0]
        r=residual[test];err=np.mean((r-B@coef)**2)
        power=np.mean(r*r)
        if power<250 or 1-err/max(power,1)<.60:continue
        delta=np.abs(dstbase[selected]-band)
        weight=np.exp(-(delta/13)**2)*(delta<24)
        weights+=weight
        prediction+=(feature@coef)*weight
        amount+=np.sqrt(power)*weight
    eligible=(weights>.4)&(np.hypot(gdx,gdy)[selected]<6)
    estimate=prediction/np.maximum(weights,1e-6)
    expected_amp=amount/np.maximum(weights,1e-6)
    # Retain model strokes or already-sharp texture. Correct a clearly
    # under-textured, near-flat interior rather than imposing dots everywhere.
    eligible &= dstvar[selected] < .55*expected_amp
    if eligible.sum()<150:return None
    linear=np.clip(dstbase[selected]+estimate,0,255)
    pixels=dst[selected].copy()
    pixels[eligible]=linear[eligible,None]
    result=dst.copy();result[selected]=pixels
    return Image.fromarray(np.rint(np.clip(result,0,255)).astype(np.uint8))
