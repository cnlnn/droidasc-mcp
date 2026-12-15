// Compare the exact class text used by the compiler harness to the installed
// public stdio surface. This module only reads the harness-generated DEX.
import {spawn} from "node:child_process";
import {once} from "node:events";
import {delimiter, resolve} from "node:path";
import {createInterface} from "node:readline";
import {createHash} from "node:crypto";
import assert from "node:assert/strict";
import {fixtureEnv} from "./fixture-env.mjs";

function sha(text) {
    return createHash("sha256").update(text).digest("hex");
}

export async function checkStdio({binary,peer,py,arm,root,dex,digest,names,sources,units}) {
    const isNative = arm==="native";
    const child = isNative ?
        spawn(binary,[],{env:fixtureEnv(root),stdio:["pipe","pipe","inherit"]}):
        spawn(resolve(py),["-B","-m","asc_mcp"],{
            cwd: peer,
            env:{...process.env, ASC_MCP_TRANSPORT:"stdio", ASC_MCP_ALLOWED_ROOTS:root,
                PYTHONPATH:[peer,...(process.env.NATIVE_PEER_SITE||"").split(delimiter).filter(Boolean).map(p=>resolve(p))].join(delimiter)},
            stdio:["pipe","pipe","inherit"]
        });
    const exited = once(child,"close");
    const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
    const receipt = {transport:"stdio",entry:isNative?"native":"python -m asc_mcp",classes:{}};
    let id=0;
    function send(payload) {
        child.stdin.write(JSON.stringify({jsonrpc:"2.0",...payload})+"\n");
    }
    async function rpc(method,params) {
        send({method,params,id:++id});
        for (;;) {
            const raw = await lines.next();
            assert(!raw.done,arm+" stdio closed during "+method);
            const response=JSON.parse(raw.value);
            if(response.id===undefined && response.method)continue;
            assert.equal(response.id,id);
            assert(!response.error,JSON.stringify(response.error));
            return response.result;
        }
    }
    async function call(name,args) {
        const reply=await rpc("tools/call",{name,arguments:args});
        assert(!reply.isError,JSON.stringify(reply.content));
        return reply.structuredContent;
    }
    try {
        const init=await rpc("initialize",{protocolVersion:"2025-06-18",capabilities:{},clientInfo:{name:"quality",version:"1"}});
        receipt.server=init.serverInfo;
        receipt.protocolVersion=init.protocolVersion;
        send({method:"notifications/initialized"});
        const catalog=await rpc("tools/list",{});
        receipt.tools=catalog.tools.map(t=>t.name);
        assert(receipt.tools.includes("apk_get_class_source"));
        const {analysis_id,sha256}=await call("load_artifact",{path:dex});
        assert.equal(sha256,digest);
        receipt.dex_sha256=sha256;
        for (const name of names) {
            const class_name="Lquality/"+name+";";
            const enumCase=isNative && (name==="Direction" || name==="Priority");
            let offset=0, text="", pages=0;
            do {
                const args={analysis_id,class_name};
                if(enumCase)args.limit=37;
                if(offset)args.offset=offset;
                const page=await call("apk_get_class_source",args);
                assert.equal(typeof page.source,"string");
                if(enumCase){
                    assert.equal(page.offset,Array.from(text).length);
                    assert.equal(page.source_sha256,sha(sources[name]));
                }
                text+=page.source;
                pages++;
                if(page.next_offset==null)break;
                assert(page.next_offset>offset);
                offset=page.next_offset;
            }while(true);
            receipt.classes[name]={pages,sha256:sha(text),bytes:Buffer.byteLength(text),identical:text===sources[name]};
            if(enumCase){
                assert(pages>1);
                receipt.classes[name].enumDeclaration=new RegExp("\\benum\\s+"+name+"\\b").test(text);
                if(receipt.classes[name].enumDeclaration){
                    assert.doesNotMatch(text,/\$VALUES\b|\$values\s*\(|\bextends\s+(?:java\.lang\.)?Enum\b/);
                }
            }
            if(isNative && units && names.some(n=>n.startsWith(name+"$"))){
                const expected=names.filter(n=>n===name||n.startsWith(name+"$")).map(n=>"Lquality/"+n+";");
                const q={analysis_id,class_name,include_nested:true,limit:61};
                const head=await call("apk_get_class_source",q);
                assert.deepEqual(head.source_unit.members.map(m=>m.class_name),expected);
                if(name.startsWith("K")) assert(head.origin.kotlin_metadata);
                let page=head, unit="", count=0;
                const declarations=[];
                while(true){
                    assert.equal(page.offset,Array.from(unit).length);
                    declarations.push(...page.member_references.filter(r=>r.declaration));
                    unit+=page.source;
                    count++;
                    if(page.next_offset===null)break;
                    assert(page.next_offset>page.offset);
                    page=await call("apk_get_class_source",{...q,offset:page.next_offset});
                }
                assert.equal(sha(unit),head.source_sha256);
                const chars=Array.from(unit);
                for(const member of head.source_unit.members){
                    const simple=member.class_name.slice("Lquality/".length,-1);
                    assert(chars.slice(member.start,member.end).join("").includes("class "+simple));
                    if(simple!==name) assert(member.enclosing_method && member.anonymous);
                    assert(declarations.some(r=>r.declaring_class===member.class_name &&
                        r.start>=member.start && r.end<=member.end &&
                        chars.slice(r.start,r.end).join("")===(r.name==="<init>"?simple:r.name)));
                }
                assert.equal((await call("apk_get_class_source",{analysis_id,class_name})).source,text);
                assert((await rpc("tools/call",{name:"apk_get_class_source",arguments:{...q,method_descriptor:class_name+"-><init>()V"}})).isError);
                units[name]=unit;
                receipt.classes[name].combined={pages:count,sha256:sha(unit),members:head.source_unit.members};
            }
        }
        receipt.closed=(await call("close_artifact",{analysis_id})).closed;
        assert(receipt.closed);
        receipt.rpc_count=id;
    } finally {
        child.stdin.end();
        const [code,signal] = await exited;
        assert.equal(code,0,"stdio process failed: "+(signal||code));
    }
    return receipt;
}
