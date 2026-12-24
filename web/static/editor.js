import {loadImportedFonts,selectedFont,supportsText} from "./fonts.js?v=20261224-3";
/** Native-pixel comic editor. All image operations use the selected pixel mask. */
const FONT_OPTIONS = ['Patrick Hand', 'Bangers', 'Nunito', 'Arial', 'sans-serif'];
const CUSTOM_FONT_LABELS = new Map();
let customFontCount=0;
const IMPORTED_RECORDS=new Map();
async function registerLibraryFonts(){
 if(typeof document==='undefined')return 'Patrick Hand';
 try{const records=await loadImportedFonts();for(const record of records){if(record.registrationError)continue;if(!FONT_OPTIONS.includes(record.family))FONT_OPTIONS.push(record.family);CUSTOM_FONT_LABELS.set(record.family,record.name);IMPORTED_RECORDS.set(record.family,record);}
 const selected=await selectedFont();if(selected?.id==='nunito-black-italic')return 'Nunito';return selected&&FONT_OPTIONS.includes(selected.family)?selected.family:'Patrick Hand';
 }catch(_){return 'Patrick Hand'}
}

const MODE_OPTIONS = [
  ['area','Toàn bộ vùng chọn'], ['dark_text','Chữ tối trên nền sáng'],
  ['dark_text_tight','Chữ tối · viền sát'], ['light_text','Chữ sáng trên nền tối'],
  ['outlined_text','Chữ có viền trắng'], ['outlined_text_tight','Viền trắng sát chữ']
];
const METHOD_OPTIONS = [
  ['configured','Theo máy chủ'], ['opencv-tela','OpenCV · nền đơn sắc'],
  ['aot','AOT · nền phức tạp'], ['lama_large_512px','LaMa Large · nét nền']
];
const clamp = (v,lo,hi) => Math.max(lo,Math.min(hi,v));
const finite = (v,d) => Number.isFinite(Number(v)) ? Number(v) : d;
const rgb = (v,d) => Array.isArray(v) && v.length >= 3 ? v.slice(0,3).map(x=>Math.round(clamp(finite(x,0),0,255))) : [...d];
const color = v => `rgb(${v.join(',')})`;
const hex = v=> '#'+v.map(n=>n.toString(16).padStart(2,'0')).join('');
const parseHex = v=> [1,3,5].map(i=>parseInt(v.slice(i,i+2),16));
const copy = x=> JSON.parse(JSON.stringify(x));
const eq = (a,b)=>JSON.stringify(a)===JSON.stringify(b);
const pixels = (w,h)=>w*h;
const areaTool = tool => ['rect','brush','restore-rect','restore-brush'].includes(tool);
const brushTool = tool => ['brush','restore-brush'].includes(tool);
const restoreTool = tool => ['restore-rect','restore-brush'].includes(tool);

/** Normalize server editing metadata without allowing malformed geometry. */
export function normalizeBlock(value, width, height, index=0) {
  const b = value && typeof value==='object' ? value : {};
  const x=clamp(finite(b.x,0),0,Math.max(0,width-1));
  const y=clamp(finite(b.y,0),0,Math.max(0,height-1));
  return {
    ...b, id:String(b.id??index), x,y,
    w:clamp(finite(b.w,100),1,width-x), h:clamp(finite(b.h,60),1,height-y),
    source: typeof b.source==='string'?b.source:'', text: typeof b.text==='string'?b.text:'',
    font: FONT_OPTIONS.includes(b.font)?b.font:'Patrick Hand',
    size:clamp(finite(b.size,24),6,300), color:rgb(b.color,[0,0,0]),
    stroke:rgb(b.stroke,[255,255,255]), strokeWidth:clamp(finite(b.strokeWidth,0),0,20),
    angle:clamp(finite(b.angle,0),-180,180), bold:!!b.bold, italic:!!b.italic,
    underline:!!b.underline, alignment:[0,1,2].includes(Number(b.alignment))?Number(b.alignment):1,
    lineSpacing:clamp(finite(b.lineSpacing,1.12),1,2.5),
    letterSpacing:0, opacity:clamp(finite(b.opacity,1),0,1)
  };
}
function fontSpec(b,size) {
  const rec=IMPORTED_RECORDS.get(b.font);const family = FONT_OPTIONS.includes(b.font)&&(!rec||supportsText(rec,b.text))?b.font:'Patrick Hand';
  return `${b.italic?'italic ':''}${b.bold?'700 ':''}${size}px "${family}", Arial, sans-serif`;
}
function glyphMetrics(ctx,text,size) {
  const m=ctx.measureText(text||' ');
  // Canvas actual ink bounds include the Vietnamese accent extrema.
  const left=finite(m.actualBoundingBoxLeft,0);
  const right=finite(m.actualBoundingBoxRight,m.width);
  const asc=Math.max(0,finite(m.actualBoundingBoxAscent,size*.8));
  const desc=Math.max(0,finite(m.actualBoundingBoxDescent,size*.2));
  return {width: Math.max(finite(m.width,0),left+right),left,right,asc,desc};
}
const graphemes = text => typeof Intl.Segmenter==='function'
  ? [...new Intl.Segmenter('vi',{granularity:'grapheme'}).segment(text)].map(x=>x.segment)
  : Array.from(text.normalize('NFC'));
