import test from 'node:test';
import assert from 'node:assert/strict';
import {isComplete} from './translate.js';
test('does not accept unchanged, skipped, unsafe, or demo output',()=>{
 const good={'x-bt-mode':'engine','x-bt-changed':'1','x-bt-blocks-rendered':'1','x-bt-blocks-skipped':'0','x-bt-blocks-unsafe':'0'};
 assert.equal(isComplete(new Headers(good),[]),true);
 for(const h of [{'x-bt-mode':'demo'},{'x-bt-changed':'0'},{'x-bt-blocks-rendered':'0'},{'x-bt-blocks-skipped':'1'},{'x-bt-blocks-unsafe':'1'}])
  assert.equal(isComplete(new Headers({...good,...h}),[]),false);
});

test('upload progress reports bytes, preparation and HTTP result without stale timer',async()=>{
 const {uploadJob}=await import('./translate.js');
 const original=globalThis.XMLHttpRequest;
 const states=[];
 class FakeXHR{
   upload={};status=202;responseText='{"id":"job"}';
   open(method,path){assert.equal(method,'POST');assert.equal(path,'/translate/jobs')}
   setRequestHeader(){}
   getResponseHeader(){return null}
   send(){queueMicrotask(()=>{this.upload.onprogress({lengthComputable:true,loaded:5,total:10});this.upload.onload();this.onload()})}
   abort(){this.onabort?.()}
 }
 globalThis.XMLHttpRequest=FakeXHR;
 try{
   const response=await uploadJob(new FormData(),new AbortController().signal,Date.now()-2000,(...s)=>states.push(s));
   assert.equal(response.status,202);
   assert.equal((await response.json()).id,'job');
   assert.deepEqual(states.map(s=>[s[0],s[2]]),[['upload',0],['upload',50],['starting',null]]);
   assert.ok(states.every(s=>s[1]>=2));
 }finally{globalThis.XMLHttpRequest=original}
});
