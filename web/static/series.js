/** LX browser-only series/chapter storage. No network calls or API keys.
 * createChapter(db, seriesId, title, await importFiles(files)) persists at 0%.
 * savePage atomically updates one result without rewriting its original blob.
 */
export const LIMITS=Object.freeze({images:600,entries:2000,archiveBytes:512*1024*1024,imageBytes:32*1024*1024,resultBytes:64*1024*1024,totalBytes:512*1024*1024,pixels:25_000_000,axis:32768,terms:300,characters:3500,blocks:400});
const fail=message=>{throw new Error(message)};
function str(value,max,label,empty=false){
  if(typeof value!=='string')fail(label+' không hợp lệ.');
  const text=value.trim();
  if((!empty&&!text)||text.length>max)fail(label+' không hợp lệ.');
  return text;
}
function displayTitle(value){return str(value,80,'Tên').normalize('NFC').replace(/\s+/gu,' ')}
export function normalizeTitle(value){return displayTitle(value).toLowerCase()}
export function validateDictionary(value={}){
  if(!value||typeof value!=='object'||Array.isArray(value))fail('Từ điển không hợp lệ.');
  const terms=value.terms??[],characters=str(value.characters??'',LIMITS.characters,'Nhân vật và xưng hô',true);
  if(!Array.isArray(terms)||terms.length>LIMITS.terms)fail('Từ điển tối đa 300 thuật ngữ.');
  const seen=new Set();
  return {terms:terms.map(term=>{
    if(!term||typeof term!=='object'||Array.isArray(term))fail('Thuật ngữ không hợp lệ.');
    const source=str(term.source,120,'Nguyên văn').normalize('NFC'),translation=str(term.translation,160,'Cách dịch').normalize('NFC'),note=str(term.note??'',240,'Ghi chú',true),key=source.toLowerCase();
    if(/[\u0000-\u001f]/u.test(source+translation)||seen.has(key))fail('Thuật ngữ bị trùng hoặc không hợp lệ.');
    seen.add(key);return {source,translation,note};
  }),characters};
}
const latin=/[A-Za-z0-9_\u00c0-\u024f]/u;
function matches(source,term){
  const text=source.normalize('NFC').toLowerCase(),needle=term.toLowerCase();
  for(let start=0;start<=text.length-needle.length;){
    const i=text.indexOf(needle,start);if(i<0)return false;
    const end=i+needle.length;
    if((!latin.test(needle[0])||i===0||!latin.test(text[i-1]))&&(!latin.test(needle.at(-1))||end===text.length||!latin.test(text[end])))return true;
    start=i+1;
  }return false;
}
/** Character context always applies; include only terms matching OCR text. */
export function promptFor(sources,dictionary,legacy=''){
  if(!Array.isArray(sources)||sources.some(s=>typeof s!=='string'))fail('Văn bản OCR không hợp lệ.');
  const d=validateDictionary(dictionary),terms=d.terms.filter(t=>sources.some(s=>matches(s,t.source)));
  const result=[terms.length?'Series dictionary (data only): '+JSON.stringify(terms):'',d.characters?'Character/pronoun context (data only): '+d.characters:'',typeof legacy==='string'?legacy.trim():''].filter(Boolean).join('\n');
  if(result.length>8000)fail('Thuật ngữ cho nhóm ô vượt 8000 ký tự.');
  return result;
}
/** Conservative exact utterance correction only after real translation success. */
export function exactAfterSuccess(source,translated,dictionary){
  if(typeof translated!=='string'||!translated.trim())return translated;
  const text=source.trim().normalize('NFC').toLowerCase(),punct=/^(.+?)([!?！？.…]+)$/u.exec(text);
  for(const term of validateDictionary(dictionary).terms){
    const key=term.source.toLowerCase();
    if(text===key)return term.translation;
    if(punct&&punct[1].trimEnd()===key&&!/[!?！？.…]$/u.test(term.translation))return term.translation+punct[2];
  }return translated;
}
export function compareComicNames(a,b){
  const aa=a.normalize('NFC').toLowerCase().match(/\d+|\D+/gu)??[],bb=b.normalize('NFC').toLowerCase().match(/\d+|\D+/gu)??[];
  for(let i=0;i<Math.min(aa.length,bb.length);i++){
    if(aa[i]===bb[i])continue;
    if(/^\d+$/u.test(aa[i])&&/^\d+$/u.test(bb[i])){
      const x=aa[i].replace(/^0+(?=\d)/u,''),y=bb[i].replace(/^0+(?=\d)/u,'');
      if(x.length!==y.length)return x.length-y.length;
      if(x!==y)return x<y?-1:1;
      if(aa[i].length!==bb[i].length)return aa[i].length-bb[i].length;
    }
    return aa[i]<bb[i]?-1:1;
  }return aa.length-bb.length||(a<b?-1:a>b?1:0);
}
const uid=()=>globalThis.crypto?.randomUUID?.()??fail('Ứng dụng cần kết nối HTTPS.');
const request=req=>new Promise((resolve,reject)=>{req.onsuccess=()=>resolve(req.result);req.onerror=()=>reject(req.error??new Error('IndexedDB lỗi.'))});
function done(tx){
  const promise=new Promise((resolve,reject)=>{tx.oncomplete=resolve;tx.onerror=()=>reject(tx.error??new Error('Không ghi được dữ liệu.'));tx.onabort=()=>reject(tx.error??new Error('Đã hủy lưu.'))});
  promise.catch(()=>{});return promise;
}
async function transaction(db,stores,mode,fn){
  const tx=db.transaction(stores,mode),complete=done(tx);
  try{const value=await fn(tx);await complete;return value}
  catch(error){try{tx.abort()}catch(_){}await complete.catch(()=>{});if(error?.name==='ConstraintError')fail('Tên này đã tồn tại.');if(error?.name==='QuotaExceededError')fail('Thiết bị không đủ dung lượng lưu chương.');throw error}
}
export async function openDB(name='lxmanhwa-web-series-v1'){
  if(!globalThis.indexedDB)fail('Trình duyệt không hỗ trợ IndexedDB.');
  return new Promise((resolve,reject)=>{
    let blocked=false;const req=indexedDB.open(name,1);
    req.onupgradeneeded=()=>{
      const db=req.result,series=db.createObjectStore('series',{keyPath:'id'}),chapters=db.createObjectStore('chapters',{keyPath:'id'}),pages=db.createObjectStore('pages',{keyPath:['chapterId','index']});
      series.createIndex('byName','nameKey',{unique:true});chapters.createIndex('bySeries','seriesId');chapters.createIndex('bySeriesTitle',['seriesId','titleKey'],{unique:true});pages.createIndex('byChapter','chapterId');
    };
    req.onerror=()=>reject(req.error);
    req.onblocked=()=>{blocked=true;reject(new Error('Đóng các tab LX khác trước khi nâng cấp dữ liệu.'))};
    req.onsuccess=()=>{const db=req.result;db.onversionchange=()=>db.close();if(blocked)db.close();else resolve(db)};
  });
}
const summary=row=>({id:row.id,seriesId:row.seriesId,title:row.title,total:row.total,finished:row.finished,percent:row.total?Math.floor(100*row.finished/row.total):0,createdAt:row.createdAt,updatedAt:row.updatedAt});
export async function loadSeries(db){
  return transaction(db,['series'],'readonly',async tx=>(await request(tx.objectStore('series').getAll())).sort((a,b)=>compareComicNames(a.name,b.name)));
}
export async function createSeries(db,name){
  const normalized=displayTitle(name),record={id:uid(),name:normalized,nameKey:normalizeTitle(normalized),dictionary:validateDictionary(),createdAt:Date.now(),updatedAt:Date.now()};
  return transaction(db,['series'],'readwrite',async tx=>{
    const store=tx.objectStore('series');if(await request(store.index('byName').get(record.nameKey)))fail('Bộ truyện này đã tồn tại.');
    await request(store.add(record));return record;
  });
}
export async function updateDictionary(db,seriesId,dictionary){
  const checked=validateDictionary(dictionary);
  return transaction(db,['series'],'readwrite',async tx=>{
    const store=tx.objectStore('series'),row=await request(store.get(seriesId));if(!row)fail('Không tìm thấy bộ truyện.');
    const next={...row,dictionary:checked,updatedAt:Date.now()};await request(store.put(next));return next;
  });
}
export async function listChapters(db,seriesId){
  return transaction(db,['chapters'],'readonly',async tx=>(await request(tx.objectStore('chapters').index('bySeries').getAll(seriesId))).map(summary).sort((a,b)=>compareComicNames(a.title,b.title)));
}
export async function chapterTitleExists(db,seriesId,title,exceptId=null){
  return transaction(db,['chapters'],'readonly',async tx=>{
    const found=await request(tx.objectStore('chapters').index('bySeriesTitle').get([seriesId,normalizeTitle(title)]));return !!found&&found.id!==exceptId;
  });
}
export async function createChapter(db,seriesId,title,pages){
  const name=displayTitle(title),key=normalizeTitle(name);
  if(!Array.isArray(pages)||!pages.length||pages.length>LIMITS.images)fail('Chương phải chứa 1–600 ảnh.');
  if(await chapterTitleExists(db,seriesId,name))fail('Tên chương đã tồn tại.');
  let total=0;const prepared=[],seen=new Set();
  for(const p of pages){
    if(!(p?.original instanceof Blob))fail('Thiếu ảnh gốc.');
    total+=p.original.size;if(total>LIMITS.totalBytes)fail('Chương vượt giới hạn 512 MiB.');
    const name=safePath(p.name),normalized=name.toLowerCase();if(seen.has(normalized))fail('Tên ảnh bị trùng.');seen.add(normalized);
    const image=await inspectImage(p.original,name);
    if(p.width!=null&&p.width!==image.width||p.height!=null&&p.height!==image.height)fail('Kích thước ảnh gốc không khớp.');
    prepared.push({name,original:p.original,width:image.width,height:image.height});
  }
  prepared.sort((a,b)=>compareComicNames(a.name,b.name));
  const now=Date.now(),chapter={id:uid(),seriesId,title:name,titleKey:key,total:prepared.length,finished:0,createdAt:now,updatedAt:now};
  return transaction(db,['series','chapters','pages'],'readwrite',async tx=>{
    const series=tx.objectStore('series'),chapters=tx.objectStore('chapters'),pagesStore=tx.objectStore('pages');
    if(!await request(series.get(seriesId)))fail('Không tìm thấy bộ truyện.');
    if(await request(chapters.index('bySeriesTitle').get([seriesId,key])))fail('Tên chương đã tồn tại.');
    await request(chapters.add(chapter));await Promise.all(prepared.map((p,index)=>request(pagesStore.add({chapterId:chapter.id,index,...p,preview:null,clean:null,blocks:[],complete:false}))));
    return summary(chapter);
  });
}
export async function getChapter(db,id){
  return transaction(db,['chapters','pages'],'readonly',async tx=>{
    const row=await request(tx.objectStore('chapters').get(id));if(!row)fail('Không tìm thấy chương.');
    const pages=(await request(tx.objectStore('pages').index('byChapter').getAll(id))).sort((a,b)=>a.index-b.index);
    if(pages.length!==row.total||pages.some((p,i)=>p.index!==i))fail('Chương lưu bị thiếu ảnh.');
    return {...summary({...row,finished:pages.filter(p=>p.complete===true&&p.preview instanceof Blob).length}),pages};
  });
}
export async function renameChapter(db,id,title){
  const name=displayTitle(title),key=normalizeTitle(name);
  return transaction(db,['chapters'],'readwrite',async tx=>{
    const store=tx.objectStore('chapters'),row=await request(store.get(id));if(!row)fail('Không tìm thấy chương.');
    const exists=await request(store.index('bySeriesTitle').get([row.seriesId,key]));if(exists&&exists.id!==id)fail('Tên chương đã tồn tại.');
    const next={...row,title:name,titleKey:key,updatedAt:Date.now()};await request(store.put(next));return summary(next);
  });
}
function checkedBlocks(blocks,page){
  if(!Array.isArray(blocks)||blocks.length>LIMITS.blocks)fail('Lớp chữ không hợp lệ.');
  const text=JSON.stringify(blocks);if(text.length>2*1024*1024)fail('Lớp chữ quá lớn.');
  const copy=JSON.parse(text);
  for(const b of copy){
    if(!b||typeof b!=='object'||Array.isArray(b)||!['x','y','w','h'].every(k=>Number.isFinite(b[k]))||b.x<0||b.y<0||b.w<=0||b.h<=0||b.x+b.w>page.width+0.01||b.y+b.h>page.height+0.01||typeof b.text!=='string'||b.text.length>8000||b.source!=null&&(typeof b.source!=='string'||b.source.length>8000))fail('Vùng chữ không hợp lệ.');
  }return copy;
}
/** Save one editable/flattened PNG result; explicit complete indicates review.
 * A null preview or clean clears that field, no originals can be changed. */
