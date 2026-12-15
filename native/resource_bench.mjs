// Compare complete collections on fresh handles; only cache diagnostics may differ.
import {spawn} from "node:child_process";
import {createInterface} from "node:readline";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {once} from "node:events";
import {resolve} from "node:path";
import assert from "node:assert/strict";

const [, , before, after, apk, mode="resources"]=process.argv;
const [tool,selector]={
    resources:["apk_list_resources",{}],
    classes:["apk_list_classes",{}],
    calls:["apk_find_references",{kind:"method",descriptor:"Ljava/lang/Object;-><init>()V"}],
}[mode];
const limit=Number(process.env.PAGE_SIZE || 500);
const comparePeer=process.env.CLASS_PEER==="1";
if(comparePeer)assert.equal(mode,"classes");
const profile=process.env.WORKER_MEMORY==="1";
if(profile)assert(!comparePeer && process.platform==="linux");
const binaryHash=path=>createHash("sha256").update(readFileSync(path)).digest("hex");
const beforeSha256=comparePeer?undefined:binaryHash(before);
const afterSha256=binaryHash(after);

function workerMemory(pid){
    const workers=readFileSync(`/proc/${pid}/task/${pid}/children`,"utf8").trim().split(/\s+/);
    assert.equal(workers.length,1);
    const root=`/proc/${workers[0]}`;
    assert(readFileSync(root+"/cmdline","utf8").split("\0").includes("--worker"));
    const status=readFileSync(root+"/status","utf8");
    const peakKiB=key=>{
        const row=status.split("\n").find(line=>line.startsWith(key+":"));
        const [,value,unit]=row.trim().split(/\s+/);
        assert.equal(unit,"kB");
        assert(Number(value)>0);
        return Number(value);
    };
    return {VmPeakKiB:peakKiB("VmPeak"),VmHWMKiB:peakKiB("VmHWM")};
}
async function collect(bin) {
    const peer=comparePeer && bin===before;
    const proc=spawn(resolve(bin),peer?["-B","-m","asc_mcp"]:[],{
        stdio:["pipe","pipe","inherit"],
        env:peer?{...process.env,ASC_MCP_TRANSPORT:"stdio"}:{PATH:"",HOME:process.env.HOME,
            DROIDASC_MCP_MAX_WORKER_MEMORY_BYTES:process.env.DROIDASC_MCP_MAX_WORKER_MEMORY_BYTES},
    });
    const closed=once(proc,"exit");
    const lines=createInterface({input:proc.stdout})[Symbol.asyncIterator]();
    let id=0;
    async function rpc(method,params){
        proc.stdin.write(JSON.stringify({jsonrpc:"2.0",id:++id,method,params})+"\n");
        const res=JSON.parse((await lines.next()).value);
        assert.equal(res.id,id);
        assert(!res.error && !res.result.isError,JSON.stringify(res.error || res.result.content?.[0]?.text?.slice(0,150)));
        return res.result.structuredContent;
    }
    async function call(name,args) {return rpc("tools/call",{name,arguments:args});}
    try{
        await rpc("initialize",{protocolVersion:"2025-06-18",capabilities:{},clientInfo:{name:"benchmark",version:"1"}});
        proc.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
        const {analysis_id,sha256}=await call("load_artifact",{path:resolve(apk)});
        const hash=createHash("sha256");
        let offset=0,pages=0,cursor;
        const names=[];
        const start=performance.now();
        for(;;){
            const page=await call(tool,{analysis_id,limit,...(peer?{cursor}:{offset}),...selector});
            if(comparePeer){
                if(!peer)assert.equal(page.sha256,sha256);
                const ids=peer?page.classes:page.items.map(row=>row.class_name);
                pages++;
                for(const name of ids)names.push(name);
                offset+=ids.length;
                const next=peer?page.next_cursor:page.next_offset;
                if(next==null){assert.equal(offset,page.total);break;}
                assert(ids.length>0 && next!==cursor && offset<page.total);
                cursor=next;
                continue;
            }
            assert.equal(page.artifact_sha256 ?? page.sha256,sha256);
            if(mode==="calls" && bin===after)assert.equal(page.query_cache.hit,pages>0);
            delete page.query_cache;
            hash.update(JSON.stringify(page));
            pages++;
            offset+=page.items.length;
            if(page.next_offset===null){
                assert.equal(offset,page.total);
                break;
            }
            assert(page.items.length && page.next_offset===offset);
        }
        const ms=performance.now()-start;
        const memory=profile?workerMemory(proc.pid):undefined;
        if(comparePeer)hash.update(JSON.stringify(names.sort()));
        await call("close_artifact",{analysis_id});
        return {sha256,pages,rows:offset,digest:hash.digest("hex"),ms,memory};
    }finally{
        proc.stdin.end();
        assert.equal((await closed)[0],0);
    }
}
for(let i=0;i<Number(process.env.PAIRS || 3);i++){
    const r={};
    for(const path of (i%2?[after,before]:[before,after]))r[path]=await collect(path);
    const {ms:beforeMs,memory:beforeMemory,...a}=r[before];
    const {ms:afterMs,memory:afterMemory,...b}=r[after];
    assert.deepEqual(a,b);
    console.log(JSON.stringify({i,tool,limit,beforeMs,afterMs,beforeSha256,afterSha256,beforeMemory,afterMemory,...a}));
}
