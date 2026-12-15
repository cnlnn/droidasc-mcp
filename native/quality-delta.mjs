// Compare only like-for-like runs. Never combine helper-only successes with
// the unchanged SDK + DEX header score. Exit 2 means incomplete, 1 regression.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {join} from "node:path";
import {createHash} from "node:crypto";

const [base,trial]=process.argv.slice(2);
assert(trial,"usage: node native/quality-delta.mjs BASELINE CANDIDATE");
const sha=p=>createHash("sha256").update(readFileSync(p)).digest("hex");
function load(dir){
    const read=name=>JSON.parse(readFileSync(join(dir,name)));
    const receipt=read("summary.json"),diagnosis=read("diagnosis.json");
    assert.equal(diagnosis.summary_sha256,sha(join(dir,"summary.json")));
    assert.equal(diagnosis.binary_sha256,receipt.binary_sha256);
    const rows=[];
    for(const [app,group] of Object.entries(receipt.apps)){
        const details=diagnosis.apps[app];
        assert.equal(details.apk_sha256,group.apk_sha256);
        assert.equal(details.rows.length,group.headers.rows.length);
        for(const [index,entry] of group.headers.rows.entries()){
            const item=details.rows[index];
            assert.equal(entry.descriptor,item.descriptor);
            assert.equal(entry.native.source_sha256,item.source_sha256);
            assert.equal(entry.native.errors.length,item.errors.length);
            assert.equal(sha(join(dir,item.evidence)),item.evidence_sha256);
            assert.equal(entry.native.compiled,entry.native.status==="compiled");
            assert.equal(entry.native.compiled,!item.errors.length && entry.native.emitted>0);
            rows.push({app,descriptor:item.descriptor,entry:item.entry,hash:item.source_sha256,
                peer:entry.peer.source_sha256,status:entry.native.status,
                count:item.errors.length,clusters:[...new Set(item.errors.map(e=>e.cluster))].sort()});
        }
    }
    assert.equal(rows.length,236);
    return {receipt,diagnosis,rows};
}
const before=load(base),after=load(trial);
for(const key of ["javac","flags","android_sha256","script_sha256","selection_sha256","peer","peerRuntime"])
    assert.deepEqual(before.receipt[key],after.receipt[key],key);
for(const key of ["helper_sha256","script_sha256","dexlib"])
    assert.deepEqual(before.diagnosis[key],after.diagnosis[key],key);
for(const app of Object.keys(before.receipt.apps)){
    const a=before.receipt.apps[app],b=after.receipt.apps[app];
    assert.equal(a.apk_sha256,b.apk_sha256);
    assert.equal(a.headers.sha256,b.headers.sha256);
}
let gained=0,regressed=0,changed=0;
const matrix=after.rows.map((row,i)=>{
    const old=before.rows[i];
    for(const field of ["app","descriptor","entry","peer"]) assert.equal(old[field],row[field],field);
    const pass=row.status==="compiled", prior=old.status==="compiled";
    gained+=Number(pass&&!prior);
    regressed+=Number(!pass&&prior);
    changed+=Number(row.hash!==old.hash);
    return {...row,previous:old.status,previous_errors:old.count,previous_clusters:old.clusters,
        change:pass===prior?(pass?"retained":"remaining"):pass?"gained":"regressed"};
});
const compiled=matrix.filter(r=>r.status==="compiled").length;
// A cluster can overlap other failures. Isolate classes whose current
// diagnostics are all in one cluster without predicting that they will pass.
const clusters=Object.entries(after.diagnosis.overall.clusters).map(([cluster,stats])=>({
    cluster,...stats,only_cluster:matrix.filter(row=>row.clusters.length===1 && row.clusters[0]===cluster).length,
    previous_errors:before.diagnosis.overall.clusters[cluster]?.errors??0,
})).sort((a,b)=>b.only_cluster-a.only_cluster || b.errors-a.errors);
const result={baseline:before.receipt.binary_sha256,candidate:after.receipt.binary_sha256,
    compiled,total:matrix.length,gained,regressed,changed,
    diagnostics:[before.diagnosis.overall.errors,after.diagnosis.overall.errors],
    goal:regressed?"regression":compiled===matrix.length?"compiled":"incomplete",clusters,matrix};
console.log(JSON.stringify(result,null,2));
process.exitCode=regressed?1:compiled===matrix.length?0:2;
