import assert from 'node:assert/strict';
import test from 'node:test';
import { deflateRawSync } from 'node:zlib';
import {
  normalizeTitle, validateDictionary, promptFor, exactAfterSuccess,
  compareComicNames, inspectImage, importFiles, readComicArchive, crc32,
  buildChapterZip, openDB, loadSeries, createSeries, updateDictionary, listChapters,
  createChapter, getChapter, savePage, renameChapter, chapterTitleExists, exportChapter,
} from './series.js';

const red=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAMAAAADCAIAAADZSiLoAAAAEElEQVR4nGP8zwAFTAyYLAAdWwEFNX6VDAAAAABJRU5ErkJggg==','base64');
const blue=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAMAAAADCAIAAADZSiLoAAAAF0lEQVR4nGNkYPjPwMDAwMDAxAADCBYAG10BBdmz9y8AAAAASUVORK5CYII=','base64');
const green=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAMAAAADCAIAAADZSiLoAAAAEklEQVR4nGNkaGCAACYGBgwWAA54AIZ50QVPAAAAAElFTkSuQmCC','base64');
const file=(data,name)=>new File([data],name,{type:'image/png'});
const blob=data=>new Blob([data],{type:'image/png'});
const bytes=async b=>Buffer.from(await b.arrayBuffer());

/** Synthetic ZIP32 entry writer for hostile and ordinary fixtures. */
function makeZip(items){
  const locals=[],central=[];let offset=0;
  for(const spec of items){
    const name=Buffer.from(spec.name),localName=Buffer.from(spec.localName??spec.name),payload=spec.data??red,method=spec.method??0;
    const packed=method===8?deflateRawSync(payload):payload,flags=(spec.flags??0)|0x800|(spec.descriptor?8:0);
    const declared=spec.size??payload.length,crc=(crc32(payload)^(spec.badCrc?1:0))>>>0;
    const local=Buffer.alloc(30);local.writeUInt32LE(0x04034b50,0);local.writeUInt16LE(20,4);local.writeUInt16LE(flags,6);local.writeUInt16LE(method,8);
    if(!spec.descriptor){local.writeUInt32LE(crc,14);local.writeUInt32LE(packed.length,18);local.writeUInt32LE(declared,22)}
    local.writeUInt16LE(localName.length,26);
    let desc=Buffer.alloc(0);
    if(spec.descriptor){
      const signed=spec.descriptor!=='unsigned';desc=Buffer.alloc(signed?16:12);
      const o=signed?4:0;if(signed)desc.writeUInt32LE(0x08074b50,0);
      desc.writeUInt32LE(crc,o);desc.writeUInt32LE(packed.length,o+4);desc.writeUInt32LE(declared,o+8);
    }
    const record=Buffer.alloc(46);record.writeUInt32LE(0x02014b50,0);record.writeUInt16LE(20,4);record.writeUInt16LE(20,6);record.writeUInt16LE(flags,8);record.writeUInt16LE(method,10);
    record.writeUInt32LE(crc,16);record.writeUInt32LE(packed.length,20);record.writeUInt32LE(declared,24);record.writeUInt16LE(name.length,28);
    record.writeUInt32LE(spec.attributes??0,38);record.writeUInt32LE(spec.offset??offset,42);
    locals.push(local,localName,packed,desc);central.push(record,name);offset+=local.length+localName.length+packed.length+desc.length;
  }
  const footer=Buffer.alloc(22);footer.writeUInt32LE(0x06054b50);footer.writeUInt16LE(items.length,8);footer.writeUInt16LE(items.length,10);
  footer.writeUInt32LE(central.reduce((n,b)=>n+b.length,0),12);footer.writeUInt32LE(offset,16);
  return new File([...locals,...central,footer],'test.cbz',{type:'application/zip'});
}