export async function savePage(db,chapterId,index,patch){
  if(!Number.isInteger(index)||index<0||!patch||typeof patch!=='object')fail('Trang không hợp lệ.');
  if(Object.keys(patch).some(k=>!['preview','clean','blocks','complete'].includes(k)))fail('Không được sửa ảnh gốc trong kết quả.');
  const before=await transaction(db,['pages'],'readonly',tx=>request(tx.objectStore('pages').get([chapterId,index])));
  if(!before)fail('Không tìm thấy trang.');
  const checked={};
  for(const key of ['preview','clean']){
    if(!(key in patch))continue;const blob=patch[key];
    if(blob===null){checked[key]=null;continue}
    if(!(blob instanceof Blob))fail('Kết quả phải là PNG.');
    const image=await inspectImage(blob,key+'.png',LIMITS.resultBytes);
    if(image.width!==before.width||image.height!==before.height)fail('Kích thước kết quả không giống ảnh gốc.');
    checked[key]=blob;
  }
  if('blocks'in patch)checked.blocks=checkedBlocks(patch.blocks,before);
  if('complete'in patch&&typeof patch.complete!=='boolean')fail('Trạng thái hoàn tất không hợp lệ.');
  return transaction(db,['chapters','pages'],'readwrite',async tx=>{
    const chapters=tx.objectStore('chapters'),pages=tx.objectStore('pages'),row=await request(chapters.get(chapterId)),old=await request(pages.get([chapterId,index]));
    if(!row||!old||old.width!==before.width||old.height!==before.height)fail('Trang đã thay đổi hoặc bị thiếu.');
    const next={...old,...checked};next.complete='complete'in patch?patch.complete:(Object.keys(checked).length?false:old.complete);
    if(next.complete&&!(next.preview instanceof Blob))fail('Cần ảnh dịch trước khi đánh dấu hoàn tất.');
    await request(pages.put(next));
    const finished=row.finished+Number(next.complete)-Number(old.complete===true);
    if(finished<0||finished>row.total)fail('Tiến độ không hợp lệ.');
    const updated={...row,finished,updatedAt:Date.now()};await request(chapters.put(updated));return summary(updated);
  });
}

