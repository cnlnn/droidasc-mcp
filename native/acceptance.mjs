import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { crc32, deflateRawSync } from "node:zlib";
import { fixtureEnv } from "./fixture-env.mjs";

// Produce a small deflated JAR independently of the server, with no JDK or zip CLI.
function archive(files) {
    const local = [], central = [];
    let offset = 0;
    for (const [path, data] of files) {
        const name = Buffer.from(path);
        const payload = deflateRawSync(data);
        const header = Buffer.alloc(30);
        header.writeUInt32LE(0x04034b50);
        header.writeUInt16LE(20, 4);
        header.writeUInt16LE(0x800, 6);
        header.writeUInt16LE(8, 8);
        header.writeUInt32LE(crc32(data), 14);
        header.writeUInt32LE(payload.length, 18);
        header.writeUInt32LE(data.length, 22);
        header.writeUInt16LE(name.length, 26);
        const record = Buffer.alloc(46);
        record.writeUInt32LE(0x02014b50);
        record.writeUInt16LE(20, 4);
        header.copy(record, 6, 4);
        record.writeUInt32LE(offset, 42);
        local.push(header, name, payload);
        central.push(record, name);
        offset += header.length + name.length + payload.length;
    }
    const directory = Buffer.concat(central);
    const end = Buffer.alloc(22);
    end.writeUInt32LE(0x06054b50);
    end.writeUInt16LE(files.length, 8);
    end.writeUInt16LE(files.length, 10);
    end.writeUInt32LE(directory.length, 12);
    end.writeUInt32LE(offset, 16);
    return Buffer.concat([...local, directory, end]);
}

const bin = resolve(process.argv[2]);
const apk = resolve(process.argv[3]);
const corpus = process.argv.slice(4).map(p=>resolve(p));
const bundle = process.env.NATIVE_TEST_AAB && resolve(process.env.NATIVE_TEST_AAB);
const tmp = mkdtempSync(join(tmpdir(), "native-accept-"));
const child = spawn(bin, [], {
    stdio: ["pipe", "pipe", "inherit"],
    env: fixtureEnv([tmp, dirname(apk),...corpus.map(dirname),...(bundle?[dirname(bundle)]:[])].join(delimiter)),
});
const closed = once(child, "close");
const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
const digest = data => createHash("sha256").update(data).digest("hex");
let id = 0;
async function rpc(method, params) {
    child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: ++id, method, params }) + "\n");
    const response = JSON.parse((await lines.next()).value);
    assert.equal(response.id, id);
    assert(!response.error, JSON.stringify(response.error));
    return response.result;
}
async function call(name, args, error = false) {
    const result = await rpc("tools/call", { name, arguments: args });
    assert.equal(Boolean(result.isError), error, name + ": " + JSON.stringify(result).slice(0, 300));
    return result.structuredContent;
}
async function collect(name, args) {
    const rows = [];
    for (;;) {
        const page = await call(name, { ...args, offset: rows.length, limit: 1 });
        assert(page.items.length <= 1);
        rows.push(...page.items);
        if (page.next_offset == null) return rows;
        assert.equal(page.items.length, 1);
        assert.equal(page.next_offset, rows.length);
    }
}

// Independent, optional SDK oracles. Keep APK content out of the test log.
async function oracle(tool, args, pattern, project) {
    const proc = spawn(join(process.env.NATIVE_ANDROID_TOOLS,tool), args,
        {stdio:["ignore","pipe","inherit"]});
    const done = once(proc,"close");
    const rows=[];
    for await(const line of createInterface({input:proc.stdout})){
        const hit=pattern.exec(line);
        if(hit)rows.push(project(hit));
    }
    assert.equal((await done)[0],0);
    return rows.sort();
}
async function matchPages(name,key,expected,project,limit){
    const values=[];
    for(;;){
        const page=await call(name,{...key,offset:values.length,limit});
        assert.equal(page.total,expected.length);
        for(const item of page.items)values.push(project(item));
        if(page.next_offset==null)break;
        assert(page.items.length && page.next_offset===values.length);
    }
    const hash=rows=>digest(JSON.stringify(rows));
    assert.equal(hash(values.sort()),hash(expected),name+" identity mismatch");
    console.log("PASS SDK equality",name,values.length,hash(expected));
}

