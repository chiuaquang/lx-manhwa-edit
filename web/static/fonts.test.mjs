import assert from 'node:assert/strict';
import test from 'node:test';
import {readFile} from 'node:fs/promises';
import {deflateRawSync} from 'node:zlib';
import {
 inspectFontBytes,inspectFont,vietnameseCharacters,supportsText,scanFontFiles,
 prepareFontImport,openFontDB,listFonts,commitFontImport,chooseFont,removeFont,selectedFont,
} from './fonts.js';

async function bundled(relative){
  for(const base of ['../../backend/fonts/','../../../lx-domain/backend/fonts/']){
    try{return await readFile(new URL(base+relative,import.meta.url))}catch(_){}
  }
  throw new Error('Bundled font test fixture missing: '+relative);
}
const patrick=await bundled('patrickhand/PatrickHand-Regular.ttf');
const bangers=await bundled('bangers/Bangers-Regular.ttf');
const nunito=await bundled('nunito/Nunito-BlackItalic.ttf');
const file=(b,name)=>new File([b],name);
let otf=null;
try{otf=await readFile('/usr/share/fonts/opentype/urw-base35/NimbusMonoPS-Regular.otf')}catch(_){}
const vi=vietnameseCharacters();

test('real bundled fonts use actual Unicode cmap and cover Vietnamese',()=>{
  for(const [name,data] of [['PatrickHand-Regular.ttf',patrick],['Bangers-Regular.ttf',bangers],['Nunito-BlackItalic.ttf',nunito]]){
    const font=inspectFontBytes(data,name);
    assert.equal(font.format,'TTF');assert.equal(font.coverage.total,vi.length);
    assert.equal(font.coverage.matched,vi.length);assert.equal(font.coverage.vietnamese,true);
    assert.equal(supportsText(font,'TÔI LÀ NHÂN VẬT CHÍNH! Ấ Ầ Ẩ Ẫ Ậ Ế Ề Ể Ễ Ệ Ớ Ờ Ở Ỡ Ợ'),true);
    assert.equal(supportsText(font,'Chào\nĐứng dậy'),true);
    assert.equal(supportsText(font,'\u{10ffff}'),false);
  }
});
test('real CFF OTF is parsed, missing Vietnamese is measured not guessed', {skip:!otf},()=>{
  const font=inspectFontBytes(otf,'NimbusMonoPS-Regular.otf');
  assert.equal(font.format,'OTF');assert.equal(font.coverage.vietnamese,false);
  assert(font.coverage.matched>0);assert(font.coverage.missing.length>0);
  assert.equal(supportsText(font,font.coverage.missing[0]),false);
});
function locateTable(b,name){
  const count=b.readUInt16BE(4);
  for(let i=0;i<count;i++){const p=12+i*16;if(b.toString('ascii',p,p+4)===name)return p}
  throw new Error('table missing');
}
test('rejects nonfont, truncated, overlapping, broken cmap and glyph bounds',()=>{
  assert.throws(()=>inspectFontBytes(Buffer.from('not a font'),'bad.ttf'));
  assert.throws(()=>inspectFontBytes(patrick.subarray(0,200),'bad.ttf'));
  const overlap=Buffer.from(patrick),p=locateTable(overlap,'head'),q=locateTable(overlap,'cmap');
  overlap.writeUInt32BE(overlap.readUInt32BE(p+8),q+8);
  assert.throws(()=>inspectFontBytes(overlap,'bad.ttf'));
  const broken=Buffer.from(patrick),at=broken.readUInt32BE(locateTable(broken,'cmap')+8);
  broken.writeUInt32BE(0xfffffff0,at+8);
  assert.throws(()=>inspectFontBytes(broken,'bad.ttf'));
  const maxp=Buffer.from(patrick),maxpAt=maxp.readUInt32BE(locateTable(maxp,'maxp')+8);
  maxp.writeUInt16BE(0,maxpAt+4);
  assert.throws(()=>inspectFontBytes(maxp,'bad.ttf'));
});
const CRC=Uint32Array.from({length:256},(_,v)=>{let c=v;for(let i=0;i<8;i++)c=c&1?(c>>>1)^0xedb88320:c>>>1;return c>>>0});
function crc32(bytes){let c=0xffffffff;for(const b of bytes)c=CRC[(c^b)&255]^(c>>>8);return(c^0xffffffff)>>>0}
function zip(items,name='fonts.zip'){
  const locals=[],central=[];let offset=0;
  for(const item of items){
    const n=Buffer.from(item.name),localName=Buffer.from(item.localName??item.name),data=item.data??patrick,method=item.method??0,packed=method===8?deflateRawSync(data):data;
    const flags=(item.flags??0)|0x800|(item.descriptor?8:0),size=item.size??data.length,crc=(crc32(data)^(item.badCrc?1:0))>>>0;
    const local=Buffer.alloc(30);local.writeUInt32LE(0x04034b50);local.writeUInt16LE(20,4);local.writeUInt16LE(flags,6);local.writeUInt16LE(method,8);
    if(!item.descriptor){local.writeUInt32LE(crc,14);local.writeUInt32LE(packed.length,18);local.writeUInt32LE(size,22)}
    local.writeUInt16LE(localName.length,26);let desc=Buffer.alloc(0);
    if(item.descriptor){const signed=item.descriptor!=='unsigned',p=signed?4:0;desc=Buffer.alloc(signed?16:12);if(signed)desc.writeUInt32LE(0x08074b50);desc.writeUInt32LE(crc,p);desc.writeUInt32LE(packed.length,p+4);desc.writeUInt32LE(size,p+8)}
    const record=Buffer.alloc(46);record.writeUInt32LE(0x02014b50);record.writeUInt16LE(20,4);record.writeUInt16LE(20,6);record.writeUInt16LE(flags,8);record.writeUInt16LE(method,10);
    record.writeUInt32LE(crc,16);record.writeUInt32LE(packed.length,20);record.writeUInt32LE(size,24);record.writeUInt16LE(n.length,28);record.writeUInt32LE(item.attr??0,38);record.writeUInt32LE(item.offset??offset,42);
    locals.push(local,localName,packed,desc);central.push(record,n);offset+=local.length+localName.length+packed.length+desc.length;
  }
  const footer=Buffer.alloc(22);footer.writeUInt32LE(0x06054b50);footer.writeUInt16LE(items.length,8);footer.writeUInt16LE(items.length,10);footer.writeUInt32LE(central.reduce((n,b)=>n+b.length,0),12);footer.writeUInt32LE(offset,16);
  return file(new Blob([...locals,...central,footer]),name);
}
test('nested folders and nested ZIP stored/deflate with both descriptor types',async()=>{
  const inside=zip([{name:'inner/Bangers.ttf',data:bangers,method:8,descriptor:'unsigned'}],'inner.zip');
  const archive=zip([
    {name:'fonts/sub/Patrick.ttf',data:patrick,method:8,descriptor:'signed'},
    {name:'packed.zip',data:Buffer.from(await inside.arrayBuffer())},
    {name:'license.txt',data:Buffer.from('license')},
  ]);
  const {found,errors}=await scanFontFiles([archive]);
  assert.equal(errors.length,0);assert.equal(found.length,2);
  assert(found[0].name.endsWith('fonts/sub/Patrick.ttf'));assert(found[1].name.endsWith('packed.zip/inner/Bangers.ttf'));
  assert.deepEqual(Buffer.from(await found[0].blob.arrayBuffer()),patrick);
  assert.deepEqual(Buffer.from(await found[1].blob.arrayBuffer()),bangers);
});
test('reject ZIP traversal, symlink, encryption, duplicates, malformed CRC, bomb and overlapping entries',async()=>{
  const cases=[
    [{name:'../evil.ttf'}],[{name:'folder\\evil.ttf'}],[{name:'link.ttf',attr:0xa1ff0000}],
    [{name:'encrypted.ttf',flags:1}],[{name:'font.ttf'},{name:'FONT.TTF'}],[{name:'font.ttf',localName:'fake.ttf'}],
    [{name:'font.ttf',badCrc:true}],[{name:'font.ttf',method:8,size:64*1024*1024}],
    [{name:'font.ttf',method:8,data:Buffer.alloc(1024*1024),size:20}],
    [{name:'font.ttf',method:12}],[{name:'font.ttf'},{name:'other.ttf',offset:0}],
  ];
  for(const items of cases){const out=await scanFontFiles([zip(items)]);assert.equal(out.found.length,0,items[0].name);assert.equal(out.errors.length,1,items[0].name)}
  let nested=zip([{name:'deep.ttf'}]);
  for(let i=0;i<3;i++)nested=zip([{name:'inside.zip',data:Buffer.from(await nested.arrayBuffer())}]);
  const deep=await scanFontFiles([nested]);assert.equal(deep.found.length,0);assert.equal(deep.errors.length,1);
});
test('candidate discovery recognizes duplicate content, malformed files, true coverage and opaque family',async()=>{
  const existing=await prepareFontImport([file(patrick,'original.ttf')],{existing:[]});
  assert.equal(existing[0].status,'ready');
  assert.match(existing[0].family,/^LXImported_[a-f0-9]{64}$/);
  const list=await prepareFontImport([
    file(patrick,'renamed.ttf'),file(bangers,'new.ttf'),file(bangers,'same-again.ttf'),file(Buffer.from('fake'),'wrong.ttf'),
  ],{existing});
  assert.deepEqual(list.map(c=>c.status),['duplicate','ready','duplicate','invalid']);
  if(otf){const rows=await prepareFontImport([file(otf,'missing.otf')],{existing:[]});assert.equal(rows[0].status,'missing');assert(rows[0].coverage.missing.length>0)}
});
test('local IndexedDB persists selected font and deduplicates identical bytes', {skip:!globalThis.indexedDB},async()=>{
  const name='lx-font-test-'+crypto.randomUUID(),db=await openFontDB(name);
  try{
    const candidates=await prepareFontImport([file(patrick,'Patrick.ttf'),file(patrick,'same.ttf')],{db});
    const result=await commitFontImport(candidates.filter(c=>c.status==='ready'),db);assert.equal(result.added.length,1);
    const record=result.added[0];await chooseFont(record.id,db);assert.equal((await selectedFont(db)).id,record.id);
    const again=await prepareFontImport([file(patrick,'renamed.ttf')],{db});assert.equal(again[0].status,'duplicate');
    assert.equal((await listFonts(db)).length,1);await removeFont(record.id,db);assert.equal((await listFonts(db)).length,0);
    assert.equal((await selectedFont(db)).id,'patrick-hand');
  }finally{db.close();indexedDB.deleteDatabase(name)}
});
