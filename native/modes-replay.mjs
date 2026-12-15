// Replay only compiler-checked fixture snapshots produced by inline/kotlin-smoke.
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {join,resolve} from "node:path";
import {createInterface} from "node:readline";
import {fixtureEnv} from "./fixture-env.mjs";

const root=resolve(process.argv[3]);
const child=spawn(resolve(process.argv[2]),[],{env:fixtureEnv(root),stdio:["pipe","pipe","inherit"]});
const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
let id=0;
async function rpc(method,params){
    child.stdin.write(JSON.stringify({jsonrpc:"2.0",id:++id,method,params})+"\n");
    const reply=JSON.parse((await lines.next()).value);
    assert.equal(reply.id,id);
    assert(!reply.error,JSON.stringify(reply.error));
    return reply.result;
}
async function call(name,args){
    const result=await rpc("tools/call",{name,arguments:args});
    assert(!result.isError,JSON.stringify(result));
    return result.structuredContent;
}
const digest=data=>createHash("sha256").update(data).digest("hex");
try {
    await rpc("initialize",{protocolVersion:"2025-06-18",capabilities:{},clientInfo:{name:"mode-replay",version:"1"}});
    child.stdin.write(JSON.stringify({jsonrpc:"2.0",method:"notifications/initialized"})+"\n");
    const receipts={};
    for(const key of ["inline","kotlin"]){
        const path=join(root,key+".dex");
        const {analysis_id}=await call("load_artifact",{path});
        const cases=JSON.parse(readFileSync(join(root,key+".json"),"utf8"));
        assert(cases.length>0);
        for(const {source_sha256,layout,class_name} of cases){
            const mode=key==="inline"?{inline_anonymous:true}:{source_language:"kotlin"};
            const out=await call("apk_get_class_source",{analysis_id,class_name,...mode});
            assert.equal(out.next_offset,null);
            assert.equal(out.source_unit?.layout,layout);
            if(key==="kotlin") assert.equal(out.format,"kotlin");
            assert.equal(digest(out.source),source_sha256);
            assert.equal(out.source_sha256,source_sha256);
            assert.equal(out.sha256,digest(readFileSync(path)));
            receipts[class_name]={source_sha256,layout,format:out.format,links:digest(JSON.stringify(out.member_references))};
        }
        assert((await call("close_artifact",{analysis_id})).closed);
    }
    console.log(JSON.stringify(receipts,null,2));
} finally {
    child.stdin.end();
}
