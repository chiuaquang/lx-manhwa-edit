/** Local browser font library. Real SFNT cmap validation and FontFace registration.
 * No font blob leaves this device. Only TTF/OTF and bounded ZIP are supported.
 */
export const FONT_LIMITS=Object.freeze({fontBytes:16*1024*1024,archiveBytes:64*1024*1024,expandedBytes:64*1024*1024,libraryBytes:128*1024*1024,files:64,entries:512,depth:2});
export const BUILTIN_FONTS=Object.freeze([
  {id:'patrick-hand',name:'Patrick Hand',family:'Patrick Hand',url:'/static/fonts/PatrickHand-Regular.ttf',category:'manhwa',format:'TTF',builtin:true},
  {id:'bangers',name:'Bangers',family:'Bangers',url:'/static/fonts/Bangers-Regular.ttf',category:'manga',format:'TTF',builtin:true},
  {id:'nunito-black-italic',name:'Nunito Black Italic',family:'Nunito Black Italic',url:'/static/fonts/Nunito-BlackItalic.ttf',category:'manga',format:'TTF',builtin:true},
]);
const fail=message=>{throw new Error(message)};
const view=b=>new DataView(b.buffer,b.byteOffset,b.byteLength);
const le16=(b,o)=>view(b).getUint16(o,true),le32=(b,o)=>view(b).getUint32(o,true);
const be16=(b,o)=>view(b).getUint16(o,false),be32=(b,o)=>view(b).getUint32(o,false);
const tag=(b,o)=>String.fromCharCode(...b.subarray(o,o+4));
const bytesOf=async b=>new Uint8Array(await b.arrayBuffer());
const take=async(b,a,z)=>bytesOf(b.slice(a,z));
const equal=(a,b)=>a.length===b.length&&a.every((v,i)=>v===b[i]);
const fontKind=name=>/\.ttf$/iu.test(name)?'TTF':/\.otf$/iu.test(name)?'OTF':null;
const isZip=name=>/\.zip$/iu.test(name);
const VI=Object.freeze([...new Set([
  ...'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZđĐ',
  ...[...'aăâeêioôơuưyAĂÂEÊIOÔƠUƯY'].flatMap(base=>['','\u0300','\u0301','\u0303','\u0309','\u0323'].map(tone=>(base+tone).normalize('NFC'))),
])]);
export function vietnameseCharacters(){return [...VI]}
function mergeRanges(ranges){
  ranges.sort((a,b)=>a[0]-b[0]||a[1]-b[1]);const out=[];
  for(const r of ranges){const last=out.at(-1);if(last&&r[0]<=last[1]+1)last[1]=Math.max(last[1],r[1]);else out.push([...r])}
  return out;
}
function hasCP(ranges,cp){
  let lo=0,hi=ranges.length-1;
  while(lo<=hi){const mid=(lo+hi)>>>1,r=ranges[mid];if(cp<r[0])hi=mid-1;else if(cp>r[1])lo=mid+1;else return true}
  return false;
}
export function supportsText(font,text){
  if(!Array.isArray(font?.ranges)||typeof text!=='string')return false;
  return [...text.normalize('NFC')].every(c=>/[\r\n\t]/u.test(c)||hasCP(font.ranges,c.codePointAt(0)));
}
function coverage(ranges){
  const missing=VI.filter(c=>!hasCP(ranges,c.codePointAt(0)));
  return {vietnamese:missing.length===0,matched:VI.length-missing.length,total:VI.length,missing};
}
function mapRuns(first,last,glyph,numGlyphs,ranges){
  let start=-1;
  for(let cp=first;cp<=last;cp++){
    const g=glyph(cp);
    if(g<0||g>=numGlyphs)fail('cmap chỉ tới glyph không hợp lệ.');
    if(g!==0){if(start<0)start=cp}
    else if(start>=0){ranges.push([start,cp-1]);start=-1}
  }
  if(start>=0)ranges.push([start,last]);
}
/** Parse Unicode cmap formats 4/12/13 plus 0/6/10. A mapping to glyph 0 is
 * missing, not a character; every referenced glyph ID must be in maxp bounds. */
