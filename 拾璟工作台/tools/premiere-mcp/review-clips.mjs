export function reviewClips(people) {
    // A short trailing fragment can be entirely covered by a scene transition.
    const visible=people.filter(({clip})=>clip.end-clip.start>=120);
    if(!visible.length) throw Error('讲师片段均短于 4 秒，无法避开进出场转场抽检抠像');
    const picks=[0,Math.round((visible.length-1)/2),visible.length-1];
    return [...new Set(picks)].map(index=>visible[index]);
}
