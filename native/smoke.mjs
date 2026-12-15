import {spawn} from "node:child_process";
import {createInterface} from "node:readline";
import assert from "node:assert/strict";

const child=spawn(process.argv[2],[],{stdio:["pipe","pipe","inherit"]});
const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
let id=0;
async function rpc(method,params){
    child.stdin.write(JSON.stringify({jsonrpc:"2.0",id:++id,method,params})+"\n");
    const message=JSON.parse((await lines.next()).value);
    assert.equal(message.id,id);
    assert(!message.error,JSON.stringify(message.error));
    return message.result;
}
async function call(name,args){
    const result=await rpc("tools/call",{name,arguments:args});
    assert(!result.isError,JSON.stringify(result));
    return result.structuredContent;
}
try {
    const init=await rpc("initialize",{protocolVersion:"2025-06-18",capabilities:{},clientInfo:{name:"test",version:"1"}});
    assert(init.capabilities.tools);
    child.stdin.write(JSON.stringify({jsonrpc:"2.0",method:"notifications/initialized"})+"\n");
    console.log((await rpc("tools/list",{})).tools.map(t=>t.name));
    const {analysis_id}=await call("load_artifact",{path:process.argv[3]});
    const prefix="Lorg/example/droidascfixture/MethodCases;";
    const constants=await call("apk_get_string_constants",{analysis_id,class_name:prefix});
    assert(constants.items.some(c=>c.value==="UNICODE_METHOD"));
    const first=await call("apk_search_strings",{analysis_id,query:"_overload",limit:1});
    assert.equal(first.next_offset,1);
    const next=await call("apk_search_strings",{analysis_id,query:"_overload",offset:first.next_offset});
    assert.deepEqual([...first.items,...next.items].map(r=>r.value).sort(),["INTEGER_OVERLOAD","STRING_OVERLOAD"]);
    const usage=await call("apk_find_string_references",{analysis_id,value:"INTEGER_OVERLOAD"});
    assert.equal(usage.total,1);
    assert(usage.items[0].method_descriptor.includes("choose(I)"));
    const body=await call("apk_search_method_bodies",{analysis_id,query:"RETURN-object"});
    assert(body.items.some(i=>i.method_descriptor.includes("choose(I)") && i.opcode==="return-object"));
    console.log("PASS paged DEX text, class constants, literal usage and instruction search");
    const manifest=await call("apk_get_manifest",{analysis_id,include_xml:true});
    assert(manifest.xml.includes('package="org.example.droidascfixture"'));
    assert.equal((await call("apk_list_classes",{analysis_id,query:"mEtHoDCaSeS"})).total,1);
    const metadata=await call("apk_list_entries",{analysis_id,kind:"metadata"});
    assert(metadata.items.some(e=>e.path==="AndroidManifest.xml"));
    assert(metadata.items.every(e=>e.kind==="metadata"));
    const filter={analysis_id,class_name:"fixture/Prob",fuzzy_class:true,exact_name:false};
    const calls=await call("apk_find_method_references",{...filter,method_name:"arke"});
    assert.equal(calls.total,1);
    assert.match(calls.items[0].target_descriptor,/Probe;->marker\(/);
    const fields={...filter,field_name:"isit",field_type:"I",limit:1};
    const field=await call("apk_find_field_references",fields);
    assert.equal(field.total,3);
    const nextField=await call("apk_find_field_references",{...fields,offset:field.next_offset});
    assert.equal(nextField.offset,1);
    assert.equal((await call("apk_find_field_references",{...fields,exact_name:true})).total,0);
    console.log("PASS XML option, filtered classes and entries, fuzzy and exact member selectors");
    const list=await call("apk_list_classes",{analysis_id,prefix});
    assert.equal(list.total,1);
    const q={analysis_id,class_name:list.items[0].class_name};
    const full=await call("apk_get_class_source",q);
    assert.match(full.source,/return new int\[\] \{7\};/);
    const offset=Array.from(full.source.slice(0,full.source.indexOf("café")+4)).length;
    const suffix=await call("apk_get_class_source",{...q,offset});
    assert.equal(suffix.source,Array.from(full.source).slice(offset).join(""));
    assert.equal((await call("apk_get_class_source",q)).source,full.source);
    const outline=await call("apk_get_class_outline",q);
    const arrayId=prefix+"->arrays([[Ljava/lang/String;J)[I";
    assert(outline.methods.some(m=>m.method_descriptor===arrayId));
    const exactArray=await call("apk_get_class_source",{...q,method_descriptor:arrayId});
    assert.match(exactArray.source,/return new int\[\] \{7\};/);
    const methods=outline.methods.filter(m=>m.method_descriptor.includes("->choose("));
    assert.equal(methods.length,2);
    for(const {method_descriptor} of methods){
        const params={...q,method_descriptor};
        const a=await call("apk_get_class_source",{...params,limit:12});
        const b=await call("apk_get_class_source",{...params,offset:a.next_offset});
        assert.equal(a.source_sha256,b.source_sha256);
        const text=a.source+b.source;
        assert.equal(text.includes("INTEGER_OVERLOAD"),method_descriptor.includes("(I)"));
        assert.equal(text.includes("STRING_OVERLOAD"),!method_descriptor.includes("(I)"));
    }
    assert((await call("close_artifact",{analysis_id})).closed);
    assert((await rpc("tools/call",{name:"apk_list_classes",arguments:{analysis_id}})).isError);
    console.log("PASS");
}finally{ child.stdin.end(); }