function wrapText(ctx,text,maxWidth,size) {
  const lines=[];
  for (const paragraph of text.normalize('NFC').split('\n')) {
    if (!paragraph.trim()) {lines.push('');continue;}
    let line='';
    for (const word of paragraph.trim().split(/\s+/u)) {
      const attempt=line?line+' '+word:word;
      if (glyphMetrics(ctx,attempt,size).width<=maxWidth) {line=attempt;continue;}
      if(line)lines.push(line);
      line='';
      if(glyphMetrics(ctx,word,size).width<=maxWidth){line=word;continue;}
      // Split an exceptionally long token only at complete grapheme boundaries.
      for(const g of graphemes(word)){
        if(glyphMetrics(ctx,g,size).width>maxWidth)return null;
        if(line&&glyphMetrics(ctx,line+g,size).width>maxWidth){lines.push(line);line=g;}
        else line+=g;
      }
    }
    lines.push(line);
  }
  return lines;
}
/** Native text measurement; shrink uniformly, never squeeze width or clip accents. */
export function fitText(ctx,block) {
  if (!block.text.trim()) return {lines:[],size:block.size,stroke:0,height:0};
  const padding=Math.max(1,Math.min(4,Math.floor(Math.min(block.w,block.h)/16)));
  const minSize=Math.min(6,block.size);
  for(let s=Math.floor(block.size);s>=minSize;s--){
    ctx.font=fontSpec(block,s);
    ctx.textBaseline='alphabetic';
    const stroke=Math.min(block.strokeWidth, Math.max(0,s*.25));
    const maxWidth=block.w-2*(padding+stroke);
    if(maxWidth<=0)continue;
    const lines=wrapText(ctx,block.text,maxWidth,s);
    if(!lines||lines.length>150)continue;
    const metrics=lines.map(t=>glyphMetrics(ctx,t,s));
    // Measure accent ascent/descent per line. Leave enough inter-line gap
    // even when a line has no descender, and account for outline radius.
    const gap=Math.max(1,s*(block.lineSpacing-1),stroke);
    const heights=metrics.map(m=>Math.max(s*.63,m.asc+m.desc)+2*stroke);
    const height=heights.reduce((a,b)=>a+b,0)+gap*Math.max(0,lines.length-1);
    if(height+2*padding>block.h)continue;
    let y=(block.h-height)/2;
    return {size:s,stroke,height,lines:lines.map((text,i)=>{
      const m=metrics[i], visualWidth=m.left+m.right;
      const inkLeft=block.alignment===0?padding+stroke:
          block.alignment===2?block.w-padding-stroke-visualWidth:
          (block.w-visualWidth)/2;
      const result={text,x:inkLeft+m.left,
        y:y+stroke+m.asc+Math.max(0,heights[i]-2*stroke-m.asc-m.desc)/2};
      y+=heights[i]+gap;return result;
    })};
  }
  return null;
}
function drawBlock(ctx,b) {
  if(!b.text.trim())return true;
  ctx.save();
  const layout=fitText(ctx,b);
  if(!layout){ctx.restore();return false;}
  ctx.translate(b.x+b.w/2,b.y+b.h/2);
  ctx.rotate(b.angle*Math.PI/180);
  ctx.translate(-b.w/2,-b.h/2);
  ctx.font=fontSpec(b,layout.size);
  ctx.textBaseline='alphabetic';ctx.textAlign='left';
  ctx.globalAlpha=b.opacity;
  ctx.lineWidth=layout.stroke*2;ctx.lineJoin='round';ctx.miterLimit=2;
  ctx.strokeStyle=color(b.stroke);ctx.fillStyle=color(b.color);
  if(layout.stroke>0)for(const line of layout.lines)ctx.strokeText(line.text,line.x,line.y);
  for(const line of layout.lines){
    ctx.fillText(line.text,line.x,line.y);
    if(b.underline&&line.text){
      ctx.fillRect(line.x,line.y+Math.max(1,layout.size*.08),ctx.measureText(line.text).width,Math.max(1,layout.size*.04));
    }
  }
  ctx.restore();return true;
}
const makeRect=(a,b)=>({x:Math.min(a.x,b.x),y:Math.min(a.y,b.y),w:Math.abs(a.x-b.x),h:Math.abs(a.y-b.y)});
export function selectionCropBounds(selection,width,height,pad=112) {
  let x=Infinity,y=Infinity,r=-Infinity,b=-Infinity;
  const add=(l,t,rr,bb)=>{x=Math.min(x,l);y=Math.min(y,t);r=Math.max(r,rr);b=Math.max(b,bb)};
  if(selection.rect?.w>=1 && selection.rect?.h>=1){
    const q=selection.rect; add(q.x,q.y,q.x+q.w,q.y+q.h);
  }
  for(const s of selection.strokes||[]){
    const rad=s.width/2;
    for(const p of s.points)add(p.x-rad,p.y-rad,p.x+rad,p.y+rad);
  }
  if(!Number.isFinite(x))return null;
  x=clamp(Math.floor(x-pad),0,width);y=clamp(Math.floor(y-pad),0,height);
  r=clamp(Math.ceil(r+pad),0,width);b=clamp(Math.ceil(b+pad),0,height);
  return r>x&&b>y?{x,y,w:r-x,h:b-y}:null;
}
/** Binary selection: only masked pixels may be replaced, even by a bad API. */
export function mergeMaskPixels(target,patch,mask) {
  if(target.length!==patch.length||target.length!==mask.length||target.length%4)
    throw new Error('Kích thước mask không khớp.');
  const output=new Uint8ClampedArray(target);
  for(let i=0;i<output.length;i+=4){
    if(mask[i]<128)continue;
    output[i]=patch[i];output[i+1]=patch[i+1];output[i+2]=patch[i+2];output[i+3]=patch[i+3];
  }
  return output;
}
function canvasOf(w,h) {const c=document.createElement('canvas');c.width=w;c.height=h;return c;}
function ctxOf(c) {const ctx=c.getContext('2d',{willReadFrequently:true});if(!ctx)throw new Error('Trình duyệt không hỗ trợ canvas.');return ctx;}
function toBlob(c) {return new Promise((resolve,reject)=>c.toBlob(b=>b?resolve(b):reject(new Error('Không xuất được ảnh PNG.')),'image/png'));}
async function loadImage(blob) {
  if (!(blob instanceof Blob))throw new Error('Thiếu dữ liệu ảnh.');
  if ('createImageBitmap' in globalThis) return createImageBitmap(blob);
  const url=URL.createObjectURL(blob);
  try {
    const im=new Image();im.src=url;await im.decode();return im;
  } finally {URL.revokeObjectURL(url);}
}
function drawCrop(image,q) {
  const canvas=canvasOf(q.w,q.h),ctx=ctxOf(canvas);
  ctx.drawImage(image,q.x,q.y,q.w,q.h,0,0,q.w,q.h);return canvas;
}
function drawSelection(ctx,selection,offset={x:0,y:0},fill='#fff') {
  ctx.save();ctx.translate(-offset.x,-offset.y);ctx.fillStyle=fill;ctx.strokeStyle=fill;
  const r=selection.rect;if(r)ctx.fillRect(r.x,r.y,r.w,r.h);
  ctx.lineCap='round';ctx.lineJoin='round';
  for(const s of selection.strokes){
    if(!s.points.length)continue;
    ctx.lineWidth=s.width;
    ctx.beginPath();ctx.arc(s.points[0].x,s.points[0].y,s.width/2,0,2*Math.PI);ctx.fill();
    ctx.beginPath();ctx.moveTo(s.points[0].x,s.points[0].y);
    for(const p of s.points.slice(1))ctx.lineTo(p.x,p.y);
    ctx.stroke();
  }
  ctx.restore();
}
function binaryMask(selection,q){
  const c=canvasOf(q.w,q.h),ctx=ctxOf(c);
  ctx.fillStyle='#000';ctx.fillRect(0,0,q.w,q.h);drawSelection(ctx,selection,q);
  const data=ctx.getImageData(0,0,q.w,q.h);
  for(let i=0;i<data.data.length;i+=4){
    const v=data.data[i]>=128?255:0;data.data[i]=data.data[i+1]=data.data[i+2]=v;data.data[i+3]=255;
  }
  ctx.putImageData(data,0,0);return {canvas:c,data};
}
/** Render OCR/BYOK-translated metadata on a native clean layer. The caller
 * can retain clean+blocks for manual correction if a text box cannot fit. */
