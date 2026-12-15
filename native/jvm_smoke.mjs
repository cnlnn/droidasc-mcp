// node native/jvm_smoke.mjs BIN JDK_HOME (JDK 11+ builds fixtures only)
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { fixtureEnv } from "./fixture-env.mjs";

const bin = resolve(process.argv[2]);
const jdk = process.argv[3] || process.env.JAVA_HOME;
const tmp = mkdtempSync(join(tmpdir(), "jvm-accept-"));
const fixtures = fileURLToPath(new URL("../tests/fixtures/java/jvm_source/", import.meta.url));
const digest = path => createHash("sha256").update(readFileSync(path)).digest("hex");
const base = "example/handoff/Variant.class";
const inner = "example/handoff/Variant$Inner.class";
const v11 = "META-INF/versions/11/" + base;
function run(tool, args) {
    const command = jdk ? join(jdk, "bin", tool + (process.platform === "win32" ? ".exe" : "")) : tool;
    return execFileSync(command, args, { cwd: tmp, encoding: "utf8" });
}

async function verify() {
    const child = spawn(bin, [], {
        stdio: ["pipe", "pipe", "inherit"],
        env: fixtureEnv(tmp),
    });
    const done = once(child, "close");
    const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
    let id = 0;
    async function rpc(method, params) {
        child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: ++id, method, params }) + "\n");
        const message = JSON.parse((await lines.next()).value);
        assert.equal(message.id, id);
        assert(!message.error, JSON.stringify(message.error));
        return message.result;
    }
    async function call(name, args, error = false) {
        const result = await rpc("tools/call", { name, arguments: args });
        assert.equal(Boolean(result.isError), error, JSON.stringify(result).slice(0, 300));
        return result.structuredContent;
    }
    try {
        await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "jvm", version: "1" } });
        child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
        for (const [file, prefix] of [["classes.jar", ""], ["library.aar", "classes.jar!/"]]) {
            const path = join(tmp, file);
            const { analysis_id } = await call("load_artifact", { path });
            const listing = [];
            for (;;) {
                const page = await call("apk_list_jvm_classes", {
                    analysis_id, prefix: "example.handoff.", offset: listing.length, limit: 1,
                });
                assert.equal(page.total, 3);
                assert.equal(page.items.length, 1);
                listing.push(...page.items);
                if (page.next_offset == null) break;
                assert.equal(page.next_offset, listing.length);
            }
            assert.deepEqual(listing.map(row => row.path).sort(), [base, inner, v11].map(s => prefix + s).sort());
            assert.equal((await call("apk_list_jvm_classes", {analysis_id, prefix: "example/handoff/Variant$"})).total, 1);
            assert.equal((await call("apk_list_jvm_classes", {analysis_id, offset: 3})).items.length, 0);
            for (const entry of listing) {
                const member = entry.class_entry;
                const q = { analysis_id, path: entry.path };
                const row = await call("apk_get_jvm_class_outline", q);
                assert.equal(entry.class_name, row.binary_name);
                assert.equal(entry.class_size_bytes, row.class_size_bytes);
                assert.equal(entry.jvm_release, row.jvm_release);
                assert.equal(row.class_entry, member);
                assert.equal(row.container_entry, prefix ? "classes.jar" : null);
                assert.equal(row.class_major_version, member === v11 ? 55 : 52);
                assert.equal(row.jvm_release, member === v11 ? 11 : undefined);
                assert.equal(row.binary_name, member === inner ? "example.handoff.Variant$Inner" : "example.handoff.Variant");
                assert.equal(row.class_sha256, digest(join(tmp, "compiled", member)));
                assert.equal(row.artifact_sha256, digest(path));
                assert.equal(row.crc_verified, true);
                assert.equal(row.superclass, "java/lang/Object");
                assert.deepEqual(row.fields.map(f => f.name), member === base ? ["count"] : []);
                assert(row.methods.some(m => m.name === "marker" && m.has_code));
                const descriptors = [...row.fields, ...row.methods].map(m => m.descriptor);
                const expected = [...run("javap", ["-p", "-s", "compiled/" + member]).matchAll(/descriptor:\s+(\S+)/g)].map(m => m[1]);
                assert.deepEqual(descriptors, expected);
            }
            await call("apk_get_jvm_class_outline", { analysis_id, path: prefix + "absent.class" }, true);
            await call("close_artifact", { analysis_id });
        }
        console.log("PASS six JAR/AAR JVM physical selections against javap, missing entries rejected");
    } finally {
        child.stdin.end();
        assert.equal((await done)[0], 0);
    }
}

try {
    mkdirSync(join(tmp, "compiled/META-INF/versions/11"), { recursive: true });
    run("javac", ["--release", "8", "-d", "compiled", join(fixtures, "base/Variant.java")]);
    run("javac", ["--release", "11", "-d", "compiled/META-INF/versions/11", join(fixtures, "v11/Variant.java")]);
    run("jar", ["cf", "classes.jar", "-C", "compiled", "."]);
    run("jar", ["cf", "library.aar", "classes.jar"]);
    await verify();
} finally {
    rmSync(tmp, { recursive: true, force: true, maxRetries: 3 });
}
