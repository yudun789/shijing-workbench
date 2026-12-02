import test from 'node:test';
import assert from 'node:assert/strict';
import { reviewClips } from './review-clips.mjs';

test('samples visible presenter interiors instead of short transition fragments',()=>{
    const people=[[520,884],[884,1373],[6039,6571],[6571,6610],[12607,13254],[13254,13447]]
        .map(([start,end])=>({clip:{start,end}}));
    assert.deepEqual(reviewClips(people).map(({clip})=>clip.start),[520,6039,13254]);
});

test('refuses keying review when every presenter shot is covered by transitions',()=>{
    assert.throws(()=>reviewClips([{clip:{start:0,end:39}}]),/短于 4 秒/);
});