try {
    const init = await rpc("initialize", {
        protocolVersion: "2025-06-18", capabilities: {},
        clientInfo: { name: "native-acceptance", version: "1" },
    });
    assert(init.capabilities.tools);
    child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
    const jar = join(tmp, "归档 + resource.jar");
    const path = "assets/数据 + file.bin";
    const bytes = Buffer.from(Array.from({ length: 1043 }, (_, i) => i % 256));
    const lib = "lib/arm64-v8a/libfixture.so";
    const entries = [
        ["META-INF/MANIFEST.MF", Buffer.from("Manifest-Version: 1.0\r\n\r\n")],
        [path, bytes], [lib, Buffer.from("fixture")],
    ];
    const zip = archive(entries);
    writeFileSync(jar, zip);
    const opened = await call("load_artifact", { path: jar });
    assert.equal(opened.sha256, digest(zip));
    assert.deepEqual(opened.dex_entries, []);
    const handle = { analysis_id: opened.analysis_id };
    writeFileSync(jar, "changed after open");
    const summary = await call("apk_get_summary", handle);
    assert.equal(summary.sha256, opened.sha256);
    assert.equal(summary.entry_count, entries.length);
    assert.equal(summary.dex_count, 0);
    assert.deepEqual(summary.abis, ["arm64-v8a"]);
    const rows = await collect("apk_list_entries", handle);
    assert.deepEqual(rows.map(r => r.path).sort(), entries.map(([p]) => p).sort());
    assert.deepEqual((await collect("apk_list_entries", { ...handle, prefix: "assets/" })).map(r => r.path), [path]);
    assert.deepEqual((await collect("apk_list_native_libraries", handle)).map(r => r.path), [lib]);
    let offset = 0;
    const chunks = [];
    for (;;) {
        const page = await call("apk_get_resource_content", { ...handle, path, byte_offset: offset, max_bytes: 97 });
        assert.equal(page.sha256, digest(bytes));
        const chunk = Buffer.from(page.data_base64, "base64");
        assert(chunk.length > 0 && chunk.length <= 97);
        chunks.push(chunk);
        offset += chunk.length;
        assert(offset <= bytes.length);
        if (page.next_byte_offset == null) break;
        assert.equal(page.next_byte_offset, offset);
    }
    assert.deepEqual(Buffer.concat(chunks), bytes);
    writeFileSync(jar,archive([[path,Buffer.from("changed")],[lib,entries[2][1]]]));
    const revision=await call("load_artifact",{path:jar});
    const changes=await call("apk_diff_entries",{left_analysis_id:opened.analysis_id,right_analysis_id:revision.analysis_id});
    assert.equal(changes.counts.modified,1);
    assert.equal(changes.counts.removed,1);
    assert.equal(changes.counts.unchanged,1);
    assert((await call("close_artifact",{analysis_id:revision.analysis_id})).closed);
    await call("apk_get_resource_content", { ...handle, path: "absent" }, true);
    await call("apk_list_classes", handle, true);
    assert((await call("close_artifact", handle)).closed);
    await call("apk_get_summary", handle, true);
    console.log("PASS resource-only JAR, snapshot, inventory and resource pages:", chunks.length);
    if(bundle){
        const {analysis_id,sha256}=await call("load_artifact",{path:bundle});
        const base=await call("apk_get_bundle_manifest",{analysis_id});
        assert.equal(base.artifact_sha256,sha256);
        assert.equal(base.module,"base");
        assert.equal(base.entry,"base/manifest/AndroidManifest.xml");
        const raw=await call("apk_get_resource_content",{analysis_id,path:base.entry,max_bytes:1});
        assert.equal(base.manifest_sha256,raw.sha256);
        assert.equal(base.component_count,base.components.length);
        assert(base.package_name);
        await call("apk_get_bundle_manifest",{analysis_id,module:"not-present"},true);
        assert((await call("close_artifact",{analysis_id})).closed);
        console.log("PASS selected AAB declaration inventory",base.package_name,base.component_count);
    }

    const left = await call("load_artifact", { path: apk });
    const right = await call("load_artifact", { path: apk });
    assert.notEqual(left.analysis_id, right.analysis_id);
    assert.equal(left.sha256, digest(readFileSync(apk)));
    const query = { analysis_id: left.analysis_id, class_name: "Lorg/example/droidascfixture/MethodCases;" };
    const outline = await call("apk_get_class_outline", query);
    const manifest = await call("apk_get_manifest", {analysis_id:left.analysis_id});
    const xml=await call("apk_get_resource_xml",{analysis_id:left.analysis_id,path:"AndroidManifest.xml",limit:1});
    assert.equal(xml.root_name,"manifest");
    assert.equal(xml.next_offset,1);
    assert.equal(xml.entry_sha256,manifest.manifest_sha256);
    const signing=await call("apk_get_signing_info",{analysis_id:left.analysis_id});
    assert.equal(signing.verification_performed,false);
    assert.equal(signing.artifact_sha256,left.sha256);
    assert(signing.signing_block?.scheme_pairs?.length || signing.meta_inf_files.length);
    console.log("PASS compiled XML and signing inventory");
    assert.equal(manifest.package_name, "org.example.droidascfixture");
    assert(manifest.components.some(row=>row.name.endsWith(".MainActivity") && row.exported === true));
    assert.equal(manifest.artifact_sha256,left.sha256);
    const symbols=await call("apk_list_resources",{analysis_id:left.analysis_id,limit:1});
    const table=await call("apk_get_resource_content",{analysis_id:left.analysis_id,path:"resources.arsc"});
    assert.equal(Buffer.from(table.data_base64,"base64").readUInt32LE(8),0);
    assert.equal(symbols.total,0);
    assert.deepEqual(symbols.items,[]);
    const hits = await collect("apk_search_members", {analysis_id:left.analysis_id,query:"choose",kind:"method"});
    assert.equal(hits.filter(row=>row.class_name===query.class_name && row.method_descriptor.includes("->choose(")).length,2);
    console.log("PASS manifest and exact overload navigation",manifest.package_name);
    const methods = await collect("apk_list_methods", query);
    const names = list => list.map(m => m.method_descriptor).sort();
    assert.deepEqual(names(methods), names(outline.methods));
    assert.equal(names(methods).filter(m => m.includes("->choose(")).length, 2);
    const hierarchy = await call("apk_get_class_hierarchy", query);
    assert(hierarchy.external_types.includes("Ljava/lang/Object;"));
    assert(hierarchy.items.some(edge => edge.from === query.class_name
        && edge.to === "Lorg/example/droidascfixture/GenericValue;"
        && edge.relation === "implemented_interface"
        && edge.definition_resolution === "supplied"));
    const diff = await call("apk_diff", { left_analysis_id: left.analysis_id, right_analysis_id: right.analysis_id });
    assert.deepEqual(diff.items, []);
    for (const path of corpus) {
        const opened = await call("load_artifact", {path});
        const key = {analysis_id:opened.analysis_id};
        assert.equal(opened.sha256,digest(readFileSync(path)));
        const m = await call("apk_get_manifest", key);
        const symbols=await call("apk_list_resources",{...key,limit:2});
        assert.equal(symbols.next_offset,2);
        assert.match(symbols.items[0].resource_id,/^0x[0-9a-fA-F]{8}$/);
        const values=await call("apk_get_resource_values",{...key,id:symbols.items[0].id});
        assert.equal(values.total,symbols.items[0].configuration_count);
        assert.equal(values.effective_configuration_selected,false);
        console.log("PASS symbols",m.package_name,symbols.total);
        const classes = await call("apk_list_classes",{...key,limit:1});
        const delta = await call("apk_diff",{left_analysis_id:left.analysis_id,right_analysis_id:key.analysis_id,limit:2});
        assert(delta.total > 2);
        assert.equal(delta.next_offset,2);
        assert.equal(m.component_count,m.components.length);
        console.log("PASS corpus",m.package_name,opened.dex_entries.length,"DEX",classes.total,"classes",m.component_count,"components",delta.total,"class changes");
        if(process.env.NATIVE_ANDROID_TOOLS){
            const ids=await oracle("aapt2",["dump","resources",path],/^    resource (0x[0-9a-fA-F]+) /,x=>Number(x[1]));
            await matchPages("apk_list_resources",key,ids,row=>row.id,500);
            const names=await oracle("dexdump",[path],/^  Class descriptor  : '(.*)'$/,x=>x[1]);
            await matchPages("apk_list_classes",key,names,row=>row.class_name,2048);
        }
        assert((await call("close_artifact",key)).closed);
    }
    for (const { analysis_id } of [left, right]) assert((await call("close_artifact", { analysis_id })).closed);
    const status=await call("server_status",{});
    assert.equal(status.open_count,0);
    assert.equal(status.private_bytes,0);
    console.log("PASS APK method pagination, hierarchy and same-APK diff:", methods.length, "methods");
} finally {
    child.stdin.end();
    const [code] = await closed;
    rmSync(tmp, { recursive: true, force: true, maxRetries: 3 });
    assert.equal(code, 0);
}
