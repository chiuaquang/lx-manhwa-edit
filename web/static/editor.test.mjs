import test from 'node:test';
import assert from 'node:assert/strict';
import {normalizeBlock,fitText,selectionCropBounds,mergeMaskPixels} from './editor.js';

test('native selection crop includes only requested context, clipped to page',()=>{
  assert.deepEqual(selectionCropBounds({rect:{x:10,y:20,w:50,h:40},strokes:[]},1000,1200,112),
    {x:0,y:0,w:172,h:172});
  assert.deepEqual(selectionCropBounds({rect:null,strokes:[
    {width:24,points:[{x:140,y:140}]},{width:24,points:[{x:240,y:140}]}
  ]},1000,1200,112),{x:16,y:16,w:348,h:248});
  assert.equal(selectionCropBounds({rect:null,strokes:[]},1000,1200),null);
});

test('binary mask replacement preserves every unrelated RGBA byte',()=>{
  const source=new Uint8ClampedArray([255,0,0,255,1,2,3,255,4,5,6,99]);
  const patch=new Uint8ClampedArray([0,0,255,255,0,0,255,255,0,0,255,255]);
  const mask=new Uint8ClampedArray([0,0,0,255,255,255,255,255,127,127,127,255]);
  assert.deepEqual([...mergeMaskPixels(source,patch,mask)],[255,0,0,255,0,0,255,255,4,5,6,99]);
  assert.throws(()=>mergeMaskPixels(source,patch,mask.subarray(0,8)));
});

test('graphemes and accent ink metrics constrain uniform text fit',()=>{
  const ctx={font:'',measureText(text){
    const s=Number(/([.\d]+)px/.exec(this.font)?.[1]||24);
    return {width:Array.from(text.normalize('NFC')).length*s*.58,actualBoundingBoxLeft:1,
      actualBoundingBoxRight:Array.from(text.normalize('NFC')).length*s*.58-1,
      actualBoundingBoxAscent:s*.95,actualBoundingBoxDescent:s*.25};
  }};
  const block=normalizeBlock({x:10,y:10,w:160,h:150,text:'TRỜI ƠI! CẬU ĐẾN RỒI.',font:'Bangers',size:34,strokeWidth:2},200,200);
  const fit=fitText(ctx,block);
  assert.ok(fit);assert.ok(fit.size<=34);
  assert.equal(fit.lines.map(l=>l.text).join(' '),block.text);
  assert.ok(fit.height<=150);
  assert.equal(fitText(ctx,normalizeBlock({...block,w:2,h:2},200,200)),null);
});

test('block data bounds and unknown font are sanitized',()=>{
  const b=normalizeBlock({x:-50,y:999,w:999,h:999,color:[-8,300,14],font:'<bad>',size:999},100,100);
  assert.equal(b.x,0);assert.equal(b.y,99);assert.equal(b.w,100);assert.equal(b.h,1);
  assert.deepEqual(b.color,[0,255,14]);assert.equal(b.size,300);assert.equal(b.font,'Patrick Hand');
});
