/* Generate the project fixtures from the python branch checkout. Point DEX041_FIXTURES at the resulting directory on main:
PYTHONPATH=tests:src .venv/bin/python -B -c 'from test_native_dex041 import shared_container
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
p=Path("artifacts/native-041-tests")
p.mkdir(exist_ok=True)
for mode in ("none","forward","backward_compat"):
    data=shared_container(("A","B"),mode)
    (p/(mode+".dex")).write_bytes(data)
    with ZipFile(p/(mode+".apk"),"w",ZIP_DEFLATED) as z: z.writestr("classes.dex",data)
(p/"corrupt.dex").write_bytes(data[:-1]+bytes([data[-1]^1]))
(p/"truncated.dex").write_bytes(data[:-1])'
node native/dex041_smoke.mjs native/target/release/droidasc-native artifacts/native-041-tests
*/
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { createInterface } from "node:readline";

const [, , program, root] = process.argv;
const child = spawn(program, [], {stdio: ["pipe", "pipe", "inherit"]});
const lines = createInterface({input: child.stdout})[Symbol.asyncIterator]();
let id = 0;
function write(message) {
    child.stdin.write(JSON.stringify({jsonrpc: "2.0", ...message}) + "\n");
}
async function rpc(method, params) {
    write({method, params, id: ++id});
    const message = JSON.parse((await lines.next()).value);
    assert.equal(message.id, id);
    assert(!message.error, JSON.stringify(message.error));
    return message.result;
}
async function call(name, args) {
    const result = await rpc("tools/call", {name, arguments: args});
    assert(!result.isError, JSON.stringify(result));
    return result.structuredContent;
}
function digest(path) {
    return createHash("sha256").update(readFileSync(path)).digest("hex");
}
async function check(path) {
    const original = digest(path);
    const {analysis_id, sha256, dex_entries} = await call("load_artifact", {path});
    try {
        assert.equal(sha256, original);
        assert.equal(dex_entries.length, 2);
        assert.notEqual(dex_entries[0], dex_entries[1]);
        const classes = await call("apk_list_classes", {analysis_id});
        assert.deepEqual(classes.items.map(row => row.class_name), ["Loracle/A;", "Loracle/B;"]);
        for (const [i, row] of classes.items.entries()) {
            assert.equal(row.dex_entry, dex_entries[i]);
            const q = {analysis_id, class_name: row.class_name};
            const methods = await call("apk_list_methods", q);
            const method_descriptor = row.class_name + "->hello()Ljava/lang/String;";
            assert(methods.items.some(m => m.method_descriptor === method_descriptor));
            for (const args of [q, {...q, method_descriptor}]) {
                const page = await call("apk_get_class_source", args);
                assert.equal(page.sha256, original);
                assert.equal(page.dex_entry, dex_entries[i]);
                assert(page.source.includes(i ? "value-B" : "value-A"), page.source);
                assert(!page.source.includes(i ? "value-A" : "value-B"));
                assert.equal(createHash("sha256").update(page.source).digest("hex"), page.source_sha256);
            }
        }
    } finally {
        assert((await call("close_artifact", {analysis_id})).closed);
    }
    assert.equal(digest(path), original);
    console.log("PASS", path);
}
try {
    await rpc("initialize", {
        protocolVersion: "2025-06-18", capabilities: {}, clientInfo: {name: "dex041", version: "1"}
    });
    write({method: "notifications/initialized"});
    for (const mode of ["none", "forward", "backward_compat"]) {
        for (const ext of [".dex", ".apk"]) await check(join(root, mode + ext));
    }
    for (const name of ["corrupt.dex", "truncated.dex"]) {
        const path = join(root, name);
        const result = await rpc("tools/call", {name: "load_artifact", arguments: {path}});
        assert(result.isError);
        assert.match(result.structuredContent.error, /DEX 041/);
        console.log("PASS rejected", path);
    }
} finally {
    child.stdin.end();
}
