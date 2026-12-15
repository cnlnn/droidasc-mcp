// Offline consistency check of a paired stdio run. Does not invoke either server.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { isDeepStrictEqual } from "node:util";
import { references } from "./catalog-cases.mjs";

const [dir,bin] = process.argv.slice(2);
assert(dir, "usage: node native/catalog-check.mjs EVIDENCE_DIRECTORY [BINARY]");
const read = name => JSON.parse(readFileSync(join(dir,name+".json")));
const digest = file => createHash("sha256").update(readFileSync(file)).digest("hex");
const summary = read("summary"), peer = read("peer"), native = read("native");
const rows = read("rows"), params = read("params");
if (bin) assert.equal(summary.binaryHash,digest(bin));
assert.equal(summary.fixtureHash,digest("tests/fixtures/android/app/build/outputs/apk/debug/app-debug.apk"));
assert.equal(summary.peerServerHash,digest("artifacts/aimard-asc-mcp/asc_mcp/server.py"));
for (const name of ["catalog.mjs","catalog-cases.mjs","fixture-env.mjs","catalog-type.mjs"])
    assert.equal(summary.scripts[name],digest(join("native",name)),name);
assert.equal(summary.typeFixture.sha256,digest(join(dir,"type-pagination/classes.dex")));
assert.equal(summary.typeFixture.sourceSha256,digest(join(dir,"type-pagination/TwoCreators.java")));
assert.deepEqual(peer.typePagination.sites,native.typePagination.sites);
assert.equal(native.typePagination.sites.length,2);
const contracts = [
    ...peer.catalogs.tools.map(t=>["tool",t.name,Object.keys(t.inputSchema.properties??{})]),
    ...peer.catalogs.templates.map(t=>["template",t.name,[...t.uriTemplate.matchAll(/\{([^}]+)\}/g)].map(m=>m[1])]),
    ...peer.catalogs.prompts.map(t=>["prompt",t.name,t.arguments.map(a=>a.name)]),
];
assert.deepEqual(rows.map(r=>[r.kind,r.name]),contracts.map(([kind,name])=>[kind,name]));
assert.deepEqual(params.map(p=>[p.kind,p.name,p.key]),
    contracts.flatMap(([kind,name,args])=>args.map(k=>[kind,name,k])));
for (const arm of [peer,native]) {
    assert(!arm.log.some(e=>e.name==="apk_scan_secrets"));
    assert.equal(arm.cases.apk_scan_secrets.status,"excluded");
    assert.equal(arm.cases.load_artifact.observed,summary.fixtureHash);
    assert.equal(arm.cases.close_artifact.observed,true);
    assert.equal(arm.typePagination.sha256,summary.typeFixture.sha256);
    const calls=arm.typePagination.calls.map(id=>arm.log[id-1]);
    assert(calls.every(r=>r.ok));
    assert.equal(calls.length,arm===peer?4:5);
    for (const call of calls.slice(1,-1)){
        assert.equal(call.name,"apk_find_type_instructions");
        assert.equal(call.selectors.type_name,"Lfixture/Target;");
        assert.equal(call.selectors.limit,1);
    }
    assert(calls[1].page.next_cursor);
    assert.equal(calls[2].selectors.cursor,calls[1].page.next_cursor);
    assert.equal(calls[2].page.next_cursor??null,null);
    if (arm===native) {
        assert.equal(calls[1].page.next_offset,1);
        assert.equal(calls[3].selectors.offset,1);
    }
    const selectors=name=>arm.cases[name].calls.map(id=>arm.log[id-1].selectors);
    for (const name of references){
        const events=arm.cases[name].calls.map(id=>arm.log[id-1]);
        assert(events.length>0 && events.every(e=>e.name===name && e.ok));
        assert(events.some(e=>e.page.total===0 && e.page.hint?.trim()),name+" missing empty result hint");
        assert(events.some(e=>e.page.total>0 && !e.page.hint),name+" missing positive result");
    }
    for(const event of arm.log){
        if (!event.page?.next_cursor) continue;
        const next=arm.log[event.id];
        assert.equal(next.name,event.name);
        assert.deepEqual(next.selectors,{...event.selectors,cursor:event.page.next_cursor});
        assert.equal(next.page.total,event.page.total);
    }
    if (arm===native){
        for (const name of ["apk_disassemble_method","apk_get_call_graph"]){
            const options=selectors(name);
            const markers=options.filter(o=>o.class_name==="Lorg/example/droidascfixture/Probe;" && o.method_name==="marker" && !o.direction);
            assert(markers.some(o=>o.descriptor==="()Ljava/lang/String;"));
            assert(markers.some(o=>!("descriptor" in o)));
            assert(options.some(o=>o.method_descriptor && !o.direction));
            assert.deepEqual(new Set(options.filter(o=>o.method_name==="choose").map(o=>o.descriptor)),
                new Set(["(I)Ljava/lang/String;","(Ljava/lang/String;)Ljava/lang/String;"]));
        }
    }
    for (const kind of ["method","field"]) {
        const options=selectors("apk_find_"+kind+"_references");
        for (const fuzzy of [true,false]) for(const exact of [true,false])
            assert(options.some(o=>o.fuzzy_class===fuzzy && o.exact_name===exact));
    }
    assert.deepEqual(selectors("apk_get_manifest").map(q=>q.include_xml),[true,false]);
    assert(selectors("apk_list_classes").some(q=>q.query==="mEtHoDCaSeS"));
    assert.deepEqual(new Set(selectors("apk_list_entries").map(q=>q.kind)),
        new Set(["dex","asset","metadata","resource","native","other",undefined]));
    for (const entry of Object.values(arm.cases)) {
        if (entry.status!=="ok") continue;
        assert(entry.calls.length);
        for(const id of entry.calls) {
            const event=arm.log[id-1];
            assert(event.id===id && event.ok && event.bytes>0);
            assert.match(event.sha256,/^[a-f0-9]{64}$/);
        }
    }
}
for (const row of rows) {
    const p=peer.cases[row.name], n=native.cases[row.name];
    assert.equal(row.peer,p.status);
    assert.equal(row.native,n.status);
    if (p.status==="ok" && n.status==="ok")
        assert.equal(row.status,isDeepStrictEqual(p.observed,n.observed)?"projection_match":"different");
}
for (const p of params) {
    if (p.kind!=="tool" || p.state==="excluded") continue;
    if (p.key==="cursor" || (["apk_get_call_graph","apk_disassemble_method"].includes(p.name) &&
        ["class_name","method_name","descriptor"].includes(p.key)) ||
        (p.name==="apk_find_type_instructions" && p.key==="type_name")) {
        assert.equal(p.target,p.key,p.name);
        assert(p.nativeSent && p.peerSent,p.name+" unsent "+p.key);
    }
}
for (const [list,key,counts] of [[rows,"status",summary.cases],[params,"kind",summary.parameters],[params,"state",summary.parameterStates]]) {
    const observed={};
    for (const row of list) observed[row[key]]=(observed[row[key]]??0)+1;
    assert.deepEqual(observed,counts);
}
console.log("PASS receipt consistency:",rows.length,"contracts,",params.length,"parameters,",summary.binaryHash);
