"""Lightweight Tesseract text and original glyph-height extraction."""
import csv
import io
from statistics import median


def parse_tesseract_tsv(tsv: str):
    """Return recognized text, median capital height (2x OCR crop), and case."""
    rows=csv.DictReader(io.StringIO(tsv), delimiter='\t')
    lines={}
    for r in rows:
        word=r.get('text','').strip()
        if not word or not any(c.isalnum() for c in word):
            continue
        score=float(r['conf'])
        if score < 0:
            continue
        key=(r['block_num'],r['par_num'],r['line_num'])
        lines.setdefault(key,[]).append((word,score,float(r["height"])/2))
    # Isolated tiny, low-confidence fragments at the edge of a crop
    # are likely border artifacts. Keep other words in their line order.
    words=[]; scores=[]; cap_heights=[]
    for line in lines.values():
        if len(line) <= 3 and max(score for _,score,_ in line) < 60:
            continue
        words.extend(word for word,_,_ in line)
        scores.extend(score for _,score,_ in line)
        # Measure actual drawn capital glyphs, not bubble or line height.
        cap_heights.extend(h for word,score,h in line
                           if score >= 75 and word.isalpha() and word.isupper()
                           and len(word) >= 2 and h >= 5)
    if not scores or sum(scores)/len(scores) < 70:
        return '', 0.0, False
    text = ' '.join(words)
    letters = [c for c in text if c.isalpha()]
    all_caps = bool(letters) and sum(c.isupper() for c in letters) / len(letters) >= .9
    cap_height = float(median(cap_heights)) if len(cap_heights) >= 2 else 0.0
    return text, cap_height, all_caps