function cmapRanges(table,numGlyphs){
  if(table.length<4||be16(table,0)!==0)fail('Bảng cmap không hợp lệ.');
  const count=be16(table,2);
  if(count<1||count>64||4+count*8>table.length)fail('Bảng cmap không hợp lệ.');
  const ranges=[],seen=new Set();let found=false;
  for(let i=0;i<count;i++){
    const o=4+i*8,platform=be16(table,o),encoding=be16(table,o+2),off=be32(table,o+4);
    if(!(platform===0||platform===3&&(encoding===1||encoding===10)))continue;
    if(off+2>table.length||off<4+count*8)fail('Bảng cmap bị cắt.');
    if(seen.has(off))continue;seen.add(off);
    const format=be16(table,off);
    if(![0,4,6,10,12,13].includes(format))continue;
    const long=format>=10;
    if(off+(long?8:4)>table.length)fail('Bảng cmap bị cắt.');
    const length=long?be32(table,off+4):be16(table,off+2);
    if(length<6||off+length>table.length)fail('Bảng cmap bị cắt.');
    const b=table.subarray(off,off+length);
    if(format===0){
      if(b.length<262)fail('cmap 0 bị cắt.');
      mapRuns(0,255,cp=>b[6+cp],numGlyphs,ranges);
    }else if(format===6||format===10){
      if(b.length<(format===6?10:20))fail('cmap bị cắt.');
      const first=format===6?be16(b,6):be32(b,12),n=format===6?be16(b,8):be32(b,16),at=format===6?10:20;
      if(first+n>0x110000||at+n*2>b.length)fail('cmap không hợp lệ.');
      if(n)mapRuns(first,first+n-1,cp=>be16(b,at+(cp-first)*2),numGlyphs,ranges);
    }else if(format===4){
      if(b.length<16)fail('cmap 4 bị cắt.');
      const n2=be16(b,6),n=n2/2;
      if(!Number.isInteger(n)||n<1||16+8*n>b.length||be16(b,14+2*n)!==0)fail('cmap 4 không hợp lệ.');
      let previous=-1;
      for(let j=0;j<n;j++){
        const end=be16(b,14+j*2),start=be16(b,16+n*2+j*2),delta=be16(b,16+n*4+j*2),ro=16+n*6+j*2,offset=be16(b,ro);
        if(start>end||start<=previous)fail('cmap 4 chồng lấn.');
        previous=end;
        if(offset&&(ro+offset<16+n*8||ro+offset+(end-start)*2+2>b.length))fail('cmap 4 chỉ mục glyph ngoài bảng.');
        mapRuns(start,end,cp=>{
          if(!offset)return (cp+delta)&0xffff;
          const glyph=be16(b,ro+offset+(cp-start)*2);return glyph?(glyph+delta)&0xffff:0;
        },numGlyphs,ranges);
      }
      if(previous!==0xffff)fail('cmap 4 thiếu phân đoạn cuối.');
    }else{
      if(b.length<16)fail('cmap nhóm bị cắt.');
      const n=be32(b,12);if(n>100000||16+n*12>b.length)fail('cmap nhóm không hợp lệ.');
      let previous=-1;
      for(let j=0;j<n;j++){
        const p=16+j*12,start=be32(b,p),end=be32(b,p+4),g=be32(b,p+8);
        if(start>end||start<=previous||end>0x10ffff||g>=numGlyphs||format===12&&g+(end-start)>=numGlyphs)fail('cmap nhóm không hợp lệ.');
        previous=end;
        if(format===13){if(g)ranges.push([start,end])}
        else if(g||start<end)ranges.push([g?start:start+1,end]);
      }
    }found=true;
  }
  if(!found)fail('Font không có bảng Unicode cmap hỗ trợ.');
  return mergeRanges(ranges);
}
function fontName(table,fallback){
  if(!table||table.length<6)return fallback;
  const count=be16(table,2),base=be16(table,4);
  if(count>2048||6+count*12>table.length||base>table.length)return fallback;
  const choices=[];
  for(let i=0;i<count;i++){
    const p=6+i*12,platform=be16(table,p),language=be16(table,p+4),id=be16(table,p+6),length=be16(table,p+8),offset=base+be16(table,p+10);
    if(![1,4,16].includes(id)||!length||length>1024||offset+length>table.length)continue;
    let text;
    try{
      if(platform===0||platform===3){
        if(length%2)continue;text=new TextDecoder('utf-16be',{fatal:true}).decode(table.subarray(offset,offset+length));
      }else if(platform===1)text=new TextDecoder('macintosh').decode(table.subarray(offset,offset+length));
      else continue;
    }catch(_){continue}
    text=text.replace(/[\u0000-\u001f\u007f]/gu,'').trim();
    if(text)choices.push({text:text.slice(0,120),score:(id===4?40:id===16?30:20)+(platform===3?5:0)+(language===0x409?2:0)});
  }
  choices.sort((a,b)=>b.score-a.score);return choices[0]?.text||fallback;
}
/** Parse one real SFNT file. FontFace browser sanitizer is checked separately
 * before installation. TTC/WOFF/WOFF2 and executable content are rejected. */
