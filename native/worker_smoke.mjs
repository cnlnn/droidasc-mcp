// Linux-only worker lifecycle check. Only the child process of this test server is touched.
import {spawn} from "node:child_process";
import {createInterface} from "node:readline";
import {readFileSync,existsSync,statSync} from "node:fs";
import {once} from "node:events";
import {setTimeout as delay} from "node:timers/promises";
import assert from "node:assert/strict";

const bytes=statSync(process.argv[3]).size;
const child=spawn(process.argv[2],[],{stdio:["pipe","pipe","inherit"],env:{PATH:"",DROIDASC_MCP_MAX_DEX_SESSION_BYTES:String(bytes)}});
const done=once(child,"exit");
const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
let seq=0;
async function rpc(method,params){
    child.stdin.write(JSON.stringify({jsonrpc:"2.0",id:++seq,method,params})+"\n");
    const message=JSON.parse((await lines.next()).value);
    assert.equal(message.id,seq);
    return message;
}
try{
    const init=await rpc("initialize",{protocolVersion:"2025-06-18",capabilities:{},clientInfo:{name:"lifecycle",version:"1"}});
    assert(init.result);
    child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
    const call=(name,args)=>rpc("tools/call",{name,arguments:args});
    const opened=await call("load_artifact",{path:process.argv[3]});
    const {analysis_id}=opened.result.structuredContent;
    const denied=await call("load_artifact",{path:process.argv[3]});
    assert(denied.result.isError);
    assert.match(denied.result.structuredContent.error,/session_capacity/);
    const resource=await call("apk_get_resource_content",{analysis_id,path:"AndroidManifest.xml"});
    assert(resource.result.isError);
    assert.match(resource.result.structuredContent.error,/session_capacity/);
    assert.equal((await call("server_status",{})).result.structuredContent.private_bytes,bytes);
    assert((await call("close_artifact",{analysis_id})).result.structuredContent.closed);
    assert.equal((await call("server_status",{})).result.structuredContent.private_bytes,0);
    const reopened=(await call("load_artifact",{path:process.argv[3]})).result.structuredContent.analysis_id;
    assert(reopened);
    console.log("PASS storage budget, denied second snapshot and resource, release and reopen");
    const query={analysis_id:reopened,query:"mArKeR",kind:"method",limit:1};
    const first=(await call("search_symbols",query)).result.structuredContent;
    assert.equal(first.query_cache.stored,false);
    assert.equal(first.total,2);
    const second=(await call("search_symbols",{...query,cursor:first.next_cursor})).result.structuredContent;
    assert.equal(second.next_cursor,null);
    assert.notDeepEqual(first.items,second.items);
    const invalid=await call("apk_get_class_outline",{analysis_id});
    assert(invalid.error || invalid.result.isError);
    assert.equal((await call("server_status",{})).result.structuredContent.open_count,1);
    const pid=child.pid;
    const workers=readFileSync(`/proc/${pid}/task/${pid}/children`,"utf8").trim().split(/\s+/);
    assert.equal(workers.length,1);
    const worker=Number(workers[0]);
    assert(worker>1);
    assert(readFileSync(`/proc/${worker}/cmdline`,"utf8").split("\0").includes("--worker"));
    process.kill(worker,"SIGKILL");
    const failed=await call("apk_get_summary",{analysis_id});
    assert(failed.error);
    assert.match((await call("server_status",{})).error.message,/reopen/);
    assert((await rpc("tools/list",{})).result.tools.length);
    for(let i=0;i<100 && existsSync(`/proc/${worker}`);i++) await delay(20);
    assert(!existsSync(`/proc/${worker}`));
    console.log("PASS invalid request preserves handles, worker exit reaped, stale session rejected");
}finally{
    child.stdin.end();
    await done;
}
