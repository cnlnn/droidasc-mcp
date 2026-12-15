// node native/jvm_graph_smoke.mjs BIN [JDK_HOME]. The server gets no JDK.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { fixtureEnv } from "./fixture-env.mjs";

const binary = resolve(process.argv[2]);
const jdk = process.argv[3] || process.env.JAVA_HOME;
const tmp = mkdtempSync(join(tmpdir(), "JVM graph "));

function build() {
    function run(tool, ...args) {
        const exe = jdk ? join(jdk, "bin", tool + (process.platform === "win32" ? ".exe" : "")) : tool;
        execFileSync(exe, args, { cwd: tmp, stdio: "inherit" });
    }
    mkdirSync(join(tmp, "libs"));
    mkdirSync(join(tmp, "classes"));
    writeFileSync(join(tmp, "Probe.java"), `
package graph;
interface Work { void step(int n); }
class Base {}
class Target extends Base implements Work {
    int value;
    static int total;
    public void step(int n) { value = n; total += value; consume(); }
    void step() { step(1); }
    static void consume() {}
}
class Probe {
    static void entry(Target target, Work work) {
        target.step(4); target.step(); target.step(4); work.step(2);
    }
    static Runnable dynamic() { return Target::consume; }
}
`);
    run("javac", "-g:none", "-proc:none", "--release", "8", "-d", "classes", "Probe.java");
    run("jar", "cf", "full.jar", "-C", "classes", ".");
    run("jar", "cf", "classes.jar", "-C", "classes", "graph/Probe.class");
    run("jar", "cf", "libs/impl.jar", ...["Base", "Work", "Target"].flatMap(
        name => ["-C", "classes", "graph/" + name + ".class"]));
    run("jar", "cf", "library.aar", "classes.jar", "libs/impl.jar");
}

const entry = "Lgraph/Probe;->entry(Lgraph/Target;Lgraph/Work;)V";
const step = "Lgraph/Target;->step(I)V";
const overload = "Lgraph/Target;->step()V";
const iface = "Lgraph/Work;->step(I)V";
const consume = "Lgraph/Target;->consume()V";
const value = "Lgraph/Target;->value:I";
const total = "Lgraph/Target;->total:I";

// Fixed call sites, including two distinct invocations with identical endpoints.
const direct = [
    [entry, step, "invokevirtual", 2, 1],
    [entry, overload, "invokevirtual", 6, 1],
    [entry, step, "invokevirtual", 11, 1],
    [entry, iface, "invokeinterface", 16, 1],
];
const indirect = [[overload, step, "invokevirtual", 2, 2], [step, consume, "invokestatic", 16, 2]];
const accesses = [
    [step, value, "putfield", 2, 1], [step, total, "getstatic", 5, 1],
    [step, value, "getfield", 9, 1], [step, total, "putstatic", 13, 1],
];

function score(actual, expected) {
    const unmatched = expected.map(row => JSON.stringify(row));
    let hits = 0;
    for (const row of actual) {
        const index = unmatched.indexOf(JSON.stringify(row));
        if (index !== -1) {
            unmatched.splice(index, 1);
            hits++;
        }
    }
    return { hits, actual: actual.length, expected: expected.length,
        precision: actual.length ? hits / actual.length : 0, recall: hits / expected.length };
}