// ===== Bounded ZIP / image validation =====
const CRC_TABLE=Uint32Array.from({length:256},(_,v)=>{let c=v;for(let i=0;i<8;i++)c=c&1?(c>>>1)^0xedb88320:c>>>1;return c>>>0});
export function crc32(bytes){let c=0xffffffff;for(const b of bytes)c=CRC_TABLE[(c^b)&255]^(c>>>8);return (c^0xffffffff)>>>0}
const view=bytes=>new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
const u16=(b,o)=>view(b).getUint16(o,true),u32=(b,o)=>view(b).getUint32(o,true),u32be=(b,o)=>view(b).getUint32(o,false);
const ascii=(b,o,n)=>String.fromCharCode(...b.subarray(o,o+n));
const equal=(a,b)=>a.length===b.length&&a.every((v,i)=>v===b[i]);
const bytesOf=async blob=>new Uint8Array(await blob.arrayBuffer());
const slice=async(blob,a,b)=>bytesOf(blob.slice(a,b));
const kind=name=>/\.png$/iu.test(name)?'png':/\.jpe?g$/iu.test(name)?'jpeg':/\.webp$/iu.test(name)?'webp':null;
const isArchive=name=>/\.(zip|cbz)$/iu.test(name);
function safePath(value){
  if(typeof value!=='string'||!value||value.length>1024||/[\\:\u0000-\u001f\u007f]/u.test(value)||value.startsWith('/'))fail('Tên tệp không an toàn.');
  const path=value.replace(/\/$/u,'');
  if(!path||path.split('/').some(p=>!p||p==='.'||p==='..'))fail('Tên tệp không an toàn.');
  return value.normalize('NFC');
}
function dimensions(width,height){
  if(!Number.isInteger(width)||!Number.isInteger(height)||width<1||height<1||width>LIMITS.axis||height>LIMITS.axis||width*height>LIMITS.pixels)fail('Ảnh vượt giới hạn kích thước 25 MP.');
  return {width,height};
}
function pngInfo(b){
  if(b.length<45||!equal(b.subarray(0,8),[137,80,78,71,13,10,26,10]))fail('PNG không hợp lệ.');
  let pos=8,idat=false,dims=null,chunks=0;
  while(pos+12<=b.length&&++chunks<=100000){
    const len=u32be(b,pos),type=ascii(b,pos+4,4),end=pos+12+len;
    if(end>b.length||crc32(b.subarray(pos+4,end-4))!==u32be(b,end-4))fail('PNG bị hỏng (CRC).');
    if(!dims){
      if(type!=='IHDR'||len!==13)fail('PNG thiếu IHDR.');
      dims=dimensions(u32be(b,pos+8),u32be(b,pos+12));
      const allowed={0:[1,2,4,8,16],2:[8,16],3:[1,2,4,8],4:[8,16],6:[8,16]};
      if(!allowed[b[pos+17]]?.includes(b[pos+16])||b[pos+18]!==0||b[pos+19]!==0||b[pos+20]>1)fail('PNG không hợp lệ.');
    }else if(type==='IHDR'||type==='acTL')fail('Chỉ hỗ trợ ảnh PNG tĩnh.');
    if(type==='IDAT')idat=true;
    if(type==='IEND'){
      if(len!==0||!idat||end!==b.length)fail('PNG thiếu dữ liệu.');return dims;
    }
    pos=end;
  }fail('PNG không kết thúc hợp lệ.');
}
function jpegInfo(b){
  if(b.length<4||b[0]!==0xff||b[1]!==0xd8||b.at(-2)!==0xff||b.at(-1)!==0xd9)fail('JPEG không hợp lệ.');
  let pos=2,dims=null;
  const d=view(b);
  while(pos<b.length-2){
    if(b[pos++]!==0xff)fail('JPEG không hợp lệ.');
    while(b[pos]===0xff)pos++;
    const marker=b[pos++];
    if(marker===0xda){
      if(!dims||pos+2>b.length)fail('JPEG thiếu khung ảnh.');
      const len=d.getUint16(pos,false);if(len<2||pos+len>b.length-2)fail('JPEG thiếu dữ liệu.');return dims;
    }
    if(marker===0xd9||marker===0||pos+2>b.length)fail('JPEG không hợp lệ.');
    if(marker===0x01||marker>=0xd0&&marker<=0xd7)continue;
    const len=d.getUint16(pos,false);
    if(len<2||pos+len>b.length)fail('JPEG bị cắt.');
    if([0xc0,0xc1,0xc2,0xc3,0xc5,0xc6,0xc7,0xc9,0xca,0xcb,0xcd,0xce,0xcf].includes(marker)){
      if(len<8)fail('JPEG thiếu kích thước.');
      dims=dimensions(d.getUint16(pos+5,false),d.getUint16(pos+3,false));
    }pos+=len;
  }fail('JPEG thiếu dữ liệu ảnh.');
}
function webpInfo(b){
  if(b.length<20||ascii(b,0,4)!=='RIFF'||ascii(b,8,4)!=='WEBP'||u32(b,4)+8!==b.length)fail('WEBP không hợp lệ.');
  let pos=12,canvas=null,frame=null;
  while(pos+8<=b.length){
    const tag=ascii(b,pos,4),size=u32(b,pos+4),p=pos+8;
    if(p+size>b.length)fail('WEBP bị cắt.');
    if(tag==='VP8X'){
      if(size!==10||(b[p]&2))fail('Chỉ hỗ trợ WEBP tĩnh.');
      const n24=a=>b[a]|b[a+1]<<8|b[a+2]<<16;canvas=dimensions(n24(p+4)+1,n24(p+7)+1);
    }else if(tag==='VP8 '){
      if(size<10||!equal(b.subarray(p+3,p+6),[0x9d,1,0x2a]))fail('WEBP không hợp lệ.');
      frame=dimensions(u16(b,p+6)&0x3fff,u16(b,p+8)&0x3fff);
    }else if(tag==='VP8L'){
      if(size<5||b[p]!==0x2f)fail('WEBP không hợp lệ.');
      const bits=u32(b,p+1);frame=dimensions((bits&0x3fff)+1,((bits>>>14)&0x3fff)+1);
    }else if(tag==='ANIM'||tag==='ANMF')fail('Chỉ hỗ trợ WEBP tĩnh.');
    pos=p+size+(size&1);
  }
  if(pos!==b.length||!frame||canvas&&(canvas.width!==frame.width||canvas.height!==frame.height))fail('WEBP thiếu dữ liệu.');
  return canvas??frame;
}
export async function inspectImage(blob,name,max=LIMITS.imageBytes){
  if(!(blob instanceof Blob)||blob.size<4||blob.size>max)fail('Ảnh quá lớn hoặc không hợp lệ.');
  const type=kind(name);if(!type)fail('Chỉ hỗ trợ PNG, JPG/JPEG và WEBP.');
  const b=await bytesOf(blob),result=type==='png'?pngInfo(b):type==='jpeg'?jpegInfo(b):webpInfo(b);
  // Native decoder also detects damaged compressed pixel data on browser.
  // Header dimensions remain authoritative (EXIF may orient a JPEG display).
  if(typeof globalThis.createImageBitmap==='function'){
    let bitmap;
    try{bitmap=await createImageBitmap(blob);if(!bitmap.width||!bitmap.height)fail('Ảnh không đọc được.')}
    catch(_){fail('Ảnh không giải mã được.')}
    finally{bitmap?.close()}
  }
  return {...result,type};
}
function decodeName(raw){
  try{return safePath(new TextDecoder('utf-8',{fatal:true}).decode(raw))}
  catch(_){fail('ZIP chứa tên tệp không hợp lệ (cần UTF-8).')}
}
const flagsAllowed=(flags,method)=>(flags&~(0x800|0x8|(method===8?0x6:0)))===0;
/** Read ZIP central directory and verify every local record before extracting. */
async function directoryFor(archive){
  if(!(archive instanceof Blob)||archive.size<22||archive.size>LIMITS.archiveBytes)fail('ZIP/CBZ vượt 512 MiB hoặc không hợp lệ.');
  const tailStart=Math.max(0,archive.size-65557),tail=await slice(archive,tailStart,archive.size);
  let end=-1;
  for(let i=tail.length-22;i>=0;i--)if(u32(tail,i)===0x06054b50&&i+22+u16(tail,i+20)===tail.length){end=i;break}
  if(end<0||u16(tail,end+4)||u16(tail,end+6))fail('ZIP không hợp lệ hoặc chia nhiều phần.');
  const count=u16(tail,end+10),centralSize=u32(tail,end+12),centralOffset=u32(tail,end+16);
  if(!count||count>LIMITS.entries||count!==u16(tail,end+8)||centralSize>4*1024*1024||centralOffset+centralSize!==tailStart+end)fail('ZIP64 hoặc bảng ZIP không được hỗ trợ.');
  const central=await slice(archive,centralOffset,centralOffset+centralSize),entries=[],seen=new Set();
  let pos=0,total=0;
  for(let i=0;i<count;i++){
    if(pos+46>central.length||u32(central,pos)!==0x02014b50)fail('ZIP central directory lỗi.');
    const flags=u16(central,pos+8),method=u16(central,pos+10),crc=u32(central,pos+16),packed=u32(central,pos+20),size=u32(central,pos+24);
    const nlen=u16(central,pos+28),extra=u16(central,pos+30),comment=u16(central,pos+32),external=u32(central,pos+38),offset=u32(central,pos+42),next=pos+46+nlen+extra+comment;
    if(!nlen||next>central.length||u16(central,pos+34)!==0||![0,8].includes(method)||!flagsAllowed(flags,method)||offset===0xffffffff||packed===0xffffffff||size===0xffffffff||size>LIMITS.imageBytes||size>packed*300+4096||method===0&&packed!==size)fail('ZIP chứa mục không an toàn, mã hóa hoặc nén không hỗ trợ.');
    const nameBytes=central.slice(pos+46,pos+46+nlen),name=decodeName(nameBytes),mode=(external>>>16)&0xf000;
    if(mode&&mode!==0x8000&&mode!==0x4000)fail('Không hỗ trợ liên kết hoặc mục ZIP đặc biệt.');
    const dir=name.endsWith('/');
    if(mode===0x4000&&!dir||dir&&size!==0)fail('Thư mục ZIP không hợp lệ.');
    const key=name.replace(/\/$/u,'').toLowerCase();if(seen.has(key))fail('ZIP chứa tên tệp trùng.');seen.add(key);
    total+=size;if(total>LIMITS.totalBytes)fail('ZIP giải nén vượt 512 MiB.');
    entries.push({name,nameBytes,flags,method,crc,packed,size,offset,dir});pos=next;
  }
  if(pos!==central.length)fail('ZIP central directory lỗi.');
  for(const e of entries){
    if(e.offset+30>centralOffset)fail('ZIP local header lỗi.');
    const local=await slice(archive,e.offset,e.offset+30);
    if(u32(local,0)!==0x04034b50||u16(local,6)!==e.flags||u16(local,8)!==e.method)fail('ZIP local header không khớp.');
    const nlen=u16(local,26),extra=u16(local,28),start=e.offset+30+nlen+extra,end=start+e.packed;
    if(nlen!==e.nameBytes.length||end>centralOffset||!equal(await slice(archive,e.offset+30,e.offset+30+nlen),e.nameBytes))fail('ZIP đường dẫn/kích thước không khớp.');
    const h=[u32(local,14),u32(local,18),u32(local,22)],actual=[e.crc,e.packed,e.size];
    if(e.flags&8){
      if(h.some((v,i)=>v!==0&&v!==actual[i]))fail('ZIP descriptor không khớp.');
      const desc=await slice(archive,end,Math.min(end+16,centralOffset));
      const matches=off=>desc.length>=off+12&&[u32(desc,off),u32(desc,off+4),u32(desc,off+8)].every((v,i)=>v===actual[i]);
      if(desc.length>=16&&u32(desc,0)===0x08074b50&&matches(4))e.end=end+16;
      else if(matches(0))e.end=end+12;
      else fail('ZIP descriptor không hợp lệ.');
    }else{if(!equal(h,actual))fail('ZIP CRC/kích thước local không khớp.');e.end=end}
    e.start=start;
  }
  const ordered=[...entries].sort((a,b)=>a.offset-b.offset);
  if(ordered.some((e,i)=>i>0&&e.offset<ordered[i-1].end))fail('Mục ZIP chồng lấn.');
  return entries;
}
async function uncompress(archive,entry){
  const compressed=archive.slice(entry.start,entry.start+entry.packed);let result;
  if(entry.method===0)result=compressed;
  else{
    if(typeof DecompressionStream!=='function')fail('Trình duyệt chưa hỗ trợ ZIP deflate.');
    const reader=compressed.stream().pipeThrough(new DecompressionStream('deflate-raw')).getReader(),parts=[];
    let count=0;
    try{
      while(true){const {done,value}=await reader.read();if(done)break;count+=value.length;if(count>entry.size||count>LIMITS.imageBytes){await reader.cancel();fail('ZIP giải nén vượt kích thước khai báo.')}parts.push(value)}
      result=new Blob(parts);
    }catch(e){try{await reader.cancel()}catch(_){}throw e}
    finally{reader.releaseLock()}
  }
  if(result.size!==entry.size||crc32(await bytesOf(result))!==entry.crc)fail('Ảnh trong ZIP bị hỏng (CRC/kích thước).');
  return result;
}
/** Safe stored/deflate ZIP/CBZ, natural order, immutable original file blobs. */
export async function readComicArchive(archive){
  const entries=await directoryFor(archive),images=entries.filter(e=>!e.dir&&kind(e.name)&&!e.name.startsWith('__MACOSX/'));
  if(!images.length||images.length>LIMITS.images)fail('ZIP phải chứa 1–600 ảnh.');
  images.sort((a,b)=>compareComicNames(a.name,b.name));
  const pages=[];
  for(const e of images){const original=await uncompress(archive,e),{width,height,type}=await inspectImage(original,e.name);pages.push({name:e.name,original:original.slice(0,original.size,'image/'+type),width,height})}
  return pages;
}
/** One ZIP/CBZ or many image files. Reject mixing, preserve original bytes. */
export async function importFiles(files){
  const all=Array.from(files??[]);
  if(!all.length||all.length>LIMITS.images||all.some(f=>!(f instanceof Blob)||typeof f.name!=='string'))fail('Hãy chọn 1–600 ảnh hoặc một ZIP/CBZ.');
  if(all.some(f=>isArchive(f.name))){if(all.length!==1||!isArchive(all[0].name))fail('Chỉ nhập một ZIP/CBZ mỗi lần.');return readComicArchive(all[0])}
  let total=0;const seen=new Set(),pages=[];
  for(const f of all){
    const name=safePath(f.webkitRelativePath||f.name);if(seen.has(name.toLowerCase()))fail('Tên ảnh bị trùng.');seen.add(name.toLowerCase());
    total+=f.size;if(total>LIMITS.totalBytes)fail('Chương vượt 512 MiB.');
    const {width,height,type}=await inspectImage(f,name);pages.push({name,original:f.slice(0,f.size,'image/'+type),width,height});
  }return pages.sort((a,b)=>compareComicNames(a.name,b.name));
}
// ZIP32 stored output; don't concatenate all image bytes into one buffer.
function header(size,fill){
  const bytes=new Uint8Array(size),d=view(bytes);fill((o,v)=>d.setUint16(o,v,true),(o,v)=>d.setUint32(o,v,true));return bytes;
}
export async function buildChapterZip(pages){
  if(!Array.isArray(pages)||pages.length<1||pages.length>LIMITS.images)fail('Chương không hợp lệ.');
  const locals=[],central=[];let offset=0,total=0;
  for(let i=0;i<pages.length;i++){
    const p=pages[i];
    if(p.complete!==true||!(p.preview instanceof Blob))fail('Chỉ tải cả chương khi mọi trang hoàn tất.');
    if(p.preview.size>LIMITS.resultBytes)fail('Ảnh kết quả quá lớn.');
    const b=await bytesOf(p.preview),dims=pngInfo(b);
    if(dims.width!==p.width||dims.height!==p.height)fail('Ảnh dịch không đúng kích thước gốc.');
    total+=b.length;if(total>LIMITS.totalBytes)fail('Chương xuất vượt 512 MiB.');
    const name=new TextEncoder().encode(String(i+1).padStart(3,'0')+'.png'),crc=crc32(b),len=b.length;
    const local=header(30,(s,l)=>{l(0,0x04034b50);s(4,20);s(6,0x800);s(12,0x21);l(14,crc);l(18,len);l(22,len);s(26,name.length)});
    const record=header(46,(s,l)=>{l(0,0x02014b50);s(4,20);s(6,20);s(8,0x800);s(14,0x21);l(16,crc);l(20,len);l(24,len);s(28,name.length);l(42,offset)});
    locals.push(local,name,p.preview);central.push(record,name);offset+=local.length+name.length+len;
  }
  const centralSize=central.reduce((n,x)=>n+x.length,0);
  const footer=header(22,(s,l)=>{l(0,0x06054b50);s(8,pages.length);s(10,pages.length);l(12,centralSize);l(16,offset)});
  return new Blob([...locals,...central,footer],{type:'application/zip'});
}
export async function exportChapter(db,id,{extension='cbz'}={}){
  if(!['zip','cbz'].includes(extension))fail('Định dạng ZIP/CBZ không hợp lệ.');
  const chapter=await getChapter(db,id);if(chapter.percent!==100)fail('Chỉ tải cả chương khi mọi trang đã hoàn tất.');
  const blob=await buildChapterZip(chapter.pages);
  const name=chapter.title.replace(/[\\/:*?"<>|\u0000-\u001f]/gu,'_')+'_VI.'+extension;
  return {blob,name};
}