test('chapter title canonical trim, whitespace, case, Unicode normalization and natural sorting',()=>{
  assert.equal(normalizeTitle('  Chapter   1  '),'chapter 1');
  assert.equal(normalizeTitle('Lâm'),'lâm');
  assert.throws(()=>normalizeTitle(' '));
  assert.deepEqual(['10.png','2.png','01.png','1.png','chapter/3.png'].sort(compareComicNames),['1.png','01.png','2.png','10.png','chapter/3.png']);
});
test('dictionary validates duplicates, 300 maximum, relevant terms and series isolation',()=>{
  const a=validateDictionary({terms:[{source:'Ann',translation:'An',note:'chị cả'},{source:'林風',translation:'Lâm Phong'}],characters:'Lan gọi Lâm Phong là anh.'});
  const b=validateDictionary({terms:[{source:'Ann',translation:'Anna'}],characters:'Bộ khác'});
  const prompt=promptFor(['Anna gặp 林風.'],a);
  assert.match(prompt,/Lâm Phong/);assert.doesNotMatch(prompt,/chị cả|Bộ khác/);
  assert.match(promptFor(['Không có tên'],a),/Lan gọi/);
  assert.equal(exactAfterSuccess('Ann!','A!',a),'An!');
  assert.equal(exactAfterSuccess('Ann!','A!',b),'Anna!');
  assert.equal(exactAfterSuccess('Ann!','',a),'');
  assert.equal(exactAfterSuccess('Ann and Bob','An và Bob',a),'An và Bob');
  assert.throws(()=>validateDictionary({terms:[{source:'Ann',translation:'a'},{source:'ann ',translation:'b'}]}));
  assert.throws(()=>validateDictionary({terms:Array.from({length:301},(_,i)=>({source:'term'+i,translation:'x'}))}));
  assert.throws(()=>validateDictionary({characters:'x'.repeat(3501)}));
});
test('ordered image import preserves original bytes and dimensions, rejects mismatched type and bad PNG CRC',async()=>{
  const pages=await importFiles([file(red,'10.png'),file(blue,'2.png')]);
  assert.deepEqual(pages.map(p=>p.name),['2.png','10.png']);
  assert.deepEqual(await bytes(pages[0].original),blue);assert.deepEqual(await bytes(pages[1].original),red);
  assert.equal(pages[0].width,3);assert.equal(pages[0].height,3);
  await assert.rejects(importFiles([file(red,'1.jpg')]));
  const bad=Buffer.from(red);bad[40]^=1;
  await assert.rejects(inspectImage(blob(bad),'1.png'));
  await assert.rejects(importFiles([file(red,'1.png'),file(blue,'1.PNG')]));
});
test('ZIP stored, deflate, signed and unsigned descriptors; nested natural order',async()=>{
  const archive=makeZip([{name:'scans/10.png',data:red},{name:'scans/2.png',data:blue,method:8,descriptor:'signed'},{name:'scans/1.png',data:green,method:8,descriptor:'unsigned'},{name:'notes.txt',data:Buffer.from('not an image')}]);
  const pages=await importFiles([archive]);
  assert.deepEqual(pages.map(p=>p.name),['scans/1.png','scans/2.png','scans/10.png']);
  assert.deepEqual(await bytes(pages[0].original),green);assert.deepEqual(await bytes(pages[1].original),blue);assert.deepEqual(await bytes(pages[2].original),red);
});
test('ZIP rejects traversal, encryption, symlinks, duplicate, local mismatch, CRC, bomb, unsupported method and mixed import',async()=>{
  const cases=[
    [{name:'../evil.png'}],[{name:'folder\\evil.png'}],[{name:'/evil.png'}],
    [{name:'1.png',flags:1}],[{name:'link.png',attributes:0xa1ff0000}],
    [{name:'Page.png'},{name:'page.PNG'}],[{name:'1.png',localName:'2.png'}],
    [{name:'1.png',badCrc:true}],[{name:'1.png',method:8,size:1_000_000}],
    [{name:'1.png',method:8,data:Buffer.alloc(1024*1024),size:20}],
    [{name:'1.png',method:12}],[{name:'1.png'},{name:'2.png',offset:0}],
  ];
  for(const items of cases)await assert.rejects(readComicArchive(makeZip(items)),items[0].name);
  const corrupt=Buffer.from(await makeZip([{name:'1.png'}]).arrayBuffer());corrupt[corrupt.length-6]^=8;
  await assert.rejects(readComicArchive(new Blob([corrupt])));
  await assert.rejects(importFiles([makeZip([{name:'1.png'}]),file(red,'2.png')]));
});
test('native PNG export uses only translated blobs, numeric order, refuses partial pages and size mismatch',async()=>{
  const pages=[{name:'2.png',original:blob(red),preview:blob(blue),width:3,height:3,complete:true},
    {name:'10.png',original:blob(red),preview:blob(green),width:3,height:3,complete:true}];
  const archive=await buildChapterZip(pages),extracted=await readComicArchive(archive);
  assert.deepEqual(extracted.map(p=>p.name),['001.png','002.png']);
  assert.deepEqual(await bytes(extracted[0].original),blue);assert.deepEqual(await bytes(extracted[1].original),green);
  assert.notDeepEqual(await bytes(extracted[0].original),red);
  await assert.rejects(buildChapterZip([{...pages[0],complete:false}]));
  await assert.rejects(buildChapterZip([{...pages[0],preview:null}]));
  await assert.rejects(buildChapterZip([{...pages[0],width:4}]));
});
// Runs when this test is used with an IndexedDB-capable Node harness.
// Browser CI should separately run the same real module against native IndexedDB.
test('IndexedDB chapter uniqueness, ordered pages, atomic progress, originals immutable', {skip:!globalThis.indexedDB},async()=>{
  const name='lx-test-'+crypto.randomUUID(),db=await openDB(name);
  try{
    const s=await createSeries(db,'Nhiệm vụ tình yêu'),other=await createSeries(db,'Bộ khác');
    await updateDictionary(db,s.id,{terms:[{source:'Ann',translation:'An'}],characters:'chị/em'});
    assert.equal((await loadSeries(db)).find(x=>x.id===other.id).dictionary.terms.length,0);
    const pages=await importFiles([file(red,'10.png'),file(red,'2.png')]);
    const chapter=await createChapter(db,s.id,'Chapter 1',pages);
    assert.equal(chapter.percent,0);assert.equal(await chapterTitleExists(db,s.id,' chapter  1 '),true);
    await assert.rejects(createChapter(db,s.id,'CHAPTER  1',pages));
    const sameTitleOther=await createChapter(db,other.id,'Chapter 1',pages);assert.equal(sameTitleOther.percent,0);
    assert.equal((await savePage(db,chapter.id,0,{preview:blob(blue),complete:true})).percent,50);
    await assert.rejects(exportChapter(db,chapter.id));
    assert.equal((await savePage(db,chapter.id,1,{preview:blob(green),complete:true})).percent,100);
    assert.equal((await listChapters(db,s.id)).length,1);
    assert.equal((await renameChapter(db,chapter.id,'Chapter 2')).title,'Chapter 2');
    const opened=await getChapter(db,chapter.id);
    assert.deepEqual(opened.pages.map(p=>p.name),['2.png','10.png']);
    assert.deepEqual(await bytes(opened.pages[0].original),red);
    assert.deepEqual(await bytes(opened.pages[0].preview),blue);
    await assert.rejects(savePage(db,chapter.id,0,{original:blob(green)}));
    const exported=await exportChapter(db,chapter.id,{extension:'zip'});
    assert.equal(exported.name,'Chapter 2_VI.zip');
    assert.equal((await readComicArchive(exported.blob)).length,2);
  }finally{db.close();indexedDB.deleteDatabase(name)}
});
