import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { exportSources, options } from "./export-sources.mjs";

const sha = value => createHash("sha256").update(value).digest("hex");
const source = "class A { /* 🙂 */ }";
const artifact = { analysis_id: "id", sha256: sha("fixture"), dex_entries: [] };
function output(t) {
    const parent = mkdtempSync(join(tmpdir(), "sources-"));
    t.after(() => rmSync(parent, { recursive: true, force: true }));
    return join(parent, "out");
}
function fixture(keys, transform = page => page) {
    return async (method, args) => {
        if (method === "load_artifact") return artifact;
        if (method === "close_artifact") return { closed: true };
        const { offset, domain } = args;
        if (method === "apk_list_jvm_classes" || method === "apk_list_classes") {
            assert.equal(args.prefix, method === "apk_list_classes" ? "Lorg/demo/" : "");
            return { sha256: artifact.sha256, total: keys.length, next_offset: offset + 1 < keys.length ? offset + 1 : null,
                items: [{ path: keys[offset], class_name: keys[offset] }] };
        }
        assert.equal(method, "export_sources");
        const selector = domain === "jvm" ? args.path : args.class_name;
        assert(keys.includes(selector));
        const chars = Array.from(source);
        const split = chars.indexOf("🙂") + 1;
        return transform({ selector, domain, offset, total: chars.length, page_unit: "unicode_code_points",
            source: chars.slice(offset, offset ? undefined : split).join(""), source_sha256: sha(source),
            artifact_sha256: artifact.sha256, next_offset: offset ? null : split });
    };
}

test("preserves exact hostile selectors without using them in paths", async t => {
    const dest = output(t);
    const keys = ["classes.jar!/../../x.class", "C:\\CON.class"];
    const opts = options(["input", dest]);
    const report = await exportSources(fixture(keys), opts);
    assert.deepEqual(report.failures, []);
    assert.deepEqual(report.files.map(f => f.selector), keys);
    for (const row of report.files) {
        assert.match(row.file, /^[a-f0-9]{64}\.java$/);
        assert.equal(readFileSync(join(dest, row.file), "utf8"), source);
    }
    assert.deepEqual(JSON.parse(readFileSync(join(dest, "manifest.json"))), report);
    await assert.rejects(exportSources(fixture(keys), opts), { code: "EEXIST" });
});

test("package filters and partial failures preserve other classes", async t => {
    const dest = output(t);
    const keys = ["Lorg/demo/First;", "Lorg/demo/Second;"];
    const report = await exportSources(fixture(keys, page => page.selector === keys[0] ?
        { ...page, source_sha256: sha("wrong") } : page), options(["in", dest, "--domain", "dex", "--package", "org.demo"]));
    assert.equal(report.files[0].selector, keys[1]);
    assert.equal(report.failures[0].selector, keys[0]);
    assert.match(report.failures[0].error, /SHA-256/);
    assert.equal(readdirSync(dest).length, 2);
});

test("exact selection rejects stalled source pages and conflicting arguments", async t => {
    const dest = output(t);
    assert.throws(() => options(["in", dest, "--class", "a", "--package", "b"]));
    const report = await exportSources(fixture(["a"], page => ({ ...page, next_offset: 0 })),
        options(["in", dest, "--class", "a"]));
    assert.equal(report.failures[0].selector, "a");
    assert.deepEqual(readdirSync(dest), ["manifest.json"]);
});

test("project filenames preserve Java names but not arbitrary paths", async t => {
    const dest = output(t);
    const keys = ["Lorg/demo/A;", "Lorg/demo/B;"];
    const run = fixture(keys, page => ({...page, project:{
        java_name: page.selector === keys[0] ? "org.demo.A" : "org.demo.CON",
        descriptor: page.selector
    }}));
    const report = await exportSources(run, options(["in",dest,"--domain","dex","--package","org.demo","--layout","project"]));
    assert.equal(report.files.length,1);
    assert.equal(report.files[0].project.descriptor,keys[0]);
    assert.match(report.files[0].file,/^[a-f0-9]{64}\/A.java$/);
    assert.equal(readFileSync(join(dest,report.files[0].file),"utf8"),source);
    assert.match(report.failures[0].error,/unsafe Java basename/);
    assert.throws(()=>options(["in",dest,"--layout","project","--domain","jvm"]));
});
