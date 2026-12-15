// Only MCP discovery requests. This does not call tools or execute prompt workflows.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { readFileSync } from "node:fs";
import { delimiter, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { pathToFileURL } from "node:url";
import { isDeepStrictEqual } from "node:util";
import { fixtureEnv } from "../fixture-env.mjs";

const pin = "848c711f1d80a1c2577283f1fa5f475ff734aa40";
const upstream = "https://github.com/aimardcr/asc-mcp.git";
const protocolVersion = "2025-06-18";
const collections = [
    ["tools", "tools/list", "tools", "name"],
    ["resources", "resources/list", "resources", "uri"],
    ["resources", "resources/templates/list", "resourceTemplates", "uriTemplate"],
    ["prompts", "prompts/list", "prompts", "name"],
];

export async function discover(rpc, init) {
    assert.equal(init.protocolVersion, protocolVersion, "protocol negotiation changed");
    const inventory = { server: init.serverInfo, protocolVersion, capabilities: init.capabilities };
    for (const [capability, method, key, identity] of collections) {
        assert(init.capabilities[capability], "unavailable: " + method);
        const ids = new Set(), cursors = new Set();
        const rows = inventory[key] = [];
        let cursor;
        do {
            const page = await rpc(method, cursor ? { cursor } : {});
            assert(Array.isArray(page[key]), "missing " + key);
            for (const item of page[key]) {
                const id = item[identity];
                assert(typeof id === "string" && id && !ids.has(id), "invalid or duplicate " + key);
                ids.add(id);
                rows.push(item);
            }
            cursor = page.nextCursor;
            if (cursor != null) {
                assert(typeof cursor === "string" && cursor && !cursors.has(cursor), "invalid or repeated cursor");
                cursors.add(cursor);
            }
        } while (cursor != null);
    }
    assert(inventory.tools.length, "empty tools catalog");
    return inventory;
}

async function session(command, args, env, run = discover) {
    const server = spawn(command, args, { env, stdio: ["pipe", "pipe", "inherit"] });
    const done = once(server, "close");
    const lines = createInterface({ input: server.stdout })[Symbol.asyncIterator]();
    let id = 0;
    const send = message => server.stdin.write(JSON.stringify({ jsonrpc: "2.0", ...message }) + "\n");
    async function rpc(method, params) {
        send({ id: ++id, method, params });
        for (;;) {
            const line = await lines.next();
            assert(!line.done, "MCP closed before " + method);
            const msg = JSON.parse(line.value);
            if (msg.id === undefined && msg.method) continue;
            assert.equal(msg.id, id);
            assert(!msg.error && msg.result, "MCP failed: " + method);
            return msg.result;
        }
    }
    try {
        const init = await rpc("initialize", { protocolVersion, capabilities: {}, clientInfo: { name: "inventory", version: "1" } });
        send({ method: "notifications/initialized" });
        assert.equal(init.protocolVersion, protocolVersion);
        return await run(rpc, init);
    } finally {
        server.stdin.end();
        assert.equal((await done)[0], 0, "MCP did not exit cleanly");
    }
}

function parameters(kind, entry) {
    if (!entry) return {};
    if (kind === "tools") {
        const { properties = {}, required = [] } = entry.inputSchema;
        return Object.fromEntries(Object.entries(properties).map(([key, schema]) =>
            [key, { required: required.includes(key), schema }]));
    }
    if (kind === "prompts") return Object.fromEntries((entry.arguments ?? []).map(p =>
        [p.name, { required: p.required ?? false, schema: p }]));
    if (kind === "resourceTemplates") return Object.fromEntries([...entry.uriTemplate.matchAll(/\{([^}]+)\}/g)]
        .map(([, name]) => [name, { required: true }]));
    return {};
}

function state(peer, candidate) {
    if (!candidate) return "missing";
    if (!peer) return "additional";
    return isDeepStrictEqual(peer, candidate) ? "identical" : "different";
}

