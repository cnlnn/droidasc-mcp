// Same six arguments as compare-receipts.mjs. Mutate throwaway copies only.
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync} from "node:fs";
import {join} from "node:path";
import {tmpdir} from "node:os";

const args=process.argv.slice(2);
assert(args.length===6 || args.length===7,"expected RUN CATALOG QUALITY REAL PREVIOUS_REAL LINUX_BINARY [FLOW]");
const check=paths=>spawnSync(process.execPath,[join(import.meta.dirname,"compare-receipts.mjs"),...paths],{encoding:"utf8"});
const baseline=check(args);
assert.equal(baseline.status,0,baseline.stderr);
function rejects(index,file,mutate){
    const dir=mkdtempSync(join(tmpdir(),"receipt-test-"));
    try {
        const paths=[...args];
        paths[index]=dir;
        // Only copy inputs consumed by the verifier, never a full run or APK corpus.
        const inputs=index===0?["verified.json","windows.json","windows-replay.json","linux-replay.json",
            "relations.json","linux-stability.json","windows-stability.json","linux",
            "droidasc-native-"+JSON.parse(readFileSync(join(args[0],"verified.json"))).server_status.version+"-windows-x64.tar.xz"]:["summary.json"];
        for(const input of inputs) cpSync(join(args[index],input),join(dir,input),{recursive:true});
        const path=join(dir,file);
        const data=JSON.parse(readFileSync(path));
        mutate(data);
        writeFileSync(path,JSON.stringify(data));
        const result=check(paths);
        assert.equal(result.status,1,result.stdout);
        assert.match(result.stderr,/AssertionError/,result.stderr);
        console.log("PASS rejected modified",file);
    } finally {
        rmSync(dir,{recursive:true,force:true});
    }
}
rejects(0,"relations.json",s=>{s.relations.native.graph.fn++;});
rejects(0,"linux-stability.json",s=>{s.runs.native[0].cycle_ms.pop();});
rejects(0,"linux-replay.json",s=>{s.results.quality.records[0].links="different";});
rejects(3,"summary.json",s=>{
    const rows=Object.values(s.apps).flatMap(app=>app.headers.rows);
    const lost=rows.find(r=>r.native.compiled);
    const gained=rows.find(r=>!r.native.compiled);
    lost.native.compiled=false;
    gained.native.compiled=true;
});