export async function renderTranslatedPage(cleanBlob,blocks=[]){
  await registerLibraryFonts();
  const image=await loadImage(cleanBlob);
  try{
    const width=image.width,height=image.height;
    if(pixels(width,height)>25000000)throw new Error('Ảnh vượt giới hạn 25 MP.');
    const canvas=canvasOf(width,height),ctx=ctxOf(canvas);
    await Promise.all(FONT_OPTIONS.slice(0,3).map(name=>document.fonts?.load(`24px "${name}"`).catch(()=>[])||Promise.resolve([])));
    ctx.drawImage(image,0,0);
    const failed=[];
    blocks.slice(0,1000).forEach((b,i)=>{if(!drawBlock(ctx,normalizeBlock(b,width,height,i)))failed.push(i+1)});
    if(failed.length)throw new Error(`Chữ chưa vừa ô ${failed.join(', ')}. Chỉnh lại trước khi lưu.`);
    try{return await toBlob(canvas);}finally{canvas.width=canvas.height=1;}
  }finally{image.close?.();}
}
function messageFor(response,body='') {
  if(response.status===429)return 'Máy chủ đang bận. Vùng chọn được giữ nguyên, thử lại sau.';
  if(response.status===413)return 'Vùng chọn quá lớn. Tô hoặc kéo khung nhỏ hơn.';
  if([401,403].includes(response.status))return 'Không được phép sử dụng máy chủ. Kiểm tra mã kết nối.';
  if([504,524].includes(response.status))return 'Máy chủ xử lý quá lâu. Chọn vùng nhỏ hơn hoặc OpenCV.';
  if(response.status===400&&body.toLowerCase().includes('model'))return 'Model chưa được bật. Chọn Theo máy chủ hoặc OpenCV.';
  if(response.status===400)return 'Không tìm được vùng chữ phù hợp. Kiểm tra mask hoặc chọn toàn bộ vùng.';
  if([502,503].includes(response.status))return 'Công cụ xóa ảnh không phản hồi. Thử lại hoặc chọn OpenCV.';
  return `Lỗi máy chủ HTTP ${response.status}.`;
}
const uid = ()=>globalThis.crypto?.randomUUID?.()||`block-${Date.now()}-${Math.random().toString(36).slice(2)}`;

/**
 * Mount editor. page={original:Blob, clean?:Blob, preview?:Blob, blocks?:Array,name?:string}.
 * requestRun(path,formData) => Response. onSave receives native PNG preview,
 * clean background Blob and server-compatible blocks; onClose has no arguments.
 * Optional pageIndex (zero-based), pageCount, onNavigate(delta) for chapter navigation.
 */
