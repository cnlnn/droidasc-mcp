// Matched stdio spot check. Both processes read the same files from the working tree.
import {spawn} from "node:child_process";
import {once} from "node:events";
import {resolve} from "node:path";
import {createInterface} from "node:readline";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";

const [, , binary, python, ...inputs] = process.argv;
assert(inputs.length);
const hash=path=>createHash("sha256").update(readFileSync(path)).digest("hex");
const binarySha256=hash(binary);
const baselineSha256=process.env.NATIVE_BASELINE==="1"?hash(python):undefined;
async function trial(native) {
    const rust=native || process.env.NATIVE_BASELINE==="1";
    const start = performance.now();
    const child = spawn(native ? binary : python, rust ? [] : ["-B", "-m", "asc_mcp"], {
        stdio: ["pipe","pipe","inherit"],
        env: rust ? {PATH:"",HOME:process.env.HOME,TMPDIR:process.env.TMPDIR} : {...process.env, ASC_MCP_TRANSPORT:"stdio"},
    });
    const closed = once(child, "close");
    const lines = createInterface({input:child.stdout})[Symbol.asyncIterator]();
    let id = 0;
    async function rpc(method, params) {
        child.stdin.write(JSON.stringify({jsonrpc:"2.0",id:++id,method,params})+"\n");
        for (;;) {
            const line = await lines.next();
            assert(!line.done, "server stopped");
            const msg = JSON.parse(line.value);
            if (msg.id !== id) continue;
            assert(!msg.error, JSON.stringify(msg.error));
            return msg.result;
        }
    }
    async function call(name,args) {
        const r=await rpc("tools/call",{name,arguments:args});
        assert(!r.isError,JSON.stringify(r.content).slice(0,250));
        return r.structuredContent;
    }
    const runs = [];
    try {
        await rpc("initialize",{protocolVersion:"2025-06-18",capabilities:{},clientInfo:{name:"comparison",version:"1"}});
        child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
        const initMs = performance.now()-start;
        for (const path of inputs) {
            const t = performance.now();
            const {analysis_id,sha256} = await call("load_artifact",{path:resolve(path)});
            const opened=performance.now();
            const manifest=await call("apk_get_manifest",{analysis_id});
            const end=performance.now();
            assert(!manifest.next_offset);
            const pkg=manifest.package_name;
            const components=manifest.components.map(({kind,name})=>{
                const full=name.startsWith(".")?pkg+name:name.includes(".")?name:pkg+"."+name;
                return kind+":"+full;
            }).sort();
            runs.push({sha256,pkg,components,initMs,loadMs:opened-t,manifestMs:end-opened});
            await call("close_artifact",{analysis_id});
        }
        runs.completeMs=performance.now()-start;
        return runs;
    } finally {
        child.stdin.end();
        assert.equal((await closed)[0],0);
    }
}
const repeats = Number(process.env.PAIRS || 3);
assert(Number.isSafeInteger(repeats) && repeats>0);
for(let pair=0;pair<repeats;pair++){
    const results={};
    for(const n of pair%2?[false,true]:[true,false]) results[n]=await trial(n);
    for(const [i,a] of results.true.entries()){
        const b=results.false[i];
        assert(a.sha256 && a.pkg);
        assert.equal(a.sha256,b.sha256);
        assert.equal(a.pkg,b.pkg);
        assert.deepEqual(a.components,b.components);
        const ms=x=>[x.initMs,x.loadMs,x.manifestMs].map(t=>Number(t.toFixed(2)));
        console.log(JSON.stringify({pair,pkg:a.pkg,components:a.components.length,sha256:a.sha256,binarySha256,baselineSha256,native:ms(a),peer:ms(b),
            ...(i===0?{completeMs:[results.true.completeMs,results.false.completeMs]}:{})}));
    }
}
