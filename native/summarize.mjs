// Verify paired readback before reporting nearest-rank medians and tails.
import {readFileSync} from "node:fs";
import assert from "node:assert/strict";
const rows=readFileSync(process.argv[2],"utf8").trim().split("\n").map(s=>JSON.parse(s));
const groups=Map.groupBy(rows,r=>r.sha256);
const batches=Map.groupBy(rows,r=>r.pair);
const first=rows[0];
assert.equal(new Set(rows.map(r=>r.binarySha256)).size,1);
assert.equal(new Set(rows.map(r=>r.baselineSha256)).size,1);
const order=batches.get(0).map(r=>r.sha256);
assert.equal(order.length,groups.size);
const complete=[];
for(let i=0;i<batches.size;i++){
    const batch=batches.get(i);
    assert.deepEqual(batch.map(r=>r.sha256),order);
    assert(batch[0].completeMs?.length===2);
    complete.push(batch[0].completeMs);
}
function stats(values){
    const sorted=values.toSorted((a,b)=>a-b);
    assert(sorted.every(v=>Number.isFinite(v)&&v>=0));
    const rank=p=>Number(sorted[Math.ceil(p*sorted.length)-1].toFixed(2));
    return {p50:rank(.5),p95:rank(.95)};
}
function compare(ms){
    return {native:stats(ms.map(v=>v[0])),peer:stats(ms.map(v=>v[1])),nativeFaster:ms.filter(([a,b])=>a<b).length};
}
function phases(rows,index){
    return compare(rows.map(r=>[r.native[index],r.peer[index]]));
}
const summary={
    binarySha256:first.binarySha256, baselineSha256:first.baselineSha256, pairedRuns:batches.size,
    unit:"milliseconds", percentile:"nearest_rank",
    scope:"stdio: spawn, initialize, sequential load + manifest + close for each input. No tools/list. Compare package, input digest and component kind/name multisets only.",
    complete:compare(complete),startup:phases(groups.get(first.sha256),0),
    inputs:Array.from(groups.values(),g=>{
        assert(g.every(r=>r.components===g[0].components && r.pkg===g[0].pkg));
        return {pkg:g[0].pkg,sha256:g[0].sha256,components:g[0].components,load:phases(g,1),manifest:phases(g,2)};
    })
};
console.log(JSON.stringify(summary,null,2));
