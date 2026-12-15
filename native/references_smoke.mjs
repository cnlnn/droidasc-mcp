// Usage: node native/references_smoke.mjs BIN tests/fixtures/android/app/build/outputs/apk/debug/app-debug.apk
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
    await rpc("initialize", {protocolVersion:"2025-06-18", capabilities:{}, clientInfo:{name:"refs", version:"1"}});
    child.stdin.write(JSON.stringify({jsonrpc:"2.0",method:"notifications/initialized"})+"\n");
    const {analysis_id, sha256} = await call("load_artifact", {path:process.argv[3]});
    const usage = async () => (await call("server_status", {})).private_bytes;
    const baseline = await usage();
    const capacity = process.env.DROIDASC_MCP_MAX_DEX_SESSION_BYTES;
    const noSpace = Number(capacity) === baseline;
    async function refs(kind, descriptor, params={}) {
        const page = await call("apk_find_references", {analysis_id,kind,descriptor,...params});
        assert.equal(page.sha256, sha256);
        assert.equal(page.offset_unit, "code_units_from_method_start");
        assert.equal(page.instruction_scan_complete, true);
        assert.equal(page.descriptor, descriptor);
        return page;
    }
    const cases = "Lorg/example/droidascfixture/MethodCases;->";
    const probe = "Lorg/example/droidascfixture/Probe;->";
    const method_descriptor = cases + "arrays([[Ljava/lang/String;J)[I";
    const class_name = cases.slice(0, -2);
    const outline = await call("apk_get_class_outline", {analysis_id, class_name});
    assert(outline.methods.some(m => m.method_descriptor === method_descriptor));
    const arrays = await call("apk_get_class_source", {analysis_id, class_name, method_descriptor});
    assert(arrays.member_references.some(link =>
        link.declaration && link.name === "arrays" &&
        link.descriptor === "([[Ljava/lang/String;J)[I"));
    const bridge = await refs("method", cases+"value()Ljava/lang/String;");
    assert.equal(bridge.query_cache.hit,false);
    if (noSpace) assert.equal(bridge.query_cache.stored,false);
    if (capacity === undefined) assert.equal(bridge.query_cache.stored,true);
    const repeat = await refs("method", cases+"value()Ljava/lang/String;");
    assert.equal(repeat.query_cache.hit,bridge.query_cache.stored);
    assert.deepEqual(repeat.items,bridge.items);
    assert(bridge.items.some(r => r.caller===cases+"value()Ljava/lang/Object;" &&
        r.instruction_offset===0 && r.opcode==="invoke-virtual"));
    let start = 0, found = false;
    do {
        const array = await refs("type", "[I", {offset:start});
        found ||= array.items.some(r => r.caller===method_descriptor &&
            r.instruction_offset===1 && r.opcode==="filled-new-array");
        assert(array.next_offset === null || array.next_offset > start);
        start = array.next_offset;
    } while (start !== null);
    assert(found);
    const reads = [];
    let offset = 0;
    let cached = false;
    do {
        const page = await refs("field",probe+"visits:I",{limit:1,offset});
        assert.equal(page.query_cache.hit,cached);
        cached = page.query_cache.stored;
        if (noSpace) assert.equal(cached,false);
        if (capacity === undefined) assert.equal(cached,true);
        reads.push(...page.items);
        assert(page.next_offset === null || page.next_offset===offset+1);
        offset = page.next_offset;
    } while (offset !== null);
    const full = await refs("field",probe+"visits:I",{limit:reads.length});
    assert.equal(full.query_cache.hit,cached);
    assert.deepEqual(full.items,reads);
    if (cached) assert(await usage() > baseline);
    if (noSpace) assert.equal(await usage(),baseline);
    const marker = reads.filter(r => r.caller===probe+"marker()Ljava/lang/String;");
    assert.deepEqual(marker.map(r => [r.instruction_offset,r.opcode,r.access]),
        [[0,"iget","read"],[4,"iput","write"]]);
    const missing = await refs("field",probe+"visits:J");
    assert.equal(missing.total,0);
    assert.equal(missing.query_cache.hit,false);
    assert.equal(await usage(),baseline);
    const replaced = await refs("field",probe+"visits:I",{limit:reads.length});
    assert.equal(replaced.query_cache.hit,false);
    assert.deepEqual(replaced.items,reads);
    assert((await call("close_artifact",{analysis_id})).closed);
    assert.equal(await usage(),0);
    console.log("PASS exact DEX method, field, type operands, paging and cache cleanup", {cached});
} finally {
    child.stdin.end();
}