export async function openEditor({container,page,avatarSrc='/static/lx.svg',requestRun,onSave,onClose,onNavigate,pageIndex=0,pageCount=1,token='lx-manhwa-free-v1'}){
  if(!container||!page)throw new Error('Thiếu vùng biên tập hoặc trang truyện.');
  const preferredFont=await registerLibraryFonts();
  const original=await loadImage(page.original);
  let cleanImage,exactPreview;
  try{
    // A preview-only legacy page is edited as an image; no fictional text layer.
    const background=page.clean||(!page.blocks?.length&&page.preview)||page.original;
    cleanImage=await loadImage(background);
    exactPreview=page.preview?await loadImage(page.preview):null;
  }catch(e){original.close?.();cleanImage?.close?.();throw e;}
  const width=original.width,height=original.height;
  if([cleanImage,exactPreview].some(im=>im&&(im.width!==width||im.height!==height))||pixels(width,height)>25000000){
    original.close?.();cleanImage.close?.();exactPreview?.close?.();
    throw new Error('Kích thước lớp ảnh không khớp hoặc ảnh vượt giới hạn 25 MP.');
  }
  const cleanCanvas=canvasOf(width,height),cleanCtx=ctxOf(cleanCanvas);
  cleanCtx.drawImage(cleanImage,0,0);cleanImage.close?.();
  let blocks=(page.blocks||[]).slice(0,1000).map((b,i)=>normalizeBlock(b,width,height,i));
  let selected=blocks.length?0:-1,view='translated',tool='pan',selection={rect:null,strokes:[]};
  let zoom=1,fit=true,busy=false,destroyed=false,revision=0,revisionCounter=0,savedRevision=0;
  let undo=[],redo=[],pointer=null,drag=null,pending=null;
  let maskMode='area',method='configured',threshold=128,expand=1,haloWidth=6,brushWidth=24;
  let fitScale=1,currentStatus='Sẵn sàng. Chọn công cụ để biên tập từng vùng ảnh.';
  let activeController=null;
  const root=document.createElement('section');root.className='lx-editor';root.tabIndex=0;
  const totalPages=Math.max(1,Math.floor(finite(pageCount,1)));
  const currentPage=clamp(Math.floor(finite(pageIndex,0)),0,totalPages-1);
  // Only constant markup; page names and user translations always assigned as text/value.
  root.innerHTML=`
    <header class="lx-ed-title">
      <button class="lx-ed-back lx-ed-icon" data-action="close" title="Quay lại" aria-label="Quay lại"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 6-6 6 6 6"/></svg></button>
      <div class="lx-ed-brand"><img class="lx-ed-avatar" data-el="avatar" src="/static/lx.svg" alt="LX"><div><span class="lx-ed-kicker">BIÊN TẬP TRUYỆN</span><h2 data-el="title"></h2></div></div>
      <button class="lx-ed-primary lx-ed-save" data-action="save"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg>Lưu</button>
    </header>
    <div class="lx-ed-toolbar">
      <div class="lx-ed-group lx-ed-segment" role="group" aria-label="Chế độ xem">
        <button data-view="original">Ảnh gốc</button><button data-view="translated">Bản dịch</button><button data-view="layers">Lớp chữ</button>
      </div>
      <div class="lx-ed-pagebar">
        <div class="lx-ed-page-title"><span>TRANG</span><strong data-el="page-number"></strong></div>
        <div class="lx-ed-group lx-ed-zoom" aria-label="Phóng to">
          <button data-view="clean" title="Lớp ảnh sạch">Ảnh sạch</button>
          <button class="lx-ed-icon" data-action="zoom-out" title="Thu nhỏ" aria-label="Thu nhỏ">−</button>
          <button class="lx-ed-zoom-value" data-action="fit" title="Vừa màn hình"><span data-el="zoom">100%</span></button>
          <button class="lx-ed-icon" data-action="zoom-in" title="Phóng to" aria-label="Phóng to">+</button>
        </div>
      </div>
    </div>
    <div class="lx-ed-status" role="status" aria-live="polite" data-el="status"></div>
    <div class="lx-ed-main">
      <div class="lx-ed-stage">
        <div class="lx-ed-viewport" data-el="viewport"></div>
        <div class="lx-ed-tools" aria-label="Công cụ biên tập">
          <button data-tool="pan" title="Di chuyển"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v18M3 12h18M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3m12-6 3 3-3 3"/></svg><span>Di chuyển</span></button>
          <button data-tool="text" title="Chọn chữ"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16M12 5v14m-4 0h8"/></svg><span>Chọn chữ</span></button>
          <button data-tool="add" title="Thêm ô chữ"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 12h8m-4-4v8"/></svg><span>Thêm ô</span></button>
          <button data-tool="rect" title="Rect Tool"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 8V5h3m8 0h3v3m0 8v3h-3m-8 0H5v-3" stroke-dasharray="2 2"/><rect x="7" y="7" width="10" height="10" rx="1"/></svg><span>Rect Tool</span></button>
          <button data-tool="brush" title="Inpaint Tool"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 14 6-8a2 2 0 0 0-3-2l-7 7m4 3c1 4-2 6-7 6 2-2 0-4 3-7 2-2 4-1 4 1Z"/></svg><span>Inpaint Tool</span></button>
          <button data-tool="restore-rect" title="Khôi phục khung"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="3"/><path d="M8 10a5 5 0 1 1 1 6M8 6v4h4"/></svg><span>Khôi phục khung</span></button>
          <button data-tool="restore-brush" title="Khôi phục cọ"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 14 6-8a2 2 0 0 0-3-2l-7 7m4 3c1 4-2 6-7 6 2-2 0-4 3-7 2-2 4-1 4 1ZM3 5v4h4m-4 0 4-4"/></svg><span>Khôi phục cọ</span></button>
        </div>
        <div class="lx-ed-apply" data-el="apply-group" hidden>
          <button data-action="preview-mask">Xem mask</button><button class="lx-ed-primary" data-action="apply">Xóa chữ</button><button data-action="clear">Bỏ vùng chọn</button>
        </div>
        <div class="lx-ed-stage-footer">
          <div class="lx-ed-history" aria-label="Lịch sử biên tập">
            <button data-action="undo" title="Hoàn tác" aria-label="Hoàn tác"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6-5 5 5 5M4 11h10a5 5 0 0 1 5 5"/></svg></button>
            <button data-action="redo" title="Làm lại" aria-label="Làm lại"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 6 5 5-5 5m5-5H10a5 5 0 0 0-5 5"/></svg></button>
          </div>
          <div class="lx-ed-nav" aria-label="Chuyển trang truyện">
            <button data-action="prev-page" title="Trang trước" aria-label="Trang trước"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 6-6 6 6 6"/></svg></button>
            <span data-el="nav-number"></span>
            <button data-action="next-page" title="Trang sau" aria-label="Trang sau"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m10 6 6 6-6 6"/></svg></button>
          </div>
          <button data-action="fit-footer" title="Vừa màn hình" aria-label="Vừa màn hình"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 10V4h6m4 0h6v6m0 4v6h-6m-4 0H4v-6"/></svg></button>
        </div>
      </div>
      <aside class="lx-ed-panel">
        <div data-el="pixel-settings" hidden><h3>Xóa / khôi phục ảnh</h3>
          <label>Cỡ cọ <output data-el="brush-value">24 px</output><input data-opt="brush" type="range" min="4" max="120" value="24"></label>
          <label data-el="method-label">Công cụ xóa ảnh<select data-opt="method"></select></label>
          <label data-el="mask-label">Kiểu mask<select data-opt="mode"></select></label>
          <label data-el="threshold-label">Ngưỡng sáng/tối<input data-opt="threshold" type="number" min="1" max="254" value="128"></label>
          <label data-el="expand-label">Nới mask (px)<input data-opt="expand" type="number" min="0" max="8" value="1"></label>
          <label data-el="halo-label" hidden>Giới hạn viền trắng (px)<input data-opt="halo" type="number" min="1" max="16" value="6"></label>
          <p class="lx-ed-help">Tô hoặc kéo khung trên lớp ảnh sạch. Có thể tô nhiều nét. Bấm Xóa chữ hoặc Khôi phục; có thể hoàn tác.</p>
        </div>
        <div data-el="text-settings">
          <div class="lx-ed-dialogue-title"><div><span class="lx-ed-kicker">LỚP VĂN BẢN</span><h3>Lời thoại <span data-el="count"></span></h3></div>
          <div class="lx-ed-dialogue-nav"><button data-action="prev-block" title="Ô trước" aria-label="Ô trước">‹</button><span data-el="block-index">–</span><button data-action="next-block" title="Ô sau" aria-label="Ô sau">›</button></div></div>
          <p class="lx-ed-help" data-el="empty">Chọn ô trên ảnh hoặc thêm ô mới để tự biên tập.</p>
          <div data-el="block-form" hidden>
            <label class="lx-ed-source-label">Nguyên văn<textarea data-field="source" rows="2"></textarea></label>
            <label class="lx-ed-translation-label">Bản dịch<textarea data-field="text" rows="3"></textarea></label>
            <label>Font<select data-field="font"></select></label>
            <div class="lx-ed-grid"><label>Cỡ chữ px<input data-field="size" type="number" min="6" max="300"></label>
            <label>Viền px<input data-field="strokeWidth" type="number" min="0" max="20" step=".5"></label>
            <label>Màu chữ<input data-field="color" type="color"></label>
            <label>Màu viền<input data-field="stroke" type="color"></label>
            <label>Căn lề<select data-field="alignment"><option value="0">Trái</option><option value="1">Giữa</option><option value="2">Phải</option></select></label>
            <div class="lx-ed-checks lx-ed-primary-checks"><label><input data-field="bold" type="checkbox"> Đậm</label><label><input data-field="italic" type="checkbox"> Nghiêng</label></div>
            </div>
            <details class="lx-ed-more"><summary>Tùy chỉnh nâng cao</summary>
            <label class="lx-ed-file">Nhập font TTF/OTF (phiên hiện tại)<input data-opt="font-file" type="file" accept=".ttf,.otf,font/ttf,font/otf"></label>
            <div class="lx-ed-grid"><label>Góc xoay<input data-field="angle" type="number" min="-180" max="180"></label>
            <label>Giãn dòng<input data-field="lineSpacing" type="number" min="1" max="2.5" step=".05"></label>
            <label>Độ hiển thị<input data-field="opacity" type="number" min="0" max="1" step=".05"></label></div>
            <div class="lx-ed-checks"><label><input data-field="underline" type="checkbox"> Gạch chân</label></div></details>
            <p class="lx-ed-help" data-el="fit-info"></p><button class="lx-ed-danger" data-action="delete-block">Xóa ô chữ</button>
          </div>
          <details class="lx-ed-more lx-ed-list"><summary>Danh sách ô chữ</summary><div class="lx-ed-blocks" data-el="blocks"></div></details>
        </div>
      </aside>
    </div>
    <dialog data-el="mask-dialog"><div class="lx-ed-modal-title"><h3>Xem mask trước khi xóa</h3><button data-action="close-mask">Đóng</button></div><p data-el="mask-info"></p><div data-el="mask-image"></div><p class="lx-ed-help">Màu đỏ là vùng sẽ xóa. Nét ngoài vùng đỏ được giữ nguyên.</p></dialog>`;
  const el=name=>root.querySelector(`[data-el="${name}"]`);
  const buttons=()=>root.querySelectorAll('button');
  const option=(sel,items)=>{for(const [key,label] of items){const o=document.createElement('option');o.value=key;o.textContent=label;sel.append(o);}};
  const opt=name=>root.querySelector(`[data-opt="${name}"]`);
  const field=name=>root.querySelector(`[data-field="${name}"]`);
  option(opt('method'),METHOD_OPTIONS);option(opt('mode'),MODE_OPTIONS);option(field('font'),FONT_OPTIONS.map(f=>[f,CUSTOM_FONT_LABELS.get(f)||f]));
  el('title').textContent=page.name||'Trang truyện';
  el('page-number').textContent=`${currentPage+1} / ${totalPages}`;
  el('nav-number').textContent=`${currentPage+1}/${totalPages}`;
  const display=canvasOf(1,1),displayCtx=ctxOf(display);display.className='lx-ed-canvas';
  display.setAttribute('aria-label','Ảnh truyện đang biên tập');
  el('viewport').append(display);root.querySelector('[data-el=avatar]').src=avatarSrc;container.replaceChildren(root);
  const viewport=el('viewport');
  function status(text){currentStatus=text;if(!destroyed)el('status').textContent=text;}
  let renderFrame=null;
  function render(){
    if(destroyed||renderFrame!==null)return;
    renderFrame=requestAnimationFrame(()=>{
      renderFrame=null;renderNow();
    });
  }
  function renderNow(){
    if(destroyed)return;
    displayCtx.setTransform(display.width/width,0,0,display.height/height,0,0);
    displayCtx.clearRect(0,0,width,height);
    const exact=view==='translated'&&revision===0&&exactPreview;
    if(view==='original')displayCtx.drawImage(original,0,0);
    else if(exact)displayCtx.drawImage(exactPreview,0,0);
    else{
      displayCtx.drawImage(cleanCanvas,0,0);
      if(view!=='clean')for(const b of blocks){
        if(!drawBlock(displayCtx,b)&&view==='layers'){
          displayCtx.strokeStyle='#ff6666';displayCtx.lineWidth=3/Math.max(.01,fitScale*zoom);
          displayCtx.strokeRect(b.x,b.y,b.w,b.h);
        }
      }
    }
    if(view==='layers'&&tool!=='pan'){
      const line=Math.max(1,2/(fitScale*zoom));
      blocks.forEach((b,i)=>{
        displayCtx.strokeStyle=i===selected?'#7ae5ff':'#a1d1f4b3';displayCtx.lineWidth=line;
        displayCtx.strokeRect(b.x,b.y,b.w,b.h);
        if(i===selected){
          displayCtx.fillStyle='#7ae5ff';const size=10/(fitScale*zoom);
          displayCtx.fillRect(b.x+b.w-size/2,b.y+b.h-size/2,size,size);
        }
      });
    }
    if(selection.rect||selection.strokes.length){
      drawSelection(displayCtx,selection,{x:0,y:0},'rgba(35,210,255,.4)');
      const r=selection.rect;
      if(r){displayCtx.strokeStyle='#7ae5ff';displayCtx.lineWidth=Math.max(1,2/(fitScale*zoom));displayCtx.strokeRect(r.x,r.y,r.w,r.h);}
    }
    el('fit-info').textContent=selected>=0&&blocks[selected]?.text.trim()?(()=>{
      const b=blocks[selected],layout=fitText(displayCtx,b);
      return layout? `Cỡ chữ thực tế: ${layout.size} px · giữ tỷ lệ tự nhiên` : 'Chữ chưa vừa ô. Tăng kích thước ô hoặc giảm cỡ chữ trước khi lưu.';
    })():'';
  }
  function resize(){
    if(destroyed)return;
    const w=Math.max(1,viewport.clientWidth-8);
    fitScale=fit?Math.min(1,w/width):fitScale;
    const scale=fitScale*zoom;
    display.style.width=`${Math.max(1,width*scale)}px`;
    display.style.height=`${Math.max(1,height*scale)}px`;
    // Preview resolution is bounded; editing/export always operates on
    // untouched native layers. Avoid allocating another 25 MP canvas at fit.
    const ratio=Math.min(1,scale*Math.min(2,devicePixelRatio||1),Math.sqrt(8000000/(width*height)),16000/Math.max(width,height));
    const pw=Math.max(1,Math.round(width*ratio)),ph=Math.max(1,Math.round(height*ratio));
    if(display.width!==pw||display.height!==ph){display.width=pw;display.height=ph;}
    el('zoom').textContent=`${Math.round(scale*100)}%`;
    render();
  }
  function hasSelection(){return !!selectionCropBounds(selection,width,height,0);}
  function update(){
    if(destroyed)return;
    for(const b of buttons()){
      if(b.dataset.view){b.classList.toggle('is-active',b.dataset.view===view);b.setAttribute('aria-pressed',String(b.dataset.view===view));}
      if(b.dataset.tool){b.classList.toggle('is-active',b.dataset.tool===tool);b.setAttribute('aria-pressed',String(b.dataset.tool===tool));}
      if(b.dataset.action!=='close-mask')b.disabled=busy;
    }
    root.querySelector('[data-action="undo"]').disabled=busy||!undo.length;
    root.querySelector('[data-action="redo"]').disabled=busy||!redo.length;
    root.querySelector('[data-action="prev-page"]').disabled=busy||typeof onNavigate!=='function'||currentPage<=0;
    root.querySelector('[data-action="next-page"]').disabled=busy||typeof onNavigate!=='function'||currentPage>=totalPages-1;
    root.querySelector('[data-action="prev-block"]').disabled=busy||selected<=0;
    root.querySelector('[data-action="next-block"]').disabled=busy||!blocks.length||selected>=blocks.length-1;

    root.querySelector('[data-action="delete-block"]').disabled=busy||selected<0;
    root.querySelector('[data-action="apply"]').disabled=busy||!hasSelection();
    root.querySelector('[data-action="preview-mask"]').disabled=busy||!hasSelection();
    root.querySelector('[data-action="clear"]').disabled=busy||!hasSelection();
    root.querySelector('[data-action="apply"]').textContent=restoreTool(tool)?'Khôi phục ảnh':'Xóa chữ';
    root.querySelector('[data-action="preview-mask"]').hidden=restoreTool(tool);
    el('apply-group').hidden=!areaTool(tool);
    el('pixel-settings').hidden=!areaTool(tool);
    el('text-settings').hidden=areaTool(tool);
    for(const field of root.querySelectorAll('input,select,textarea'))field.disabled=busy;
    el('method-label').hidden=restoreTool(tool);el('mask-label').hidden=restoreTool(tool);
    el('threshold-label').hidden=restoreTool(tool)||maskMode==='area';
    el('expand-label').hidden=restoreTool(tool)||maskMode==='area';
    el('halo-label').hidden=restoreTool(tool)||maskMode!=='outlined_text_tight';
    display.style.touchAction=tool==='pan'?'pan-x pan-y':'none';
    root.classList.toggle('is-working',busy);
    render();
  }
  function updateBlocks(){
    el('count').textContent=`${blocks.length} ô`;
    el('block-index').textContent=selected>=0?`${selected+1}/${blocks.length}`:'–';
    const list=el('blocks');list.replaceChildren();
    blocks.forEach((b,i)=>{
      const button=document.createElement('button');button.type='button';button.className='lx-ed-block';
      button.classList.toggle('is-active',i===selected);button.dataset.block=String(i);
      const tag=document.createElement('span');tag.textContent=String(i+1).padStart(2,'0');
      const text=document.createElement('span');text.textContent=b.text||b.source||'Ô trống';
      button.append(tag,text);button.disabled=busy;list.append(button);
    });
    const block=blocks[selected];el('block-form').hidden=!block;el('empty').hidden=!!block;
    if(block)for(const f of root.querySelectorAll('[data-field]')){
      const v=block[f.dataset.field];
      if(f.type==='checkbox')f.checked=!!v;
      else if(f.type==='color')f.value=hex(v);
      else f.value=String(v??'');
    }
  }
  function clearSelection(){selection={rect:null,strokes:[]};}
  function trimHistory(){
    let bytes=undo.reduce((sum,e)=>sum+(e.bytes||0),0);
    while(undo.length>30||(bytes>64*1024*1024&&undo.length>1)){bytes-=undo.shift().bytes||0;}
  }
  function record(entry){
    entry.beforeRevision=revision;entry.afterRevision=++revisionCounter;revision=entry.afterRevision;
    undo.push(entry);redo=[];trimHistory();updateBlocks();update();
  }
  function recordBlocks(before){
    if(eq(before,blocks))return;
    record({type:'blocks',before,after:copy(blocks)});
  }
  function flushPending(){
    if(!pending)return;
    const before=pending;pending=null;recordBlocks(before);
  }
  function setSelected(index,{reveal=false}={}){
    flushPending();selected=index;updateBlocks();update();
    if(reveal&&blocks[selected]){
      const b=blocks[selected],scale=fitScale*zoom;
      viewport.scrollTo({top:Math.max(0,b.y*scale-viewport.clientHeight*.22),
        left:Math.max(0,b.x*scale-viewport.clientWidth*.15),behavior:'auto'});
    }
  }
  function stepBlock(delta){
    if(!blocks.length)return;
    tool='text';view='layers';clearSelection();
    setSelected(clamp(selected+delta,0,blocks.length-1),{reveal:true});
  }
  async function navigatePage(delta){
    if(typeof onNavigate!=='function'||currentPage+delta<0||currentPage+delta>=totalPages)return;
    flushPending();
    if(revision!==savedRevision&&!confirm('Chưa lưu thay đổi. Bỏ thay đổi và chuyển trang?'))return;
    await run(async()=>{status('Đang mở trang truyện…');await onNavigate(delta);});
  }
  function setTool(next){
    flushPending();clearSelection();tool=next;
    if(areaTool(next)){
      view='clean';selected=-1;
      status(brushTool(next)?'Tô vùng cần sửa; có thể tô nhiều nét. Bấm nút bên dưới.':'Kéo khung trên lớp ảnh sạch, rồi bấm nút bên dưới.');
    }else if(next==='text'||next==='add'){
      view='layers';status(next==='add'?'Kéo khung trên ảnh để tạo ô chữ.':'Chọn ô, kéo để di chuyển, kéo góc dưới phải để thay đổi kích thước.');
    }else status('Di chuyển ảnh. Dùng nút phóng to để xem chi tiết.');
    updateBlocks();update();
  }
  function history(back){
    flushPending();
    const from=back?undo:redo,to=back?redo:undo,entry=from.pop();if(!entry)return;
    if(entry.type==='blocks')blocks=copy(back?entry.before:entry.after);
    else cleanCtx.putImageData(back?entry.before:entry.after,entry.region.x,entry.region.y);
    revision=back?entry.beforeRevision:entry.afterRevision;to.push(entry);
    selected=-1;clearSelection();updateBlocks();status(back?'Đã hoàn tác.':'Đã làm lại.');update();
  }
  function point(e){const r=display.getBoundingClientRect();return {x:clamp((e.clientX-r.left)*width/r.width,0,width),y:clamp((e.clientY-r.top)*height/r.height,0,height)};}
  function hitBlock(p){for(let i=blocks.length-1;i>=0;i--){const b=blocks[i];if(p.x>=b.x&&p.y>=b.y&&p.x<=b.x+b.w&&p.y<=b.y+b.h)return i;}return -1;}
  display.addEventListener('pointerdown',e=>{
    if(busy||destroyed||tool==='pan'||pointer!==null||e.button!==0)return;
    e.preventDefault();flushPending();pointer=e.pointerId;display.setPointerCapture(e.pointerId);
    const p=point(e);drag={start:p};
    if(brushTool(tool)){selection.rect=null;selection.strokes.push({width:brushWidth,points:[p]});}
    else if(areaTool(tool)||tool==='add'){selection={rect:makeRect(p,p),strokes:[]};}
    else if(tool==='text'){
      const b=blocks[selected],t=12/(fitScale*zoom);
      const resizeHandle=b&&Math.abs(p.x-b.x-b.w)<=t&&Math.abs(p.y-b.y-b.h)<=t;
      if(!resizeHandle)selected=hitBlock(p);
      if(selected>=0){drag.block=copy(blocks[selected]);drag.before=copy(blocks);drag.resize=!!resizeHandle;}
      updateBlocks();
    }
    update();
  });
  display.addEventListener('pointermove',e=>{
    if(e.pointerId!==pointer||!drag||busy)return;
    const p=point(e);
    if(brushTool(tool)){
      const points=selection.strokes.at(-1)?.points;
      if(points&&Math.hypot(points.at(-1).x-p.x,points.at(-1).y-p.y)>=.5)points.push(p);
    }else if(areaTool(tool)||tool==='add')selection.rect=makeRect(drag.start,p);
    else if(tool==='text'&&drag.block&&selected>=0){
      const b=drag.block,dx=p.x-drag.start.x,dy=p.y-drag.start.y;
      if(drag.resize){blocks[selected].w=clamp(b.w+dx,8,width-b.x);blocks[selected].h=clamp(b.h+dy,8,height-b.y);}
      else {blocks[selected].x=clamp(b.x+dx,0,width-b.w);blocks[selected].y=clamp(b.y+dy,0,height-b.h);}
    }
    update();
  });
  function finishPointer(e,cancel=false){
    if(e.pointerId!==pointer)return;
    pointer=null;if(display.hasPointerCapture(e.pointerId))display.releasePointerCapture(e.pointerId);
    if(tool==='add'){
      const q=selection.rect;
      if(!cancel&&q?.w>=8&&q?.h>=8){
        const before=copy(blocks);blocks.push(normalizeBlock({...q,id:uid(),text:'',font:preferredFont,size:Math.max(10,Math.min(32,q.h*.4))},width,height));
        selected=blocks.length-1;tool='text';clearSelection();recordBlocks(before);field('text').focus();
      }else clearSelection();
    }else if(tool==='text'&&drag?.before){
      if(cancel)blocks=drag.before;else recordBlocks(drag.before);
    }else if(cancel){if(brushTool(tool))selection.strokes.pop();else selection.rect=null;}
    drag=null;updateBlocks();update();
  }
  display.addEventListener('pointerup',e=>finishPointer(e));
  display.addEventListener('pointercancel',e=>finishPointer(e,true));
  async function run(task){
    if(busy||destroyed)return;
    flushPending();busy=true;updateBlocks();update();
    try{await task();}
    catch(e){if(!destroyed)status(e?.message||'Không hoàn thành được thao tác.');}
    finally{busy=false;if(!destroyed){updateBlocks();update();}}
  }
  async function localInput(){
    const q=selectionCropBounds(selection,width,height);
    if(!q)throw new Error('Chưa có vùng chọn.');
    if(pixels(q.w,q.h)>4000000)throw new Error('Vùng chọn quá lớn. Chia vùng nhỏ hơn.');
    const mask=binaryMask(selection,q),source=drawCrop(cleanCanvas,q);
    return {q,mask,source};
  }
  async function send(path,input){
    const {mask,source}=input,form=new FormData();
    form.append('image',await toBlob(source),'image.png');form.append('mask',await toBlob(mask.canvas),'mask.png');
    for(const [k,v] of Object.entries({method,mask_mode:maskMode,threshold,expand,halo_width:haloWidth}))form.append(k,String(v));
    let response;
    if(requestRun)response=await requestRun(path,form);
    else{
      activeController=new AbortController();
      const timer=setTimeout(()=>activeController?.abort(),660000);
      try{response=await fetch(path,{method:'POST',headers:{Authorization:`Bearer ${token}`},body:form,signal:activeController.signal});}
      finally{clearTimeout(timer);activeController=null;}
    }
    if(!response.ok)throw new Error(messageFor(response,await response.text().catch(()=>'')));
    const expected=path==='/edit/mask'?'mask':'engine';
    if(response.headers.get('x-bt-mode')!==expected)throw new Error('Máy chủ chưa trả về kết quả công cụ thật.');
    return response;
  }
  async function apply(){
    await run(async()=>{
      status(restoreTool(tool)?'Đang khôi phục vùng ảnh gốc…':'Đang xóa vùng chọn trên máy chủ…');
      const input=await localInput(),{q,mask}=input;
      let patch;
      if(restoreTool(tool))patch=drawCrop(original,q);
      else{
        const response=await send('/edit/inpaint',input),image=await loadImage(await response.blob());
        try{
          if(image.width!==q.w||image.height!==q.h)throw new Error('Kích thước kết quả sai.');
          patch=canvasOf(q.w,q.h);ctxOf(patch).drawImage(image,0,0);
        }finally{image.close?.();}
      }
      if(destroyed)return;
      const before=cleanCtx.getImageData(q.x,q.y,q.w,q.h);
      const changed=ctxOf(patch).getImageData(0,0,q.w,q.h);
      const bytes=mergeMaskPixels(before.data,changed.data,mask.data.data);
      const after=new ImageData(bytes,q.w,q.h);
      cleanCtx.putImageData(after,q.x,q.y);
      clearSelection();
      if(!bytes.every((v,i)=>v===before.data[i])){
        record({type:'pixels',region:q,before,after,bytes:before.data.byteLength+after.data.byteLength});
        status(restoreTool(tool)?'Đã khôi phục vùng gốc. Có thể hoàn tác.':'Đã xóa vùng chọn. Có thể hoàn tác.');
      }else status('Vùng ảnh không thay đổi. Kiểm tra vùng chọn hoặc mask.');
    });
  }
  async function previewMask(){
    await run(async()=>{
      status('Đang xem mask vùng chọn…');
      const input=await localInput(),{q,source}=input;
      const response=await send('/edit/mask',input),image=await loadImage(await response.blob());
      try{
        if(image.width!==q.w||image.height!==q.h)throw new Error('Kích thước mask sai.');
        const c=canvasOf(q.w,q.h),cctx=ctxOf(c);
        cctx.drawImage(image,0,0);const m=cctx.getImageData(0,0,q.w,q.h);
        cctx.drawImage(source,0,0);const output=cctx.getImageData(0,0,q.w,q.h);
        for(let i=0;i<m.data.length;i+=4)if(m.data[i]>=128){
          output.data[i]=Math.round(output.data[i]*.45+255*.55);
          output.data[i+1]=Math.round(output.data[i+1]*.45+30*.55);
          output.data[i+2]=Math.round(output.data[i+2]*.45+30*.55);
        }
        cctx.putImageData(output,0,0);if(destroyed)return;
        el('mask-image').replaceChildren(c);
        el('mask-info').textContent=`Mask: ${response.headers.get('x-bt-mask-pixels')||'–'} / ${response.headers.get('x-bt-selected-pixels')||'–'} pixel vùng chọn`;
        if(!el('mask-dialog').open)el('mask-dialog').showModal();status('Mask đã sẵn sàng. Đóng bản xem trước để tiếp tục.');
      }finally{image.close?.();}
    });
  }
  async function save(){
    await run(async()=>{
      status('Đang xuất ảnh đúng kích thước gốc…');
      let preview=revision===0&&page.preview? page.preview : null;
      if(!preview){
        const c=canvasOf(width,height),ctx=ctxOf(c);ctx.drawImage(cleanCanvas,0,0);
        const failed=[];blocks.forEach((b,i)=>{if(!drawBlock(ctx,b))failed.push(i+1)});
        if(failed.length)throw new Error(`Chữ chưa vừa ô ${failed.join(', ')}. Chỉnh lại trước khi lưu.`);
        preview=await toBlob(c);c.width=c.height=1;
      }
      const clean=revision===0&&page.clean?page.clean:await toBlob(cleanCanvas);
      if(destroyed)return;
      await onSave?.({preview,clean,blocks:copy(blocks)});
      savedRevision=revision;
      if(!destroyed)status('Đã lưu bản dịch và lớp biên tập.');
    });
  }
  root.addEventListener('click',e=>{
    const b=e.target.closest('button');if(!b||b.disabled||destroyed)return;
    if(b.dataset.tool){setTool(b.dataset.tool);return;}
    if(b.dataset.view){
      flushPending();clearSelection();view=b.dataset.view;tool=view==='layers'?'text':'pan';selected=(view==='layers'||view==='translated')&&blocks.length?clamp(selected,0,blocks.length-1):-1;updateBlocks();update();return;
    }
    if('block' in b.dataset){tool='text';view='layers';clearSelection();setSelected(Number(b.dataset.block),{reveal:true});return;}
    switch(b.dataset.action){
      case 'undo':history(true);break;case 'redo':history(false);break;case 'save':save();break;
      case 'prev-page':navigatePage(-1);break;case 'next-page':navigatePage(1);break;
      case 'prev-block':stepBlock(-1);break;case 'next-block':stepBlock(1);break;
      case 'close':flushPending();if(revision===savedRevision||confirm('Đóng biên tập? Các thay đổi chưa lưu sẽ mất.')){destroy();onClose?.();}break;
      case 'zoom-in':zoom=clamp(zoom*1.25,.2,8);fit=false;resize();break;
      case 'zoom-out':zoom=clamp(zoom/1.25,.2,8);fit=false;resize();break;
      case 'fit':case 'fit-footer':fit=true;zoom=1;resize();break;
      case 'clear':clearSelection();update();break;
      case 'apply':apply();break;case 'preview-mask':previewMask();break;
      case 'close-mask':el('mask-dialog').close();break;
      case 'delete-block':{
        flushPending();const before=copy(blocks);blocks.splice(selected,1);selected=-1;recordBlocks(before);break;
      }
    }
  });
  root.addEventListener('input',e=>{
    const f=e.target;
    if(f.dataset.opt){
      if(f.dataset.opt==='font-file')return;
      switch(f.dataset.opt){
        case 'brush':brushWidth=clamp(finite(f.value,24),4,120);el('brush-value').textContent=`${brushWidth}px`;break;
        case 'method':method=f.value;break;
        case 'mode':maskMode=f.value;threshold=maskMode==='outlined_text_tight'?230:128;opt('threshold').value=String(threshold);break;
        case 'threshold':threshold=clamp(finite(f.value,threshold),1,254);break;
        case 'expand':expand=clamp(finite(f.value,expand),0,8);break;
        case 'halo':haloWidth=clamp(finite(f.value,haloWidth),1,16);break;
      }
      update();return;
    }
    if(!f.dataset.field||selected<0||busy)return;
    if(!pending){pending=copy(blocks);tool='text';view='layers';clearSelection();update();}
    const k=f.dataset.field,b=blocks[selected];
    let v=f.value;
    if(f.type==='checkbox')v=f.checked;
    else if(f.type==='color')v=parseHex(v);
    else if(f.type==='number'||k==='alignment'){
      if(v==='')return;v=finite(v,b[k]);if(typeof f.min==='string'&&f.min!=='')v=Math.max(v,Number(f.min));if(typeof f.max==='string'&&f.max!=='')v=Math.min(v,Number(f.max));
    }
    blocks[selected]=normalizeBlock({...b,[k]:v},width,height,selected);
    // Don't rebuild form while the user is typing (would move caret).
    render();
  });
  root.addEventListener('change',e=>{
    const f=e.target;
    if(f.dataset.opt==='font-file'&&f.files?.[0]){
      const file=f.files[0];f.value='';
      run(async()=>{
        if(!/\.(ttf|otf)$/i.test(file.name)||file.size>12*1024*1024)throw new Error('Chỉ nhận TTF/OTF dưới 12 MB.');
        const name=`LXCustom-${++customFontCount}`;
        const face=new FontFace(name,await file.arrayBuffer());
        await face.load();document.fonts.add(face);
        FONT_OPTIONS.push(name);CUSTOM_FONT_LABELS.set(name,`${file.name} (phiên này)`);
        option(field('font'),[[name,CUSTOM_FONT_LABELS.get(name)]]);
        if(selected>=0){const before=copy(blocks);blocks[selected].font=name;recordBlocks(before);}
        status('Đã nhập font trong phiên trình duyệt. Font không tự lưu sau khi tải lại trang.');
      });return;
    }
    if(f.dataset.field){flushPending();updateBlocks();update();}
  });
  root.addEventListener('keydown',e=>{
    if(e.target.matches('input,textarea,select')||busy)return;
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();history(!e.shiftKey);}
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){e.preventDefault();save();}
    if(e.key==='Escape'&&areaTool(tool)){clearSelection();update();}
  });
  const resizeObserver=new ResizeObserver(()=>{if(fit)resize()});resizeObserver.observe(viewport);
  function destroy(){
    if(destroyed)return;destroyed=true;activeController?.abort();resizeObserver.disconnect();
    original.close?.();exactPreview?.close?.();if(renderFrame!==null)cancelAnimationFrame(renderFrame);undo=[];redo=[];display.width=display.height=1;cleanCanvas.width=cleanCanvas.height=1;
    if(root.parentNode===container)root.remove();
  }
  // Browser fonts are local bundled assets. Wait before any typesetting.
  await Promise.all(FONT_OPTIONS.slice(0,3).map(name=>document.fonts?.load(`24px "${name}"`).catch(()=>[])||Promise.resolve([])));
  updateBlocks();status(currentStatus);update();resize();
  return {destroy};
}