async function verify(file, call) {
    const { analysis_id } = await call("load_artifact", { path: join(tmp, file) });
    const origin = name => {
        const prefix = file === "full.jar" ? "" : name === "Probe" ? "classes.jar!/" : "libs/impl.jar!/";
        return prefix + "graph/" + name + ".class";
    };
    const query = (name, args, error) => call(name, { analysis_id, ...args }, error);
    async function collect(name, args) {
        const rows = [];
        let expected;
        do {
            const page = await query(name, { ...args, offset: rows.length, limit: 1 });
            assert.equal(page.runtime_resolution, "not_performed");
            assert.equal(page.artifact_unresolved_invokedynamic, 1);
            expected ??= page.total;
            assert.equal(page.total, expected);
            assert.equal(page.offset, rows.length);
            assert.equal(page.items.length, rows.length < expected ? 1 : 0);
            rows.push(...page.items);
            assert.equal(page.next_offset, rows.length < expected ? rows.length : null);
        } while (rows.length < expected);
        return rows;
    }
    const sites = rows => rows.map(row => {
        assert.equal(row.path, origin(row.from.split("/")[1].split(";")[0]));
        return [row.from, row.to, row.opcode, row.bytecode_offset, row.depth];
    });
    const graph = async (method_descriptor, direction, depth) =>
        sites(await collect("get_call_graph", { method_descriptor, direction, depth }));
    const refs = async (kind, descriptor) =>
        sites(await collect("find_references", { kind, descriptor, domain: "jvm" }));
    const check = (actual, expected) => assert.deepEqual([...actual].sort(), [...expected].sort());
    const one = ([a, b, op, at]) => [a, b, op, at, 1];
    try {
        check(await graph(entry, "callees", 1), direct);
        const calls = await graph(entry, "callees", 2);
        check(calls, [...direct, ...indirect]);
        check(await graph(consume, "callers", 3), [
            one(indirect[1]), indirect[0], [entry, step, "invokevirtual", 2, 2],
            [entry, step, "invokevirtual", 11, 2], [entry, overload, "invokevirtual", 6, 3],
        ]);
        check(await graph("Lgraph/Probe;->dynamic()Ljava/lang/Runnable;", "callees", 1), []);
        check(await refs("method", step), [direct[0], direct[2], one(indirect[0])]);
        check(await refs("method", overload), [direct[1]]);
        check(await refs("method", iface), [direct[3]]);
        const instanceSites = await refs("field", value);
        const staticSites = await refs("field", total);
        check(instanceSites, [accesses[0], accesses[2]]);
        check(staticSites, [accesses[1], accesses[3]]);
        check(await refs("type", "Lgraph/Target;"), [
            ...direct.slice(0, 3), ...indirect.map(one), ...accesses,
        ]);
        const symbols = await collect("search_symbols", { kind: "method", query: "step" });
        check(symbols.map(s => s.descriptor), [step, overload, iface]);
        const hierarchy = class_name => query("get_class_hierarchy", { class_name });
        const target = await hierarchy("graph.Target");
        assert.equal(target.path, origin("Target"));
        check(target.parents, ["graph/Base", "graph/Work"]);
        assert.deepEqual(target.children, []);
        for (const name of ["graph.Base", "graph.Work"]) {
            assert.deepEqual((await hierarchy(name)).children, [{ class_name: "graph/Target", path: origin("Target") }]);
        }
        await query("get_call_graph", { method_descriptor: entry, path: origin("Target") }, true);
        await query("get_call_graph", { method_descriptor: entry, depth: 0 }, true);
        console.log("PASS", file, JSON.stringify({
            calls: score(calls, [...direct, ...indirect]),
            fields: score([...instanceSites, ...staticSites], accesses),
            parents: score(target.parents, ["graph/Base", "graph/Work"]),
        }));
    } finally {
        await call("close_artifact", { analysis_id });
    }
}

async function main() {
    build();
    const child = spawn(binary, [], { stdio: ["pipe", "pipe", "inherit"], env: fixtureEnv(tmp) });
    const done = once(child, "close");
    const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
    let id = 0;
    async function rpc(method, params) {
        child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: ++id, method, params }) + "\n");
        const msg = JSON.parse((await lines.next()).value);
        assert.equal(msg.id, id);
        assert(!msg.error, JSON.stringify(msg.error));
        return msg.result;
    }
    async function call(name, args, error = false) {
        const result = await rpc("tools/call", { name, arguments: args });
        assert.equal(Boolean(result.isError), error, JSON.stringify(result).slice(0, 500));
        return result.structuredContent;
    }
    try {
        await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "graph", version: "1" } });
        child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
        for (const file of ["full.jar", "library.aar"]) await verify(file, call);
    } finally {
        child.stdin.end();
        assert.equal((await done)[0], 0);
    }
}

try {
    await main();
} finally {
    rmSync(tmp, { recursive: true, force: true, maxRetries: 3 });
}