export function inspectFontBytes(input,fileName='Font.ttf'){
  const b=input instanceof Uint8Array?input:new Uint8Array(input);
  if(b.length<12||b.length>FONT_LIMITS.fontBytes)fail('Font quá lớn hoặc không hợp lệ.');
  const signature=be32(b,0),format=signature===0x00010000||signature===0x74727565?'TTF':signature===0x4f54544f?'OTF':null;
  if(!format||!fontKind(fileName))fail('Chỉ hỗ trợ TTF/OTF đúng định dạng.');
  const count=be16(b,4),dirEnd=12+count*16;
  if(count<1||count>128||dirEnd>b.length)fail('Bảng font không hợp lệ.');
  const tables=new Map(),intervals=[];
  for(let i=0;i<count;i++){
    const p=12+i*16,name=tag(b,p),off=be32(b,p+8),length=be32(b,p+12);
    if(tables.has(name)||!/^[\x20-\x7e]{4}$/u.test(name)||off<dirEnd||off%4||off+length>b.length)fail('Bảng font bị lỗi hoặc trùng.');
    tables.set(name,b.subarray(off,off+length));if(length)intervals.push([off,off+length]);
  }
  intervals.sort((a,z)=>a[0]-z[0]);if(intervals.some((r,i)=>i&&r[0]<intervals[i-1][1]))fail('Bảng font chồng lấn.');
  const head=tables.get('head'),maxp=tables.get('maxp'),hhea=tables.get('hhea'),hmtx=tables.get('hmtx'),cmap=tables.get('cmap');
  if(!head||head.length<54||be32(head,12)!==0x5f0f3cf5||!maxp||maxp.length<6||!hhea||hhea.length<36||!hmtx||!cmap)fail('Font thiếu bảng bắt buộc.');
  const numGlyphs=be16(maxp,4),units=be16(head,18),metrics=be16(hhea,34);
  if(!numGlyphs||units<16||units>16384||!metrics||metrics>numGlyphs||hmtx.length<metrics*4+(numGlyphs-metrics)*2)fail('Thông số glyph không hợp lệ.');
  if(format==='TTF'){
    const loca=tables.get('loca'),glyf=tables.get('glyf'),kind=be16(head,50);
    if(!loca||!glyf||![0,1].includes(kind)||loca.length<(numGlyphs+1)*(kind?4:2))fail('Font TTF thiếu bảng glyph.');
    let last=0;for(let i=0;i<=numGlyphs;i++){const off=kind?be32(loca,i*4):be16(loca,i*2)*2;if(off<last||off>glyf.length)fail('Bảng loca font không hợp lệ.');last=off}
  }else if(!tables.get('CFF ')&&!tables.get('CFF2'))fail('Font OTF thiếu bảng CFF.');
  const ranges=cmapRanges(cmap,numGlyphs);
  if(!ranges.length)fail('Font không có ký tự Unicode sử dụng được.');
  return {name:fontName(tables.get('name'),fileName.split('/').at(-1).replace(/\.[^.]+$/u,'')),format,ranges,coverage:coverage(ranges),numGlyphs};
}
export async function inspectFont(blob,name){
  if(!(blob instanceof Blob)||blob.size>FONT_LIMITS.fontBytes)fail('Font vượt 16 MiB.');
  return inspectFontBytes(await bytesOf(blob),name);
}