export function compare(peer, candidate) {
    const rows = [], params = [];
    for (const [, , kind, identity] of collections) {
        const left = new Map(peer[kind].map(x => [x[identity], x]));
        const right = new Map(candidate[kind].map(x => [x[identity], x]));
        for (const key of new Set([...left.keys(), ...right.keys()])) {
            const a = left.get(key), b = right.get(key);
            const row = { kind, key, declaration: state(a, b) };
            if (kind === "tools" && a && b) {
                row.input = state(a.inputSchema, b.inputSchema);
                row.output = !a.outputSchema && !b.outputSchema ? "unspecified" : state(a.outputSchema, b.outputSchema);
            }
            rows.push(row);
            const x = parameters(kind, a), y = parameters(kind, b);
            for (const name of new Set([...Object.keys(x), ...Object.keys(y)])) {
                const l = Object.hasOwn(x, name) ? x[name] : null;
                const r = Object.hasOwn(y, name) ? y[name] : null;
                params.push({ kind, key, name, declaration: state(l, r),
                    newlyRequired: Boolean(a && r?.required && !l?.required),
                    peerRequired: l?.required ?? null, candidateRequired: r?.required ?? null });
            }
        }
    }
    const count = values => Object.fromEntries(["missing", "additional", "identical", "different"]
        .map(s => [s, values.filter(x => x.declaration === s).length]));
    return { scope: "discovery_only", behavior: "not_tested", counts: { entries: count(rows), parameters: count(params) }, rows, params };
}

export function prepare(binary, checkout, interpreter, allowedRoot) {
    assert(binary && checkout && interpreter, "usage: node native/benchmark/catalog.mjs BINARY PEER_CHECKOUT PYTHON");
    const bin = resolve(binary), root = resolve(checkout), python = resolve(interpreter);
    allowedRoot ??= root;
    const git = (...args) => execFileSync("git", args, { encoding: "utf8" }).trim();
    const sha = file => createHash("sha256").update(readFileSync(file)).digest("hex");
    function verifyPeer() {
        assert.equal(git("-C", root, "rev-parse", "HEAD"), pin, "checkout does not match pin");
        assert.equal(git("-C", root, "status", "--porcelain", "--", "asc_mcp"), "", "dirty peer runtime");
    }
    const head = git("ls-remote", upstream, "HEAD").split(/\s+/)[0];
    assert.equal(head, pin, "upstream changed: review before updating the pin");
    verifyPeer();
    const binarySha256 = sha(bin);
    const env = fixtureEnv(allowedRoot, {
        ASC_MCP_ALLOWED_ROOTS: allowedRoot, ASC_MCP_TRANSPORT: "stdio",
        PYTHONPATH: [root, process.env.ASC_PEER_DEPS].filter(Boolean).join(delimiter),
        PYTHONDONTWRITEBYTECODE: "1", PYTHONNOUSERSITE: "1", PYTHONUTF8: "1",
    });
    const info = JSON.parse(execFileSync(python, ["-B", "-c",
        'import asc_mcp,sys,json,importlib.metadata as m; print(json.dumps(dict(file=asc_mcp.__file__,python=sys.version.split()[0],packages={p:m.version(p) for p in ("androguard","mcp","mutf8")})))'
    ], { env, encoding: "utf8" }));
    assert.equal(resolve(info.file), join(root, "asc_mcp", "__init__.py"));
    const provenance = { checkedAt: new Date().toISOString(), upstream, head, binarySha256,
        python: info.python, packages: info.packages, platform: process.platform, node: process.version };
    return {
        peer: run => session(python, ["-B", "-m", "asc_mcp"], env, run),
        candidate: run => session(bin, [], fixtureEnv(allowedRoot), run),
        provenance,
        verify() {
            verifyPeer();
            assert.equal(sha(bin), binarySha256, "binary changed");
        },
    };
}

async function main() {
    const runtime = prepare(...process.argv.slice(2, 5));
    const peer = await runtime.peer();
    const candidate = await runtime.candidate();
    runtime.verify();
    const comparison = compare(peer, candidate);
    const { provenance } = runtime;
    console.log(JSON.stringify({ provenance, comparison, peer, candidate }, null, 2));
    if (comparison.counts.entries.missing || comparison.counts.parameters.missing ||
        comparison.params.some(p => p.newlyRequired))
        process.exitCode = 2;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await main();
