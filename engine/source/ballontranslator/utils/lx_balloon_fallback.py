"""Conservative page-level Latin OCR rescue for missed light speech bubbles."""
import csv
import io
import unicodedata
import shutil
import subprocess
from statistics import median

import numpy as np
from PIL import Image, ImageFilter


def _valid_white_line(gray, rgb, bounds, pad):
    x0,y0,x1,y1=bounds
    h,w=gray.shape
    a,b,c,d=max(0,x0-pad),max(0,y0-pad),min(w,x1+pad),min(h,y1+pad)
    if a==x0 or b==y0 or c==x1 or d==y1:return False
    crop=gray[b:d,a:c]
    if crop.size==0 or np.mean(crop>=226)<.48:return False
    # White margin ring must be genuinely blank, not texture/hair/sign art.
    ring=np.ones(crop.shape,dtype=bool)
    ring[y0-b:y1-b,x0-a:x1-a]=False
    values=crop[ring]; colors=rgb[b:d,a:c][ring]
    return (values.size>100 and np.mean(values>=227)>.93 and
            np.percentile(np.ptp(colors.astype(np.int16),axis=1),95)<18)


def detect_light_balloon_lines(img, tsv):
    rgb=np.asarray(img)
    if rgb.ndim==2:rgb=np.repeat(rgb[:,:,None],3,axis=2)
    gray=np.asarray(Image.fromarray(rgb).convert('L'))
    height,width=gray.shape
    groups={}
    for r in csv.DictReader(io.StringIO(tsv),delimiter='\t'):
        text=r.get('text','').strip()
        try:
            if int(r['level'])!=5 or float(r['conf'])<78 or not text:continue
            x,y,w,h=(int(r[k]) for k in ('left','top','width','height'))
            if not (w>2 and h>=9 and h<=300 and 0<=x<x+w<=width and 0<=y<y+h<=height):continue
            letters=[c for c in text if c.isalpha()]
            if not letters or any(not ('LATIN' in unicodedata.name(c,'')) for c in letters):continue
            key=tuple(r[k] for k in ('block_num','par_num','line_num'))
            groups.setdefault(key,[]).append((x,y,x+w,y+h,text,float(r['conf'])))
        except (ValueError,KeyError,TypeError):continue
    lines=[]
    for g in groups.values():
        words=sorted(g,key=lambda x:x[0])
        phrase=' '.join(v[4] for v in words)
        letters=[c for c in phrase if c.isalpha()]
        if len(letters)<3 and (len(letters)<2 or min(v[5] for v in words)<90):continue
        box=(min(v[0] for v in words),min(v[1] for v in words),max(v[2] for v in words),max(v[3] for v in words))
        cap=median(v[3]-v[1] for v in words)
        # Use a very small margin to avoid claiming adjacent text or art.
        pad=max(3,min(8,round(cap*.10)))
        if not _valid_white_line(gray,rgb,box,pad):continue
        lines.append((box,phrase,cap,words))
        if len(lines)>=36:break
    # Merge adjacent lines only when their centers/width and gap are consistent.
    lines.sort(key=lambda x:(x[0][1],x[0][0]))
    merged=[]
    for line in lines:
        b,text,cap,words=line
        candidate=None
        for g in reversed(merged):
            prev=g[-1][0]; prior=g[-1][2]
            overlap=max(0,min(prev[2],b[2])-max(prev[0],b[0]))
            gappy=b[1]-prev[3]
            if 0<=gappy<=max(cap,prior)*.8 and overlap>=.35*min(prev[2]-prev[0],b[2]-b[0]):
                candidate=g;break
        if candidate is not None:candidate.append(line)
        else:merged.append([line])
    result=[];mask=np.zeros(gray.shape,dtype=np.uint8)
    for g in merged[:25]:
        boxes=[l[0] for l in g]
        cap=median(l[2] for l in g)
        # modest layout margin, not a fill rectangle; keep original glyphs
        # and render restored regions only through their actual mask.
        pad=max(3,min(10,round(cap*.15)))
        frame=[max(0,min(b[0] for b in boxes)-pad),max(0,min(b[1] for b in boxes)-pad),
               min(width,max(b[2] for b in boxes)+pad),min(height,max(b[3] for b in boxes)+pad)]
        # Prevent any merge across an intervening dark edge.
        if not _valid_white_line(gray,rgb,(frame[0]+pad,frame[1]+pad,frame[2]-pad,frame[3]-pad),min(pad,5)):
            continue
        for line in g:
            for x,y,x2,y2,*_ in line[3]:
                a,b,c,d=max(0,x-2),max(0,y-2),min(width,x2+2),min(height,y2+2)
                crop=gray[b:d,a:c]
                core=Image.fromarray(np.uint8(crop<190)*255)
                grow=np.asarray(core.filter(ImageFilter.MaxFilter(3)))>0
                precise=(grow&(crop<250))|(crop<190)
                mask[b:d,a:c]=np.maximum(mask[b:d,a:c],np.uint8(precise)*255)
        texts=[l[1] for l in g]
        letters=[c for t in texts for c in t if c.isalpha()]
        result.append({'xyxy':frame,'lines':[[[a,b],[c,b],[c,d],[a,d]] for a,b,c,d in boxes],
                       'text':texts,'cap':float(cap),'all_caps':bool(letters) and sum(c.isupper() for c in letters)/len(letters)>.9})
    return result,mask


def rescue_light_balloons(img,lang):
    if img is None or img.shape[0]*img.shape[1]>6_000_000 or not shutil.which('tesseract'):
        return [],None
    try:
        # Tesseract is read-only here; it cannot modify the page or model.
        gray=Image.fromarray(img[:,:,::-1] if img.ndim==3 else img).convert('L')
        b=io.BytesIO();gray.save(b,'PNG')
        result=subprocess.run(['tesseract','stdin','stdout','-l',lang,'--psm','11','tsv'],input=b.getvalue(),
                              capture_output=True,check=True,timeout=40)
        return detect_light_balloon_lines(img[:,:,::-1] if img.ndim==3 else img,
                                          result.stdout.decode('utf-8',errors='replace'))
    except (OSError,ValueError,subprocess.SubprocessError):
        return [],None
