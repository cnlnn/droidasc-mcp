// Verify independently generated evidence; no remote access or artifact execution.
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {execFileSync,spawnSync} from "node:child_process";
import {readFileSync} from "node:fs";
import {join} from "node:path";

const strict=process.argv.includes("--require-all");
const [dir,catalog,quality,real,previous,binary,flow]=process.argv.slice(2).filter(a=>a!=="--require-all");
assert(binary,"usage: node native/compare-receipts.mjs RUN CATALOG QUALITY REAL PREVIOUS_REAL LINUX_BINARY");
const json=(root,file="summary.json")=>JSON.parse(readFileSync(join(root,file),"utf8").replace(/^\uFEFF/,""));
const sha=file=>createHash("sha256").update(readFileSync(file)).digest("hex");
const read=name=>json(dir,name+".json");
execFileSync(process.execPath,[join(import.meta.dirname,"catalog-check.mjs"),catalog,binary]);
const matrix=json(catalog),controlled=json(quality),now=json(real),prev=json(previous);
const linux=read("verified"),windows=read("windows");
const left=read("linux-replay"),right=read("windows-replay");
const hash=sha(binary);
for(const h of [linux.files["droidasc-native"],left.exe,controlled.binary_sha256,now.binary_sha256,matrix.binaryHash])
    assert.equal(h,hash);
assert.equal(linux.fixture_sha256,matrix.fixtureHash);
assert.equal(sha(join(dir,"linux",linux.archive)),linux.sha256);
assert.equal(sha(join(dir,"droidasc-native-"+linux.server_status.version+"-windows-x64.tar.xz")),windows.archive.toLowerCase());
assert.equal(sha(join(dir,"windows-replay.json")),windows.replay.toLowerCase());
assert.equal(right.exe,windows.exe.toLowerCase());
assert.match(right.platform,/^Windows/);
assert.match(left.platform,/^Linux/);
assert.deepEqual(left.results,right.results);
assert.deepEqual(left.compatibility,right.compatibility);
assert.equal(left.compatibility.apk,matrix.fixtureHash);
assert.equal(controlled.dex_sha256,left.results.quality.dex_sha256);
const counts=Object.fromEntries(Object.entries(left.results).map(([k,v])=>[k,v.records.length]));
assert(counts.quality>=27 && counts.inline>=5 && counts.kotlin>=6);
if(flow || counts.flow){
    assert(flow,"supply the flow-smoke receipt directory");
    const trace=json(flow);
    assert.equal(trace.binary_sha256,hash);
    assert.equal(trace.dex_sha256,sha(join(flow,"dex/classes.dex")));
    assert.equal(left.results.flow.dex_sha256,trace.dex_sha256);
    const names=Object.keys(trace.cases);
    assert(names.includes("ReturnJoin") && names.includes("DirectVoid"));
    assert.equal(counts.flow,names.length);
    for(const [i,name] of names.entries()){
        const test=trace.cases[name], record=left.results.flow.records[i];
        assert(test.compiled && test.equal && test.lines>0 && test.mismatches===0,name);
        assert.equal(record.request.class_name,"Lflow/"+name+";");
        assert.equal(record.source_sha256,sha(join(flow,name,name+".java")));
        assert.equal(sha(join(flow,name,"expected.txt")),sha(join(flow,name,"actual.txt")));
    }
}
assert.equal(controlled.peer_commit,matrix.commit);
assert.equal(now.peer,matrix.commit);
assert(controlled.totals.native.groups>=21);
assert.equal(controlled.totals.native.groups,controlled.totals.native.matched);
assert.equal(sha(join(quality,"dex/classes.dex")),controlled.dex_sha256);
const groups=Object.entries(controlled.cases);
for(const arm of ["native","peer"]){
    const wire=json(quality,arm+"-stdio.json");
    assert(wire.closed && wire.dex_sha256===controlled.dex_sha256);
    assert.equal(groups.length,controlled.totals[arm].groups);
    assert.deepEqual(Object.keys(wire.classes).sort(),groups.flatMap(([,g])=>g.group).sort());
    for(const [name,row] of groups){
        const expected=sha(join(quality,"original",name,"output.txt"));
        if(arm==="native") assert(row[arm].compiled && row[arm].same_output,name);
        if(row[arm].same_output) assert.equal(sha(join(quality,arm,name,"output.txt")),expected);
        for(const member of row.group){
            const file=wire.classes[member];
            assert(file.identical);
            assert.equal(sha(join(quality,arm,name,member+".java")),file.sha256);
        }
        if(arm==="native" && row.group.length>1){
            assert.equal(sha(join(quality,"units",name,name+".java")),wire.classes[name].combined.sha256);
            assert.equal(sha(join(quality,"units",name,"output.txt")),expected);
        }
    }
}
const exceptions=json(catalog,"rows.json").filter(r=>r.status!=="projection_match").map(({name,status})=>({name,status}));
const {cases}=json(catalog,"native.json");
const source={markers:4,array_rendered:true};
assert.deepEqual(cases.apk_get_class_source.observed,source);
assert.deepEqual(cases.artifact_class_source.observed,[source,source]);
assert.deepEqual(cases.apk_get_call_graph.observed,{callers:2,callees:0});
for(const {name,status} of exceptions) {
    if(status!=="excluded") assert.equal(cases[name].status,"ok",name);
    assert.equal(status,({apk_get_class_source:"different",artifact_class_source:"different",
        apk_get_call_graph:"peer_error",apk_scan_secrets:"excluded"})[name]??"unexpected");
}
assert(matrix.parameterStates.sent>=79);
for(const param of json(catalog,"params.json")){
    if(param.name==="apk_scan_secrets") assert.equal(param.state,"excluded");
    else if(param.name==="apk_get_call_graph" && param.state==="peer_error") assert(param.nativeSent);
    else assert.equal(param.state,"sent",param.name+"."+param.key);
}
assert.equal(now.script_sha256,sha(join(import.meta.dirname,"real-compile-check.mjs")));
assert.equal(now.with_headers.builder_sha256,sha(join(import.meta.dirname,"DexHeaders.java")));
for(const k of ["script_sha256","android_sha256","flags","javac","selection_sha256","peer"])
    assert.deepEqual(prev[k],now[k],k);
