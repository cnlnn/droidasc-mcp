// Usage: node native/graph_smoke.mjs BIN tests/fixtures/android/app/build/outputs/apk/debug/app-debug.apk
import {spawn} from "node:child_process";
import {createInterface} from "node:readline";
import assert from "node:assert/strict";

const child = spawn(process.argv[2], [], {stdio:["pipe","pipe","inherit"]});
const lines = createInterface({input:child.stdout})[Symbol.asyncIterator]();
let id = 0;
async function rpc(method, params) {
    child.stdin.write(JSON.stringify({jsonrpc:"2.0", id:++id, method, params})+"\n");
    const response = JSON.parse((await lines.next()).value);
    assert.equal(response.id, id);
    assert(!response.error, JSON.stringify(response.error));
    return response.result;
}
async function call(name, args) {
    const result = await rpc("tools/call", {name, arguments:args});
    assert(!result.isError, JSON.stringify(result));
    return result.structuredContent;
}
try {
    await rpc("initialize", {protocolVersion:"2025-06-18", capabilities:{}, clientInfo:{name:"graph", version:"1"}});
    child.stdin.write(JSON.stringify({jsonrpc:"2.0",method:"notifications/initialized"})+"\n");
    const {analysis_id, sha256} = await call("load_artifact", {path:process.argv[3]});
    const tool = "apk_get_call_graph";
    const base = "Lorg/example/droidascfixture/";
    const marker = base+"Probe;->marker()Ljava/lang/String;";
    const describe = base+"Probe;->describe()Ljava/lang/String;";
    const activity = base+"MainActivity;->onCreate(Landroid/os/Bundle;)V";
    const bridge = base+"MethodCases;->value()Ljava/lang/Object;";
    const value = base+"MethodCases;->value()Ljava/lang/String;";
    const graph = (method_descriptor,direction,depth,params={}) =>
        call(tool,{analysis_id,method_descriptor,direction,depth,...params});
    const incoming = await graph(marker,"callers",2);
    assert.deepEqual(await call("get_call_graph",{analysis_id,method_descriptor:marker,direction:"callers",depth:2}),incoming);
    const probe=base+"Probe;";
    assert.deepEqual(await call("get_class_hierarchy",{analysis_id,class_name:probe}),
        await call("apk_get_class_hierarchy",{analysis_id,class_name:probe}));
    const {query_cache: firstCache, ...unified} = await call("find_references",{analysis_id,kind:"method",descriptor:marker});
    const {query_cache: nextCache, ...legacy} = await call("apk_find_references",{analysis_id,kind:"method",descriptor:marker});
    assert.deepEqual(unified, legacy);
    assert.equal(nextCache.hit, firstCache.stored);
    const classes=await call("search_symbols",{analysis_id,kind:"class",query:"Probe"});
    assert(classes.items.some(c=>c.class_name===probe));
    const literal = {analysis_id,kind:"method",query:"mArKeR",match_mode:"exact",limit:1};
    const mixed = await call("search_symbols",literal);
    assert.equal(mixed.total,2);
    assert.equal(mixed.query_cache.hit,false);
    const more = await call("search_symbols",{...literal,cursor:mixed.next_cursor});
    assert.equal(more.query_cache.hit,true);
    assert.notDeepEqual(mixed.items,more.items);
    assert.equal((await call("search_symbols",{...literal,case_sensitive:true})).total,0);
    assert.equal((await call("search_symbols",{...literal,match_mode:"prefix",query:"mArk"})).total,2);
    assert((await rpc("tools/call",{name:"search_symbols",arguments:{...literal,cursor:mixed.next_cursor,case_sensitive:true}})).isError);
    const source=await call("export_sources",{analysis_id,class_name:probe,limit:51});
    assert.equal(source.next_offset,51);
    const diagnostics=await call("get_decompilation_diagnostics",{analysis_id,class_name:probe});
    assert.equal(diagnostics.source_sha256,source.source_sha256);
    assert.equal(diagnostics.compiled,null);
    const found=await call("search_source",{analysis_id,class_name:probe,query:"marker"});
    assert(found.items.some(row=>row.text.includes("marker")));
    const reuse=await call("search_source",{analysis_id,class_name:probe,query:"marker",include_diagnostics:true});
    assert.equal(reuse.query_cache.hit,true);
    assert.deepEqual(reuse.diagnostics.projections,diagnostics.projections);
    assert.equal(incoming.sha256,sha256);
    assert.equal(incoming.runtime_target_resolution,"not_performed");
    assert.equal(incoming.offset_unit,"code_units_from_method_start");
    assert(incoming.items.some(r=>r.depth===1 && r.caller===describe &&
        r.callee===marker && r.instruction_offset===0 && r.opcode==="invoke-virtual" && r.dex_entry));
    assert(incoming.items.some(r=>r.depth===2 && r.caller===activity && r.callee===describe));
    const outgoing = await graph(activity,"callees",2);
    assert(outgoing.items.some(r=>r.depth===2 && r.caller===describe && r.callee===marker));
    const first = await graph(activity,"callees",1);
    assert.deepEqual(first.items,outgoing.items.filter(r=>r.depth===1));
    assert(outgoing.total>1);
    let offset=0;
    const rows=[];
    do {
        const page=await graph(activity,"callees",2,{limit:2,offset});
        assert.equal(page.total,outgoing.total);
        assert(page.next_offset===null || page.next_offset>offset);
        rows.push(...page.items);
        offset=page.next_offset;
    } while (offset!==null);
    assert.deepEqual(rows,outgoing.items);
    const link=await graph(bridge,"callees",1);
    assert.deepEqual(link.items.map(r=>r.callee),[value]);
    assert.equal((await graph(value,"callees",1)).total,0);
    assert((await rpc("tools/call",{name:tool,arguments:{analysis_id,
        method_descriptor:base+"MethodCases;->choose()I",direction:"callees",depth:1}})).isError);
    assert((await call("close_artifact",{analysis_id})).closed);
    console.log("PASS exact static call graph, direction, breadth and pagination");
} finally {
    child.stdin.end();
}
