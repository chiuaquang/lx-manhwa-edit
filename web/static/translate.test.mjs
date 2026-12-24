import test from 'node:test';
import assert from 'node:assert/strict';
import {isComplete} from './translate.js';
test('does not accept unchanged, skipped, unsafe, or demo output',()=>{
 const good={'x-bt-mode':'engine','x-bt-changed':'1','x-bt-blocks-rendered':'1','x-bt-blocks-skipped':'0','x-bt-blocks-unsafe':'0'};
 assert.equal(isComplete(new Headers(good),[]),true);
 for(const h of [{'x-bt-mode':'demo'},{'x-bt-changed':'0'},{'x-bt-blocks-rendered':'0'},{'x-bt-blocks-skipped':'1'},{'x-bt-blocks-unsafe':'1'}])
  assert.equal(isComplete(new Headers({...good,...h}),[]),false);
});
