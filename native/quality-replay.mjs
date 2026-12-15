// Re-render a trusted quality harness DEX on another platform. No JVM required.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {join,resolve} from "node:path";
import {createHash} from "node:crypto";
import {checkStdio} from "./quality-stdio.mjs";

const binary=resolve(process.argv[2]);
const root=resolve(process.argv[3]);
const dex=join(root,"dex","classes.dex");
const summary=JSON.parse(readFileSync(join(root,"summary.json"),"utf8"));
const baseline=JSON.parse(readFileSync(join(root,"native-stdio.json"),"utf8"));
const hash=p=>createHash("sha256").update(readFileSync(p)).digest("hex");
assert.equal(hash(dex),summary.dex_sha256);
assert.equal(baseline.dex_sha256,summary.dex_sha256);
const sources={};
for(const [group,row] of Object.entries(summary.cases)){
    assert.match(group,/^[A-Za-z0-9_$]+$/);
    assert(row.native.compiled && row.native.same_output);
    for(const member of row.group){
        assert.match(member,/^[A-Za-z0-9_$]+$/);
        sources[member]=readFileSync(join(root,"native",group,member+".java"),"utf8");
    }
}
const receipt=await checkStdio({binary,root,dex,digest:summary.dex_sha256,
    names:Object.keys(sources),sources,units:{},arm:"native"});
assert.deepEqual(receipt.classes,baseline.classes);
console.log(JSON.stringify({platform:process.platform,arch:process.arch,exe:hash(binary),...receipt},null,2));