// ===== ZIP scanner: nested directories and archives to depth 2 =====
const CRC=Uint32Array.from({length:256},(_,v)=>{let c=v;for(let i=0;i<8;i++)c=c&1?(c>>>1)^0xedb88320:c>>>1;return c>>>0});
const crc32=b=>{let c=0xffffffff;for(const x of b)c=CRC[(c^x)&255]^(c>>>8);return(c^0xffffffff)>>>0};
function safePath(value){
  if(typeof value!=='string'||!value||value.length>1024||value.startsWith('/')||/[\\:\u0000-\u001f\u007f]/u.test(value))fail('ZIP có đường dẫn không an toàn.');
  const name=value.replace(/\/$/u,'');if(!name||name.split('/').some(x=>!x||x==='.'||x==='..'))fail('ZIP có đường dẫn không an toàn.');
  return value.normalize('NFC');
}
function decodeName(b){try{return safePath(new TextDecoder('utf-8',{fatal:true}).decode(b))}catch(_){fail('ZIP có tên tệp không hợp lệ.')}}
const allowedFlags=(f,m)=>(f&~(0x800|8|(m===8?6:0)))===0;
async function zipDirectory(blob,budget){
  if(!(blob instanceof Blob)||blob.size<22||blob.size>FONT_LIMITS.archiveBytes)fail('ZIP font vượt 64 MiB hoặc không hợp lệ.');
  const base=Math.max(0,blob.size-65557),tail=await take(blob,base,blob.size);
  let eocd=-1;
  for(let p=tail.length-22;p>=0;p--)if(le32(tail,p)===0x06054b50&&p+22+le16(tail,p+20)===tail.length){eocd=p;break}
  if(eocd<0||le16(tail,eocd+4)||le16(tail,eocd+6))fail('ZIP không hợp lệ hoặc chia nhiều phần.');
  const count=le16(tail,eocd+10),size=le32(tail,eocd+12),offset=le32(tail,eocd+16);
  if(!count||count!==le16(tail,eocd+8)||budget.entries+count>FONT_LIMITS.entries||size>2*1024*1024||offset+size!==base+eocd)fail('ZIP64 hoặc quá nhiều mục ZIP.');
  budget.entries+=count;
  const central=await take(blob,offset,offset+size),entries=[],seen=new Set();let pos=0;
  for(let i=0;i<count;i++){
    if(pos+46>central.length||le32(central,pos)!==0x02014b50)fail('Bảng central ZIP hỏng.');
    const flags=le16(central,pos+8),method=le16(central,pos+10),crc=le32(central,pos+16),packed=le32(central,pos+20),expanded=le32(central,pos+24),n=le16(central,pos+28),
      extra=le16(central,pos+30),comment=le16(central,pos+32),external=le32(central,pos+38),local=le32(central,pos+42),end=pos+46+n+extra+comment;
    if(!n||end>central.length||le16(central,pos+34)||![0,8].includes(method)||!allowedFlags(flags,method)||local===0xffffffff||packed===0xffffffff||expanded===0xffffffff||
      expanded>FONT_LIMITS.archiveBytes||expanded>packed*300+4096||method===0&&packed!==expanded)fail('ZIP có mục mã hóa, nén không hỗ trợ hoặc zip bomb.');
    const nameBytes=central.slice(pos+46,pos+46+n),name=decodeName(nameBytes),mode=(external>>>16)&0xf000,dir=name.endsWith('/');
    if(mode&&mode!==0x8000&&mode!==0x4000||mode===0x4000&&!dir||dir&&expanded!==0)fail('ZIP có liên kết hoặc mục đặc biệt.');
    if(fontKind(name)&&expanded>FONT_LIMITS.fontBytes)fail('Font trong ZIP vượt 16 MiB.');
    const key=name.replace(/\/$/u,'').toLowerCase();if(seen.has(key))fail('ZIP có tên tệp trùng.');seen.add(key);
    budget.expanded+=expanded;if(budget.expanded>FONT_LIMITS.expandedBytes)fail('ZIP giải nén vượt 64 MiB.');
    entries.push({name,nameBytes,flags,method,crc,packed,expanded,local,dir});pos=end;
  }
  if(pos!==central.length)fail('Bảng central ZIP hỏng.');
  for(const e of entries){
    if(e.local+30>offset)fail('Bảng local ZIP hỏng.');
    const h=await take(blob,e.local,e.local+30),n=le16(h,26),extra=le16(h,28),start=e.local+30+n+extra,end=start+e.packed;
    if(le32(h,0)!==0x04034b50||le16(h,6)!==e.flags||le16(h,8)!==e.method||n!==e.nameBytes.length||end>offset||
      !equal(await take(blob,e.local+30,e.local+30+n),e.nameBytes))fail('Bảng local ZIP không khớp.');
    const values=[le32(h,14),le32(h,18),le32(h,22)],actual=[e.crc,e.packed,e.expanded];
    if(e.flags&8){
      if(values.some((v,i)=>v!==0&&v!==actual[i]))fail('ZIP descriptor không khớp.');
      const desc=await take(blob,end,Math.min(end+16,offset));
      const matches=p=>desc.length>=p+12&&[le32(desc,p),le32(desc,p+4),le32(desc,p+8)].every((v,i)=>v===actual[i]);
      if(desc.length>=16&&le32(desc,0)===0x08074b50&&matches(4))e.end=end+16;
      else if(matches(0))e.end=end+12;else fail('ZIP descriptor hỏng.');
    }else{if(!equal(values,actual))fail('ZIP CRC/kích thước không khớp.');e.end=end}
    e.start=start;
  }
  entries.sort((a,b)=>a.local-b.local);
  if(entries.some((e,i)=>i&&e.local<entries[i-1].end))fail('Mục ZIP chồng lấn.');
  return entries;
}
async function extractEntry(zip,e){
  const compressed=zip.slice(e.start,e.start+e.packed);let output;
  if(e.method===0)output=compressed;
  else{
    if(typeof DecompressionStream!=='function')fail('Trình duyệt không hỗ trợ ZIP deflate.');
    const reader=compressed.stream().pipeThrough(new DecompressionStream('deflate-raw')).getReader(),parts=[];let size=0;
    try{
      while(true){const {done,value}=await reader.read();if(done)break;size+=value.length;if(size>e.expanded||size>FONT_LIMITS.archiveBytes){await reader.cancel();fail('ZIP giải nén vượt giới hạn.')}parts.push(value)}
      output=new Blob(parts);
    }catch(err){try{await reader.cancel()}catch(_){}throw err}
    finally{reader.releaseLock()}
  }
  if(output.size!==e.expanded||crc32(await bytesOf(output))!==e.crc)fail('ZIP font bị hỏng (CRC/kích thước).');
  return output;
}
async function nestedFonts(zip,prefix,depth,budget){
  if(depth>FONT_LIMITS.depth)fail('ZIP lồng nhau quá sâu.');
  const entries=await zipDirectory(zip,budget),out=[];
  for(const e of entries){
    if(e.dir||e.name.startsWith('__MACOSX/'))continue;
    if(fontKind(e.name)){
      if(++budget.files>FONT_LIMITS.files)fail('Tối đa 64 font mỗi lần.');
      out.push({name:prefix+e.name,blob:await extractEntry(zip,e)});
    }else if(isZip(e.name)){
      out.push(...await nestedFonts(await extractEntry(zip,e),prefix+e.name+'/',depth+1,budget));
    }
  }return out;
}
/** Return actual nested font files as blobs; no filesystem extraction.
 * If one archive is unsafe, discard that archive entirely. */
export async function scanFontFiles(files){
  const all=Array.from(files??[]),budget={entries:0,expanded:0,files:0},found=[],errors=[];
  if(!all.length||all.length>FONT_LIMITS.files)fail('Chọn 1–64 font TTF, OTF hoặc ZIP.');
  for(const file of all){
    if(!(file instanceof Blob)||typeof file.name!=='string'){errors.push({name:'Font',error:'Tệp không hợp lệ.'});continue}
    try{
      const name=safePath(file.name);
      if(fontKind(name)){
        if(file.size>FONT_LIMITS.fontBytes||++budget.files>FONT_LIMITS.files)fail('Font vượt giới hạn nhập.');
        budget.expanded+=file.size;if(budget.expanded>FONT_LIMITS.expandedBytes)fail('Tổng font vượt 64 MiB.');
        found.push({name,blob:file});
      }else if(isZip(name)){
        const fonts=await nestedFonts(file,name+'/',0,budget);
        if(!fonts.length)fail('ZIP không chứa font TTF/OTF.');
        found.push(...fonts);
      }else fail('Chỉ hỗ trợ TTF, OTF và ZIP.');
    }catch(error){
      // Discard this archive, but retain consumed budget to bound repeated malformed inputs.
      errors.push({name:file.name,error:error.message||'Tệp không hợp lệ.'});
    }
  }
  return {found,errors};
}

