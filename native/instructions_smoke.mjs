// Usage: node native/instructions_smoke.mjs BIN tests/fixtures/android/app/build/outputs/apk/debug/app-debug.apk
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
    await rpc("initialize", {protocolVersion:"2025-06-18", capabilities:{}, clientInfo:{name:"instructions", version:"1"}});
    child.stdin.write(JSON.stringify({jsonrpc:"2.0",method:"notifications/initialized"})+"\n");
    const {analysis_id, sha256} = await call("load_artifact", {path:process.argv[3]});
    const tool = "apk_disassemble_method";
    const owner = "Lorg/example/droidascfixture/MethodCases;->";
    const probe = "Lorg/example/droidascfixture/Probe;->";
    const inspect = (method_descriptor, params={}) => call(tool, {analysis_id,method_descriptor,...params});
    const array = owner+"arrays([[Ljava/lang/String;J)[I";
    const first = await inspect(array, {limit:2});
    assert.equal(first.sha256, sha256);
    assert.equal(first.has_code, true);
    assert.equal(first.next_offset,2);
    assert.equal(first.offset_unit,"code_units_from_method_start");
    assert.equal(first.page_unit,"instructions");
    assert.equal(first.items[0].literal,7);
    assert.equal(first.items[1].target_descriptor,"[I");
    assert.equal(first.items[1].opcode,"filled-new-array");
    assert.deepEqual(first.items[1].registers,first.items[0].registers);
    const tail = await inspect(array, {offset:first.next_offset});
    assert.equal(tail.next_offset,null);
    const items = first.items.concat(tail.items);
    assert.deepEqual(items.map(row => row.instruction_offset),[0,1,4,5]);
    assert.equal(items.reduce((n,row)=>n+row.width,0),first.code_units);
    assert.deepEqual((await inspect(array)).items,items);
    const bridge = await inspect(owner+"value()Ljava/lang/Object;");
    assert.equal(bridge.items[0].target_descriptor,owner+"value()Ljava/lang/String;");
    const marker = await inspect(probe+"marker()Ljava/lang/String;");
    assert.deepEqual(marker.items.filter(row => row.target_descriptor === probe+"visits:I")
        .map(row=>[row.opcode,row.instruction_offset]),[["iget",0],["iput",4]]);
    const native = await inspect(owner+"nativeCase()V");
    assert.equal(native.has_code,false);
    assert.equal(native.total,0);
    assert.deepEqual(native.items,[]);
    for (const method_descriptor of [owner+"choose",owner+"choose()I"]) {
        assert((await rpc("tools/call",{name:tool,arguments:{analysis_id,method_descriptor}})).isError);
    }
    assert((await call("close_artifact",{analysis_id})).closed);
    console.log("PASS exact DEX instructions, direct operands, paging and no-code methods");
} finally {
    child.stdin.end();
}
