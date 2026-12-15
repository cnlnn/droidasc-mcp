// DROIDASC_MCP_VINEFLOWER_JAR=... node native/jvm_source_smoke.mjs BIN JDK_HOME
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { fixtureEnv } from "./fixture-env.mjs";

const binary = resolve(process.argv[2]);
const jdk = resolve(process.argv[3] || process.env.JAVA_HOME);
const compiler = process.env.FIXTURE_JDK || jdk;
const backend = process.env.DROIDASC_MCP_VINEFLOWER_JAR ? "vineflower" : "cfr";
const jarKey = "DROIDASC_MCP_" + backend.toUpperCase() + "_JAR";
const jar = resolve(process.env[jarKey]);
const jdkTool = name => join(name === "java" ? jdk : compiler, "bin", name + (process.platform === "win32" ? ".exe" : ""));
const hash = data => createHash("sha256").update(data).digest("hex");
const fixtures = fileURLToPath(new URL("../tests/fixtures/java/jvm_source/", import.meta.url));
const tmp = mkdtempSync(join(tmpdir(), "jvm source "));
const privateJar = join(tmp, "trusted backend.jar");
const base = "example/handoff/Variant.class";
const inner = "example/handoff/Variant$Inner.class";
const v11 = "META-INF/versions/11/" + base;
const markers = [[base, "release-eight"], [inner, "exact-inner-member"], [v11, "release-eleven"]];

async function verify(options, failure) {
    const env = fixtureEnv(tmp, { DROIDASC_MCP_JAVA: jdkTool("java"), ...options });
    const child = spawn(binary, [], { env, stdio: ["pipe", "pipe", "inherit"] });
    const done = once(child, "close");
    const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
    let id = 0;
    async function rpc(method, params) {
        child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: ++id, method, params }) + "\n");
        const reply = JSON.parse((await lines.next()).value);
        assert.equal(reply.id, id);
        assert(!reply.error, JSON.stringify(reply.error));
        return reply.result;
    }
    async function call(name, args, expectedError = false) {
        const result = await rpc("tools/call", { name, arguments: args });
        assert.equal(Boolean(result.isError), expectedError, JSON.stringify(result).slice(0, 350));
        return result.structuredContent;
    }
    try {
        await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "vf", version: "1" } });
        child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
        const tool = "apk_get_jvm_class_source";
        for (const [file, prefix] of [["classes.jar", ""], ["lib.aar", "classes.jar!/"]]) {
            const path = join(tmp, file);
            const { analysis_id } = await call("load_artifact", { path });
            const listing = await call("apk_list_jvm_classes", { analysis_id });
            assert.deepEqual(listing.items.map(row => row.path).sort(), markers.map(([entry]) => prefix + entry).sort());
            if (failure) {
                const q = { analysis_id, path: prefix + base };
                const result = await call(tool, q, true);
                assert.match(JSON.stringify(result), failure);
                assert.equal((await call("apk_get_jvm_class_outline", q)).class_entry, base);
                await call("close_artifact", { analysis_id });
                break;
            }
            for (const [member, marker] of markers) {
                const q = { analysis_id, path: prefix + member };
                let page = await call(tool, { ...q, limit: 71 });
                const digest = page.source_sha256;
                let source = "";
                assert(page.has_more);
                assert.equal(page.source_reused, false);
                renameSync(privateJar, privateJar + ".disabled");
                for (;;) {
                    assert.equal(page.class_entry, member);
                    assert.equal(page.container_entry, prefix ? "classes.jar" : null);
                    assert.equal(page.class_sha256, hash(readFileSync(join(tmp, "classes", member))));
                    assert.equal(page.artifact_sha256, hash(readFileSync(path)));
                    assert.equal(page.source_sha256, digest);
                    assert.equal(page.backend, backend);
                    source += page.source;
                    if (!page.has_more) break;
                    assert.equal(page.next_offset, Array.from(source).length);
                    page = await call(tool, { ...q, offset: page.next_offset, limit: 4096 });
                    assert.equal(page.source_reused, true);
                }
                renameSync(privateJar + ".disabled", privateJar);
                assert.equal(hash(source), digest);
                const info = await call("get_decompilation_diagnostics", q);
                assert.equal(info.source_sha256, digest);
                assert.equal(info.backend, backend);
                const hits = await call("search_source", {...q, query: marker});
                assert(hits.items.some(line => line.text.includes(marker)));
                const exported = await call("export_sources", {...q, limit: 16});
                assert.equal(exported.source, Array.from(source).slice(0,16).join(""));
                assert.equal(page.total, Array.from(source).length);
                for (const [, value] of markers) assert.equal(source.includes(value), value === marker);
            }
            await call(tool, { analysis_id, path: prefix + "missing.class" }, true);
            await call("close_artifact", { analysis_id });
        }
    } finally {
        child.stdin.end();
        assert.equal((await done)[0], 0);
    }
}

try {
    mkdirSync(join(tmp, "classes/META-INF/versions/11"), { recursive: true });
    execFileSync(jdkTool("javac"), ["--release", "8", "-d", "classes", join(fixtures, "base/Variant.java")], { cwd: tmp });
    execFileSync(jdkTool("javac"), ["--release", "11", "-d", "classes/META-INF/versions/11", join(fixtures, "v11/Variant.java")], { cwd: tmp });
    execFileSync(jdkTool("jar"), ["cf", "classes.jar", "-C", "classes", "."], { cwd: tmp });
    execFileSync(jdkTool("jar"), ["cf", "lib.aar", "classes.jar"], { cwd: tmp });
    await verify({}, /backend_unavailable/);
    await verify({ [jarKey]: jar, DROIDASC_MCP_MAX_OUTPUT_BYTES: "8" }, /output exceeds/);
    if (jdk === resolve(compiler)) {
        // Closing stdout is not proof of exit. The worker must reap the JVM
        // before returning the timeout and still answer the outline request.
        const slow = join(tmp, "slow.jar");
        writeFileSync(join(tmp, "Slow.java"), `
import java.io.File;
import java.nio.file.Files;
class Slow {
    public static void main(String[] args) throws Exception {
        File jar = new File(Slow.class.getProtectionDomain().getCodeSource().getLocation().toURI());
        String pid = java.lang.management.ManagementFactory.getRuntimeMXBean().getName().split("@")[0];
        Files.write(jar.toPath().resolveSibling("slow.pid"), pid.getBytes("UTF-8"));
        System.out.close();
        Thread.sleep(60000);
    }
}`);
        execFileSync(jdkTool("javac"), ["--release", "8", "Slow.java"], { cwd: tmp });
        execFileSync(jdkTool("jar"), ["cfe", slow, "Slow", "Slow.class"], { cwd: tmp });
        await verify({ [jarKey]: slow, DROIDASC_MCP_JAVA_TIMEOUT_SECONDS: "3" }, /deadline exceeded/);
        const pid = Number(readFileSync(join(tmp, "slow.pid"), "utf8"));
        assert(Number.isSafeInteger(pid) && pid > 1);
        assert.throws(() => process.kill(pid, 0), { code: "ESRCH" });
        console.log("PASS JVM deadline, exit reaping and worker reuse");
    }
    copyFileSync(jar, privateJar);
    await verify({ [jarKey]: privateJar });
    console.log("PASS", backend, "JAR/AAR, six selections, page reconstruction, missing backend, output budget");
} finally {
    rmSync(tmp, { recursive: true, force: true, maxRetries: 3 });
}