// ===== IndexedDB + real FontFace loading =====
const req=r=>new Promise((resolve,reject)=>{r.onsuccess=()=>resolve(r.result);r.onerror=()=>reject(r.error??new Error('Không đọc được font.'))});
async function tx(db,stores,mode,fn){
  const t=db.transaction(stores,mode),done=new Promise((resolve,reject)=>{t.oncomplete=resolve;t.onabort=()=>reject(t.error??new Error('Đã hủy thao tác.'));t.onerror=()=>reject(t.error??new Error('Không lưu được font.'))});
  done.catch(()=>{});
  try{const result=await fn(t);await done;return result}
  catch(e){try{t.abort()}catch(_){}await done.catch(()=>{});if(e?.name==='QuotaExceededError')fail('Thiết bị không đủ dung lượng lưu font.');throw e}
}
export async function openFontDB(name='lxmanhwa-web-fonts-v1'){
  if(!globalThis.indexedDB)fail('Trình duyệt không hỗ trợ lưu font cục bộ.');
  return new Promise((resolve,reject)=>{
    let blocked=false;const r=indexedDB.open(name,1);
    r.onupgradeneeded=()=>{r.result.createObjectStore('fonts',{keyPath:'id'});r.result.createObjectStore('meta',{keyPath:'key'})};
    r.onerror=()=>reject(r.error);r.onblocked=()=>{blocked=true;reject(new Error('Đóng các tab LX khác trước khi nâng cấp font.'))};
    r.onsuccess=()=>{const db=r.result;db.onversionchange=()=>db.close();if(blocked)db.close();else resolve(db)};
  });
}
async function withDB(db,fn){const owned=!db,d=db??await openFontDB();try{return await fn(d)}finally{if(owned)d.close()}}
export async function listFonts(db){
  return withDB(db,d=>tx(d,['fonts','meta'],'readonly',async t=>{
    const rows=await req(t.objectStore('fonts').getAll()),selected=(await req(t.objectStore('meta').get('selected')))?.value??'patrick-hand';
    return rows.map(row=>({...row,selected:row.id===selected})).sort((a,b)=>a.name.localeCompare(b.name,'vi'));
  }));
}
const installed=new Map(),builtinCache=new Map();
async function checkFace(record,register){
  if(typeof globalThis.FontFace!=='function'||!globalThis.document?.fonts)return null;
  if(register&&installed.has(record.family))return installed.get(record.family);
  const face=new FontFace(record.family,await record.blob.arrayBuffer());
  try{await face.load()}catch(_){fail('Trình duyệt từ chối font (font bị lỗi hoặc không tương thích).')}
  if(register){document.fonts.add(face);installed.set(record.family,face)}
  return face;
}
/** Register a previously persisted imported font under opaque family ID. */
export async function registerImportedFont(record){
  if(!record||!/^LXImported_[a-f0-9]{64}$/u.test(record.family)||!(record.blob instanceof Blob))fail('Font đã lưu không hợp lệ.');
  await checkFace(record,true);return record;
}
export async function loadImportedFonts(db){
  const rows=await listFonts(db),out=[];
  for(const row of rows){
    try{await registerImportedFont(row);out.push(row)}
    catch(e){out.push({...row,registrationError:e.message})}
  }return out;
}
async function selectedId(db){
  return withDB(db,d=>tx(d,['meta'],'readonly',async t=>(await req(t.objectStore('meta').get('selected')))?.value??'patrick-hand'));
}
export async function selectedFont(db){
  const id=await selectedId(db);
  const built=BUILTIN_FONTS.find(f=>f.id===id);
  if(built)return builtinCache.get(id)??built;
  return (await listFonts(db)).find(f=>f.id===id)??null;
}
export async function chooseFont(id,db){
  const record=await withDB(db,d=>tx(d,['fonts'],'readonly',async t=>{
    const built=BUILTIN_FONTS.find(f=>f.id===id),found=built??await req(t.objectStore('fonts').get(id));
    if(!found)fail('Không tìm thấy font.');return builtinCache.get(id)??found;
  }));
  if(!record.builtin)await registerImportedFont(record);
  return withDB(db,d=>tx(d,['fonts','meta'],'readwrite',async t=>{
    if(!record.builtin&&!await req(t.objectStore('fonts').get(id)))fail('Font đã bị xóa.');
    await req(t.objectStore('meta').put({key:'selected',value:id}));return {...record,selected:true};
  }));
}
export async function removeFont(id,db){
  if(BUILTIN_FONTS.some(f=>f.id===id))fail('Không thể xóa font tích hợp.');
  const removed=await withDB(db,d=>tx(d,['fonts','meta'],'readwrite',async t=>{
    const fonts=t.objectStore('fonts'),meta=t.objectStore('meta'),row=await req(fonts.get(id));
    if(!row)return null;
    await req(fonts.delete(id));
    if((await req(meta.get('selected')))?.value===id)await req(meta.put({key:'selected',value:'patrick-hand'}));
    return row;
  }));
  if(removed&&installed.has(removed.family)){document.fonts.delete(installed.get(removed.family));installed.delete(removed.family)}
  return !!removed;
}
async function identity(blob,name){
  const parsed=await inspectFont(blob,name),hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await blob.arrayBuffer())),b=>b.toString(16).padStart(2,'0')).join('');
  return {...parsed,id:hash,family:'LXImported_'+hash,blob:blob.slice(0,blob.size,parsed.format==='TTF'?'font/ttf':'font/otf'),fileName:name,category:'imported',builtin:false,bytes:blob.size};
}
/** Detect candidates only. No storage changes before user selects Import.
 * Pass existing records in tests; browser UI defaults to actual local store. */
