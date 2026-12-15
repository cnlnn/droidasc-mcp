// node native/compat-smoke.mjs BIN [app-debug.apk] [catalog type-pagination/classes.dex]
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {once} from "node:events";
import {mkdtempSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {delimiter,dirname,join,resolve} from "node:path";
import {createInterface} from "node:readline";
import {buildTypeFixture} from "./catalog-type.mjs";
import {fixtureEnv} from "./fixture-env.mjs";

const apk=resolve(process.argv[3] || "tests/fixtures/android/app/build/outputs/apk/debug/app-debug.apk");
const dir=mkdtempSync(join(tmpdir(),"compat-"));
try {
    // Each type appears at only one allocation site in the Android fixture.
    // Reuse the catalog's independently generated two-site fixture for paging.
    const dex=process.argv[4]?resolve(process.argv[4]):buildTypeFixture(dir).path;
    const child=spawn(resolve(process.argv[2]),[],{stdio:["pipe","pipe","inherit"],
        env:fixtureEnv([dirname(apk),dirname(dex)].join(delimiter))});
    const exited=once(child,"close");
    const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
    let id=0;
    const send=p=>child.stdin.write(JSON.stringify({jsonrpc:"2.0",...p})+"\n");
    async function rpc(method,params){
        send({method,params,id:++id});
        while(true){
            const next=await lines.next();
            assert(!next.done,"stdio closed during "+method);
            const msg=JSON.parse(next.value);
            if(msg.method && msg.id===undefined)continue;
            assert.equal(msg.id,id);
            assert(!msg.error,JSON.stringify(msg.error));
            return msg.result;
        }
    }
    async function call(name,args,reject=false){
        const result=await rpc("tools/call",{name,arguments:args});
        assert.equal(Boolean(result.isError),reject,name+" "+JSON.stringify(args)+" "+JSON.stringify(result).slice(0,250));
        return reject?JSON.stringify(result):result.structuredContent;
    }
    try {
        await rpc("initialize",{protocolVersion:"2025-06-18",capabilities:{},clientInfo:{name:"compat",version:"1"}});
        send({method:"notifications/initialized"});
        const tools=(await rpc("tools/list",{})).tools;
        const schema=name=>tools.find(t=>t.name===name)?.inputSchema;
        const open=async path=>({analysis_id:(await call("load_artifact",{path})).analysis_id});
        const a=await open(apk), b=await open(apk);
        assert.notEqual(a.analysis_id,b.analysis_id);
        const probe="Lorg/example/droidascfixture/Probe;";
        const owner="Lorg/example/droidascfixture/MethodCases;";
        const dotted="org.example.droidascfixture.MethodCases";

        async function paged(name,filter,changed,handle=a,other=b){
            const fields=schema(name).properties;
            for(const key of ["cursor","offset","limit"])assert(fields[key],name+" missing "+key);
            const args={...handle,...filter,limit:1};
            const all=await call(name,{...args,limit:100});
            assert(all.items.length>=2 && all.items.length<100,name+" requires a real second page");
            const first=await call(name,args);
            assert.deepEqual(first.items,all.items.slice(0,1));
            const cursor=first.next_cursor;
            assert.equal(typeof cursor,"string",name);
            assert(cursor.length && !/^\d+$/.test(cursor),name+" expected opaque cursor");
            assert.equal(first.next_offset,1,name);
            const continuation={...args,cursor};
            await call(name,{...continuation,offset:0},true);
            await call(name,{...continuation,...changed},true);
            await call(name,{...continuation,...other},true);
            await call(name,{...continuation,cursor:"invalid!"},true);
            const altered=(cursor[0]==="A"?"B":"A")+cursor.slice(1);
            await call(name,{...continuation,cursor:altered},true);
            const rest=await call(name,{...continuation,limit:all.total});
            assert.deepEqual(rest.items,all.items.slice(1),name);
            assert.equal(rest.next_cursor,null,name);
            const tail=await call(name,{...args,offset:all.total});
            assert.deepEqual(tail.items,[],name);
            assert.equal(tail.hint,undefined,name);
            const seen=[...first.items];
            let page=first;
            while(seen.length<all.items.length){
                assert(page.next_cursor,name);
                const old=await call(name,{...args,offset:seen.length});
                page=await call(name,{...args,cursor:page.next_cursor});
                assert.equal(page.items.length,1,name);
                assert.deepEqual(page.items,old.items,name);
                seen.push(...page.items);
            }
            assert(page.next_cursor==null,name+" leaked a final cursor");
            assert.deepEqual(seen,all.items,name);
            return {cursor,items:seen};
        }
        const classes=await paged("apk_list_classes",{prefix:"Lorg/example/"},{query:"Probe"});
        await paged("apk_list_entries",{},{kind:"metadata"});
        await call("apk_list_entries",{...a,prefix:"Lorg/example/",cursor:classes.cursor},true);
        await paged("apk_search_members",{query:"choose"},{kind:"field"});
        await paged("apk_search_strings",{query:"_overload"},{query:"marker"});
        await paged("apk_search_method_bodies",{query:"return-object"},{query:"const-string"});
        await paged("apk_find_string_references",{value:"_OVERLOAD"},{value:"INTEGER_OVERLOAD"});
        await paged("apk_find_method_references",{class_name:probe},{method_name:"marker"});
        await paged("apk_find_field_references",{class_name:probe,field_name:"visits"},{field_type:"Z"});
        const type="apk_find_type_instructions";
        const generic=(handle,descriptor)=>call("apk_find_references",{...handle,descriptor,kind:"type"});
        const direct=await generic(a,probe);
        assert.equal(direct.items.length,1);
        assert.deepEqual((await call(type,{...a,type_name:probe})).items,direct.items);
        for(const [name,filter] of [
            [type,{type_name:owner}],
            ["apk_find_string_references",{value:"MISSING_FIXTURE_LITERAL"}],
            ["apk_find_method_references",{class_name:probe,method_name:"missingMethod"}],
            ["apk_find_field_references",{class_name:probe,field_name:"missingField"}],
        ]){
            const empty=await call(name,{...a,...filter});
            assert.deepEqual(empty.items,[],name);
            assert.equal(typeof empty.hint,"string",name);
            assert(empty.hint.trim().length,name);
        }
        console.log("PASS Android fixture cursor and offset parity, rejection checks, type alias and empty hints");
        for(const name of ["apk_get_class_outline","apk_get_class_source"]){
            const old=await call(name,{...a,class_name:owner});
            const alias=await call(name,{...a,class_name:dotted});
            assert.deepEqual(alias,old,name);
        }
        for(const name of ["apk_disassemble_method","apk_get_call_graph"]){
            for(const key of ["class_name","method_name","descriptor","method_descriptor"])
                assert(schema(name).properties[key],name+" missing "+key);
            const unique=await call(name,{...a,method_descriptor:probe+"->describe()Ljava/lang/String;"});
            const graph=name==="apk_get_call_graph";
            const split=await call(name,{...a,class_name:probe,method_name:"describe"});
            assert.deepEqual(graph?split.callees:split,unique,name);
            if(graph) assert.deepEqual(split.callers,await call(name,{...a,method_descriptor:unique.method_descriptor,direction:"callers"}));
            const selectors={...a,class_name:dotted,method_name:"choose"};
            const full=probe+"->describe()Ljava/lang/String;";
            await call(name,{...a,method_descriptor:full,class_name:owner},true);
            await call(name,{...a,method_descriptor:full,method_name:"describe"},true);
            assert.deepEqual(await call(name,{...a,method_descriptor:full,class_name:probe}),unique,name);
            const error=await call(name,selectors,true);
            assert.match(error,/ambiguous/i);
            for(const descriptor of ["(I)Ljava/lang/String;","(Ljava/lang/String;)Ljava/lang/String;"]){
                assert(error.includes(descriptor),name+" missing overload "+descriptor);
                const old=await call(name,{...a,method_descriptor:owner+"->choose"+descriptor});
                const selected=await call(name,{...selectors,descriptor});
                assert.deepEqual(graph?selected.callees:selected,old,name);
            }
            await call(name,{...selectors,descriptor:"()V"},true);
        }
        for(const h of [a,b])assert((await call("close_artifact",h)).closed);
        console.log("PASS dotted class, exact selector, overload candidates, prototype and legacy method descriptor parity");
        const c=await open(dex), d=await open(dex);
        const target="Lfixture/Target;";
        const hits=await paged(type,{type_name:target},{type_name:"Lfixture/TwoCreators;"},c,d);
        assert.equal(hits.items.length,2);
        assert.deepEqual(hits.items,(await generic(c,target)).items);
        for(const h of [c,d])assert((await call("close_artifact",h)).closed);
        assert.equal((await call("server_status",{})).open_count,0);
        console.log("PASS separate type-pagination fixture, closed all handles;",id,"requests");
    } finally {
        child.stdin.end();
        assert.equal((await exited)[0],0);
    }
} finally {
    rmSync(dir,{recursive:true,force:true});
}
