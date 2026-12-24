"""Internal, per-job native stage reporting. Client cannot choose a path."""
from contextvars import ContextVar
from pathlib import Path
import json
import os

progress_path=ContextVar('lx_progress_path',default=None)
STAGES={'starting','detect','ocr','translate','inpaint','refine','render'}
def write_progress(stage):
    path=progress_path.get()
    if path and stage in STAGES:
        try:
            p=Path(path);tmp=p.with_suffix('.writing')
            tmp.write_text(json.dumps({'stage':stage}),encoding='utf-8')
            os.replace(tmp,p)
        except OSError:
            pass
