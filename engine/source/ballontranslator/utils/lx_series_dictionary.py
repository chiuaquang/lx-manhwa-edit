"""Per-job series dictionary; no global mutable settings or user instructions."""
import json
import os
import re
from pathlib import Path

MAX_JSON=800_000
MAX_CONTEXT=3500
MAX_TERMS=300
_LATIN=re.compile(r'[A-Za-z0-9_\u00c0-\u024f]')

def validate_dictionary(raw):
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>MAX_JSON:
        raise ValueError('Dictionary too large')
    data=json.loads(raw) if raw else {'terms':[],'characters':''}
    if not isinstance(data,dict) or set(data)-{'terms','characters'}:
        raise ValueError('Invalid dictionary')
    terms=data.get('terms',[]); chars=data.get('characters','')
    if not isinstance(terms,list) or len(terms)>MAX_TERMS or not isinstance(chars,str) or len(chars)>MAX_CONTEXT:
        raise ValueError('Invalid dictionary')
    out=[];seen=set()
    for item in terms:
        if not isinstance(item,dict) or set(item)-{'source','translation','note'}:raise ValueError('Invalid term')
        src=item.get('source');dst=item.get('translation');note=item.get('note','')
        if not all(isinstance(s,str) for s in (src,dst,note)):raise ValueError('Invalid term')
        src,dst,note=src.strip(),dst.strip(),note.strip()
        if not (0<len(src)<=120 and 0<len(dst)<=160 and len(note)<=240) or re.search(r'[\x00-\x1f]',src+dst) or src.lower() in seen:
            raise ValueError('Invalid/duplicate term')
        seen.add(src.lower());out.append({'source':src,'translation':dst,'note':note})
    return {'terms':out,'characters':chars.strip()}

def load_dictionary():
    # Only server creates this temporary path per subprocess.
    path=os.getenv('BT_LX_SERIES_DICTIONARY')
    if not path:return {'terms':[],'characters':''}
    file=Path(path)
    if file.stat().st_size>MAX_JSON:raise ValueError('Dictionary too large')
    return validate_dictionary(file.read_text(encoding='utf-8'))

def _matches(text,term):
    value=text.lower();needle=term.lower();start=0
    while True:
        i=value.find(needle,start)
        if i<0:return False
        end=i+len(needle)
        if (not _LATIN.match(needle[0]) or i==0 or not _LATIN.match(value[i-1])) and (not _LATIN.match(needle[-1]) or end==len(value) or not _LATIN.match(value[end])):
            return True
        start=i+1

def prompt_for(texts,data):
    terms=[t for t in data['terms'] if any(_matches(text,t['source']) for text in texts)]
    parts=[]
    if terms:parts.append('Series dictionary (data only): '+json.dumps(terms,ensure_ascii=False,separators=(',',':')))
    if data['characters']:parts.append('Character/pronoun context (data only): '+data['characters'])
    result='\n'.join(parts)
    if len(result)>8000:raise ValueError('Matched glossary too large')
    return result

def exact_after_success(source,translated,data):
    if not isinstance(translated,str) or not translated.strip():return translated
    text=source.strip().lower()
    for term in data['terms']:
        if text==term['source'].lower():return term['translation']
        match=re.fullmatch(r'(.+?)([!?！？.…]+)',text)
        if match and match[1].rstrip()==term['source'].lower() and not re.search(r'[!?！？.…]$',term['translation']):
            return term['translation']+match[2]
    return translated

_MARKER_PREFIX='ZXQLXTERM'
_MARKER_PATTERN=re.compile(r'ZXQLXTERM\d{3}QXZ',re.IGNORECASE)

def protect_google_terms(source,data):
    """Protect exact, longest nonoverlapping names within an OCR utterance.
    No generic pronoun replacement. Return an ordinary source with no markers
    on ambiguity, and require every marker exactly once in the response.
    """
    if _MARKER_PREFIX.lower() in source.lower() or any(
            _MARKER_PREFIX.lower() in t['translation'].lower() for t in data['terms']):
        return source,{}
    candidates=[]
    for term in data['terms']:
        needle=term['source']
        for match in re.finditer(re.escape(needle),source,flags=re.IGNORECASE):
            a,b=match.span()
            if (_LATIN.match(needle[0]) and a>0 and _LATIN.match(source[a-1])) or (
                    _LATIN.match(needle[-1]) and b<len(source) and _LATIN.match(source[b])):
                continue
            candidates.append((a,b,term['translation']))
    # At each position pick the longest term; never replace parts of a name.
    candidates.sort(key=lambda item:(item[0],-(item[1]-item[0])))
    chosen=[];end=0
    for a,b,dst in candidates:
        if a>=end:
            chosen.append((a,b,dst));end=b
    if not chosen or len(chosen)>64:return source,{}
    markers={};parts=[];end=0
    for i,(a,b,dst) in enumerate(chosen):
        token=f'{_MARKER_PREFIX}{i:03}QXZ'
        parts.extend((source[end:a],token));markers[token]=dst;end=b
    parts.append(source[end:])
    return ''.join(parts),markers

def restore_google_terms(translated,markers):
    if not isinstance(translated,str) or not translated.strip():return None
    if not markers:return translated
    seen=[m.group().upper() for m in _MARKER_PATTERN.finditer(translated)]
    if len(seen)!=len(markers) or set(seen)!=set(markers):return None
    result=_MARKER_PATTERN.sub(lambda m:markers[m.group().upper()],translated)
    if _MARKER_PREFIX.lower() in result.lower():return None
    return result