assert.equal(now.with_headers.asm_sha256,prev.with_headers.asm_sha256);
assert.deepEqual(Object.keys(now.apps).sort(),Object.keys(prev.apps).sort());
const compiled={total:0,native:0,peer:0,gained:0,regressed:[]};
for(const [pkg,app] of Object.entries(now.apps)){
    const old=prev.apps[pkg];
    assert.equal(app.headers.sha256,old.headers.sha256);
    assert.equal(app.apk_sha256,old.apk_sha256);
    assert.equal(app.headers.rows.length,old.headers.rows.length);
    assert.equal(app.headers.rows.length,app.rows.length);
    for(const [idx,row] of app.rows.entries()){
        const linked=app.headers.rows[idx],before=old.headers.rows[idx];
        assert.equal(row.descriptor,linked.descriptor);
        assert.equal(row.descriptor,before.descriptor);
        for(const arm of ["peer","native"]){
            assert.equal(row[arm].source_sha256,linked[arm].source_sha256);
            if(linked[arm].compiled) compiled[arm]++;
        }
        compiled.total++;
        if(!before.native.compiled && linked.native.compiled) compiled.gained++;
        if(before.native.compiled && !linked.native.compiled) compiled.regressed.push([pkg,row.descriptor]);
    }
}
assert(compiled.total>=236);
assert.deepEqual(compiled.regressed,[]);
const relations=read("relations");
assert.equal(relations.exe,hash);
assert.equal(relations.apk,matrix.fixtureHash);
const edges={};
for(const name of ["parents","method","field","type","graph"]){
    const {tp,fp,fn,errors}=relations.relations.native[name];
    assert(tp>0 && fp===0 && fn===0 && !errors.length,name);
    edges[name]=tp;
}
const stability={};
for(const [os,host] of [["linux",left],["windows",right]]){
    const bench=read(os+"-stability");
    assert.equal(bench.exe,host.exe);
    assert.equal(bench.platform,host.platform);
    assert.equal(bench.apk,matrix.fixtureHash);
    for(const arm of ["native","peer"]){
        const runs=bench.runs[arm];
        for(const run of runs){
            assert.deepEqual(run.signature,bench.runs.native[0].signature);
            assert.equal(run.signature[0],bench.apk);
            assert.equal(run.cycle_ms.length,run.rss_after_close.length);
        }
        const cycles=runs.flatMap(r=>r.cycle_ms).sort((a,b)=>a-b);
        assert(cycles.length>=1000);
        const stats=bench.summary[arm];
        assert.equal(cycles.length,stats.success);
        assert.equal(cycles[Math.ceil(cycles.length*.95)-1],stats.cycle_ms_p95);
        assert.equal(cycles[Math.ceil(cycles.length*.5)-1],stats.cycle_ms_p50);
        assert.equal(Math.max(...runs.flatMap(r=>r.rss_after_close)),stats.max_sampled_rss_bytes);
    }
    assert.equal(bench.summary.native.success,bench.summary.peer.success);
    assert.equal(bench.runs.native.length,bench.runs.peer.length);
    stability[os]=bench.summary;
}
let diagnostics;
if(strict){
    assert(flow && counts.flow>=8,"missing flow coverage");
    const delta=spawnSync(process.execPath,[join(import.meta.dirname,"quality-delta.mjs"),previous,real],
        {encoding:"utf8",maxBuffer:16*1024*1024});
    assert([0,2].includes(delta.status),delta.stderr||"invalid or regressed compiler evidence");
    const data=JSON.parse(delta.stdout);
    assert.equal(data.candidate,hash);
    assert.equal(data.compiled,compiled.native);
    assert.equal(data.gained,compiled.gained);
    diagnostics=data.diagnostics;
}
const blocked=compiled.native!==compiled.total || exceptions.length!==0;
console.log(JSON.stringify({regression:"pass",completeParity:false,exceptions,parameters:matrix.parameterStates,
    replay:counts,controlled:controlled.totals,compiled,diagnostics,edges,stability},null,2));
if(strict && blocked) process.exitCode=2;