export async function prepareFontImport(files,{db,existing}={}){
  const previous=existing??await listFonts(db),seen=new Set(previous.map(f=>f.id)),{found,errors}=await scanFontFiles(files),candidates=[];
  for(const item of found){
    try{
      const record=await identity(item.blob,item.name);
      const duplicate=seen.has(record.id);
      if(!duplicate){await checkFace(record,false);seen.add(record.id)}
      candidates.push({...record,status:duplicate?'duplicate':record.coverage.vietnamese?'ready':'missing',warning:duplicate?'Font đã có trong thư viện.':record.coverage.vietnamese?'':'Font thiếu ký tự tiếng Việt.'});
    }catch(e){candidates.push({fileName:item.name,name:item.name,status:'invalid',error:e.message||'Font không hợp lệ.'})}
  }
  for(const e of errors)candidates.push({fileName:e.name,name:e.name,status:'invalid',error:e.error});
  return candidates;
}
/** Persist chosen blobs; duplicate hashes never replace existing records.
 * Re-validate blobs before committing, even if caller supplied candidate data. */
export async function commitFontImport(candidates,db){
  if(!Array.isArray(candidates)||candidates.length>FONT_LIMITS.files)fail('Tối đa 64 font mỗi lần.');
  const verified=[];let inputBytes=0;
  for(const candidate of candidates){
    if(!candidate||!(candidate.blob instanceof Blob))continue;
    inputBytes+=candidate.blob.size;if(inputBytes>FONT_LIMITS.expandedBytes)fail('Tổng font vượt 64 MiB.');
    const record=await identity(candidate.blob,candidate.fileName);
    await checkFace(record,false);verified.push({...record,createdAt:Date.now()});
  }
  const result=await withDB(db,d=>tx(d,['fonts'],'readwrite',async t=>{
    const store=t.objectStore('fonts'),rows=await req(store.getAll()),known=new Set(rows.map(r=>r.id));
    let size=rows.reduce((sum,r)=>sum+(r.bytes??r.blob.size),0),count=rows.length;const added=[],duplicates=[];
    for(const record of verified){
      if(known.has(record.id)){duplicates.push(record.name);continue}
      known.add(record.id);size+=record.bytes;count++;
      if(size>FONT_LIMITS.libraryBytes||count>FONT_LIMITS.files)fail('Thư viện tối đa 64 font và 128 MiB.');
      await req(store.add(record));added.push(record);
    }
    return {added,duplicates};
  }));
  for(const record of result.added)await registerImportedFont(record);
  return result;
}
export async function importFonts(files,db){
  const candidates=await prepareFontImport(files,{db});
  const selected=candidates.filter(c=>c.status==='ready'||c.status==='missing');
  return {...await commitFontImport(selected,db),candidates};
}
/** Fetch bundled SFNTs and compute badges from actual cmap, not assumptions. */
export async function loadBuiltinFonts(fonts=BUILTIN_FONTS){
  return Promise.all(fonts.map(async f=>{
    if(builtinCache.has(f.id))return builtinCache.get(f.id);
    try{
      const response=await fetch(f.url,{credentials:'same-origin',redirect:'error'});
      if(!response.ok)fail('Không tải được font tích hợp.');
      const blob=await response.blob(),checked=await inspectFont(blob,f.url.split('/').at(-1));
      const record={...checked,...f,blob,builtin:true};await checkFace(record,true);builtinCache.set(f.id,record);return record;
    }catch(e){return {...f,builtin:true,registrationError:e.message||'Không kiểm tra được font.'}}
  }));
}

// ===== SnowBear font library / separate import screen =====
const SAMPLE='TÔI LÀ NHÂN VẬT CHÍNH!\nẤ Ầ Ẩ Ẫ Ậ · Ế Ề Ể Ễ Ệ\nĐừng bỏ cuộc nhé!';
const els=(tag,cls,text)=>{
  const e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e;
};
function btn(label,cls,onClick){
  const button=els('button',cls,label);button.type='button';if(onClick)button.addEventListener('click',onClick);return button;
}
function badgeFor(font){
  if(font.registrationError||!font.coverage)return els('span','lx-font-badge lx-font-warn','Chưa xác minh font');
  return els('span','lx-font-badge '+(font.coverage.vietnamese?'lx-font-ok':'lx-font-warn'),
    (font.coverage.vietnamese?'✓ Tiếng Việt đầy đủ':'Thiếu ký tự tiếng Việt')+' · '+font.coverage.matched+'/'+font.coverage.total);
}
/**
 * Render actual font library. Parent owns page route via onBack and editor
 * uses onChoose(record) where record.family is registered in document.fonts.
 * Returns destroy()/refresh() so parent can dispose or reload safely.
 */
export async function openFonts(container,{onChoose=()=>{},onBack=()=>{},initialSelected,builtinFonts=BUILTIN_FONTS,db}={}){
  if(!(container instanceof Element))fail('Thiếu vùng thư viện font.');
  const root=els('section','lx-fonts');container.replaceChildren(root);
  let closed=false,mode='library',filter='all',query='',preview=SAMPLE,active=initialSelected??null,fonts=[],candidates=[],chosen=new Set(),working=false,notice='';
  const alive=()=>!closed&&root.parentNode===container;
  const setNotice=(text,error=false)=>{
    notice=text;const box=root.querySelector('.lx-font-status');if(box){box.textContent=text;box.classList.toggle('lx-font-error',error)}
  };
  const status=()=>{const e=els('div','lx-font-status',notice);e.setAttribute('role','status');e.setAttribute('aria-live','polite');return e};
  const heading=(title,subtitle,back)=>{
    const row=els('header','lx-font-heading'),arrow=btn('←','lx-font-back',back);arrow.setAttribute('aria-label','Quay lại');
    const copy=els('div','lx-font-heading-copy');copy.append(els('h2','',title),els('p','',subtitle));row.append(arrow,copy);return row;
  };
  async function refresh(){
    try{
      const [built,imported,stored]=await Promise.all([loadBuiltinFonts(builtinFonts),loadImportedFonts(db),selectedId(db)]);
      if(!alive())return;
      fonts=[...built,...imported];active=fonts.some(f=>f.id===active||f.family===active)?active:stored;
      if(mode==='library')renderLibrary();
    }catch(e){if(alive()){notice=e.message||'Không tải được thư viện font.';renderLibrary()}}
  }
  function renderGrid(grid){
    grid.replaceChildren();
    const list=fonts.filter(f=>(filter==='all'||filter==='imported'&&!f.builtin||filter===f.category)&&
      (!query||[f.name,f.fileName,f.family].filter(Boolean).some(s=>s.toLowerCase().includes(query))));
    if(!list.length){grid.append(els('p','lx-font-empty','Chưa có font phù hợp.'));return}
    for(const f of list){
      const selected=active===f.id||active===f.family,card=els('article','lx-font-card'+(selected?' lx-font-selected':''));
      const top=els('div','lx-font-card-heading'),label=els('div');
      label.append(els('h3','',f.name),els('p','lx-font-muted',(f.builtin?(f.category==='manhwa'?'Manhwa':'Manga'):'Đã nhập')+' · '+(f.format||'Font')));
      top.append(label);if(selected)top.append(els('span','lx-font-chip','✓ ĐÃ CHỌN'));card.append(top);
      const sample=els('div','lx-font-preview',preview);
      if(!f.registrationError&&f.coverage)sample.style.fontFamily='"'+f.family+'", sans-serif';
      sample.dataset.fontPreview=f.id;
      card.append(sample,badgeFor(f));
      const missing=els('p','lx-font-missing-text',f.coverage&&!supportsText(f,preview)?'Một số ký tự xem trước có thể dùng font thay thế.':'');
      missing.dataset.fontMissing=f.id;card.append(missing);
      if(f.registrationError)card.append(els('p','lx-font-error',f.registrationError));
      const actions=els('div','lx-font-card-actions'),use=btn(selected?'Đang dùng':'Dùng font','lx-font-primary',async()=>{
        if(working||f.registrationError||!f.coverage)return;
        if(!f.coverage.vietnamese&&!globalThis.confirm('Font thiếu một số ký tự tiếng Việt. Vẫn chọn font này?'))return;
        working=true;use.disabled=true;
        try{const saved=await chooseFont(f.id,db);active=saved.id;notice='Đã chọn '+f.name+'.';if(alive())renderLibrary();await onChoose({...f,...saved,selected:true})}
        catch(e){if(alive())setNotice(e.message,true)}
        finally{working=false;use.disabled=false}
      });
      use.disabled=!!f.registrationError||!f.coverage;actions.append(use);
      if(!f.builtin){
        const remove=btn('Xóa','lx-font-secondary',async()=>{
          if(working||!globalThis.confirm('Xóa font '+f.name+' khỏi thư viện trên thiết bị?'))return;
          working=true;try{await removeFont(f.id,db);if(active===f.id)active=null;notice='Đã xóa font.';await refresh()}
          catch(e){if(alive())setNotice(e.message,true)}finally{working=false}
        });actions.append(remove);
      }
      card.append(actions);grid.append(card);
    }
  }
  function renderLibrary(){
    if(!alive())return;mode='library';root.replaceChildren();
    root.append(heading('Thư viện fonts','Xem trước và chọn font theo bộ truyện',()=>onBack()));
    const add=btn('+ Nhập font từ thiết bị','lx-font-primary lx-font-import-button',()=>{mode='import';candidates=[];chosen.clear();notice='';renderImport()});
    root.append(add);
    const search=els('input','lx-font-input');search.type='search';search.placeholder='Tìm font...';search.value=query;search.setAttribute('aria-label','Tìm font');
    const filters=els('div','lx-font-filters');
    for(const [id,label] of [['all','Tất cả'],['manhwa','Manhwa'],['manga','Manga'],['imported','Đã nhập']]){
      const b=btn(label,'lx-font-filter'+(filter===id?' active':''),()=>{filter=id;for(const child of filters.children){child.classList.toggle('active',child===b);child.setAttribute('aria-pressed',child===b?'true':'false')}renderGrid(grid)});
      b.setAttribute('aria-pressed',filter===id?'true':'false');filters.append(b);
    }
    const sampleBox=els('label','lx-font-preview-label','Văn bản xem trước'),sampleInput=els('textarea','lx-font-input lx-font-sample');
    sampleInput.rows=3;sampleInput.maxLength=300;sampleInput.value=preview;sampleBox.append(sampleInput);
    const grid=els('div','lx-font-grid');
    search.addEventListener('input',()=>{query=search.value.trim().toLowerCase();renderGrid(grid)});
    sampleInput.addEventListener('input',()=>{
      preview=sampleInput.value;
      for(const node of grid.querySelectorAll('[data-font-preview]'))node.textContent=preview;
      for(const node of grid.querySelectorAll('[data-font-missing]')){
        const f=fonts.find(item=>item.id===node.dataset.fontMissing);node.textContent=f?.coverage&&!supportsText(f,preview)?'Một số ký tự xem trước có thể dùng font thay thế.':'';
      }
    });
    root.append(search,filters,sampleBox,status(),grid);renderGrid(grid);
  }
  function renderImport(){
    if(!alive())return;mode='import';root.replaceChildren();
    root.append(heading('Nhập font từ thiết bị','Thêm font TTF, OTF hoặc ZIP vào thư viện trên thiết bị.',()=>{if(working)return;mode='library';notice='';candidates=[];chosen.clear();renderLibrary()}));
    const input=els('input','lx-font-file');input.type='file';input.multiple=true;input.accept='.ttf,.otf,.zip,font/ttf,font/otf,application/zip';input.hidden=true;
    const drop=els('div','lx-font-drop');drop.append(els('span','lx-font-drop-icon','⇧'),els('strong','','Chọn TTF / OTF / ZIP'),els('small','','Tối đa 64 font, 16 MiB mỗi font. Hỗ trợ thư mục lồng trong ZIP.'));
    const select=btn('Chọn tệp','lx-font-primary',()=>input.click());select.disabled=working;drop.append(select,input);
    const scan=async files=>{
      if(working||!files?.length)return;
      working=true;chosen.clear();candidates=[];notice='Đang kiểm tra định dạng, ký tự và trùng lặp…';renderImport();
      try{
        const rows=await prepareFontImport(files,{db});if(!alive()||mode!=='import')return;
        candidates=rows;chosen=new Set(rows.map((c,i)=>c.status==='ready'?i:-1).filter(i=>i>=0));notice='Đã kiểm tra '+rows.length+' tệp.';
      }catch(e){notice=e.message||'Không kiểm tra được font.'}
      finally{working=false;if(alive()&&mode==='import')renderImport()}
    };
    input.addEventListener('change',()=>{const files=Array.from(input.files||[]);scan(files)});
    drop.addEventListener('dragover',e=>{e.preventDefault();if(!working)drop.classList.add('drag')});
    drop.addEventListener('dragleave',()=>drop.classList.remove('drag'));
    drop.addEventListener('drop',e=>{e.preventDefault();drop.classList.remove('drag');scan(Array.from(e.dataTransfer?.files||[]))});
    root.append(drop,status());
    const list=els('div','lx-font-detected');
    if(candidates.length){
      const valid=candidates.filter(c=>c.status==='ready').length,missing=candidates.filter(c=>c.status==='missing').length,duplicates=candidates.filter(c=>c.status==='duplicate').length,invalid=candidates.filter(c=>c.status==='invalid').length;
      list.append(els('h3','','Tệp phát hiện ('+candidates.length+')'),els('p','lx-font-muted',valid+' hợp lệ · '+missing+' thiếu tiếng Việt · '+duplicates+' trùng · '+invalid+' lỗi'));
    }
    const submit=btn('Nhập '+chosen.size+' font đã chọn','lx-font-primary lx-font-import-button',async()=>{
      if(!chosen.size||working)return;
      const selection=candidates.filter((_,i)=>chosen.has(i));working=true;notice='Đang lưu font trên thiết bị…';renderImport();
      try{
        const result=await commitFontImport(selection,db);notice='Đã nhập '+result.added.length+' font.'+(result.duplicates.length?' Bỏ qua '+result.duplicates.length+' font trùng.':'');
        mode='library';filter='imported';query='';candidates=[];chosen.clear();await refresh();
      }catch(e){notice=e.message||'Không lưu được font.';if(alive())renderImport()}
      finally{working=false;if(alive()&&mode==='import')renderImport()}
    });submit.disabled=working||!chosen.size;
    for(const [i,c] of candidates.entries()){
      const row=els('label','lx-font-candidate'),check=els('input');check.type='checkbox';check.checked=chosen.has(i);check.disabled=working||!['ready','missing'].includes(c.status);
      check.addEventListener('change',()=>{if(check.checked)chosen.add(i);else chosen.delete(i);submit.disabled=working||!chosen.size;submit.textContent='Nhập '+chosen.size+' font đã chọn'});
      const text=els('div','lx-font-candidate-copy');text.append(els('strong','',c.name),els('small','lx-font-muted',c.fileName));
      const msg=c.status==='ready'?'✓ Hợp lệ · Tiếng Việt '+c.coverage.matched+'/'+c.coverage.total:
        c.status==='duplicate'?'Đã nhập · Trùng font':c.status==='missing'?'Thiếu tiếng Việt · '+c.coverage.matched+'/'+c.coverage.total:c.error||'Font không hợp lệ.';
      text.append(els('span','lx-font-badge '+(c.status==='ready'?'lx-font-ok':'lx-font-warn'),msg));
      row.append(check,text);list.append(row);
    }
    root.append(list,submit);
  }
  renderLibrary();setNotice('Đang tải thư viện font…');
  await refresh();if(alive()&&notice==='Đang tải thư viện font…')setNotice('');
  return {destroy(){closed=true;root.remove()},refresh};
}
