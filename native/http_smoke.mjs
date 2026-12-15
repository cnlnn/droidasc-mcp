// node native/http_smoke.mjs BIN APK
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { createInterface } from "node:readline";
import { fixtureEnv } from "./fixture-env.mjs";

const apk = resolve(process.argv[3]);
const sha256 = createHash("sha256").update(readFileSync(apk)).digest("hex");
const protocol = "2025-06-18";
const child = spawn(resolve(process.argv[2]), ["--http", "0"], {
    stdio: ["ignore", "ignore", "pipe"],
    env: fixtureEnv(dirname(apk)),
});
const closed = once(child, "close");
const stderr = createInterface({ input: child.stderr });
const endpoint = once(stderr, "line", { signal: AbortSignal.timeout(15000) });
let url;
let id = 0;

async function send(session, body) {
    const headers = {
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": protocol,
    };
    if (session) headers["Mcp-Session-Id"] = session;
    if (body) headers["Content-Type"] = "application/json";
    return fetch(url, {
        method: body ? "POST" : "DELETE",
        headers,
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(30000),
        redirect: "error",
    });
}

// SSE responses can contain keepalives, priming events and notifications.
async function message(response, requestId) {
    if (response.status !== 200) assert.fail("HTTP " + response.status + ": " + await response.text());
    const type = response.headers.get("content-type")?.split(";")[0];
    if (type === "application/json") return response.json();
    assert.equal(type, "text/event-stream");
    let buffer = "";
    for await (const chunk of response.body.pipeThrough(new TextDecoderStream())) {
        buffer += chunk;
        const events = buffer.split(/\r?\n\r?\n/);
        buffer = events.pop();
        for (const event of events) {
            const data = event.split(/\r?\n/).filter(line => line.startsWith("data:"))
                .map(line => line.slice(5).trimStart()).join("\n");
            if (!data) continue;
            const item = JSON.parse(data);
            if (item.id === requestId) return item;
        }
    }
    assert.fail("SSE response ended without request " + requestId);
}

async function rpc(session, method, params) {
    const requestId = ++id;
    const response = await send(session, { jsonrpc: "2.0", id: requestId, method, params });
    const reply = await message(response, requestId);
    assert.equal(reply.jsonrpc, "2.0");
    assert.equal(reply.id, requestId);
    assert(!reply.error, JSON.stringify(reply.error));
    return { result: reply.result, session: response.headers.get("Mcp-Session-Id") };
}

async function initialize() {
    const { result, session } = await rpc(null, "initialize", {
        protocolVersion: protocol, capabilities: {}, clientInfo: { name: "http-smoke", version: "1" },
    });
    assert.equal(result.protocolVersion, protocol);
    assert(result.capabilities.tools);
    assert(result.capabilities.resources && result.capabilities.prompts);
    assert(session, "server did not establish a stateful MCP session");
    const response = await send(session, { jsonrpc: "2.0", method: "notifications/initialized" });
    assert.equal(response.status, 202);
    await response.text();
    return session;
}

async function call(session, name, args, error = false) {
    const { result } = await rpc(session, "tools/call", { name, arguments: args });
    assert.equal(Boolean(result.isError), error, name + ": " + JSON.stringify(result).slice(0, 300));
    return result.structuredContent;
}

async function terminate(session) {
    const response = await send(session);
    assert(response.ok, "DELETE: HTTP " + response.status);
    await response.text();
    const stale = await send(session, { jsonrpc: "2.0", id: ++id, method: "tools/list", params: {} });
    assert.equal(stale.status, 404);
    await stale.text();
}

try {
    [url] = await endpoint;
    assert.match(url, /^http:\/\/127\.0\.0\.1:\d+\/mcp$/);
    const a = await initialize();
    const b = await initialize();
    assert.notEqual(a, b);
    const { result } = await rpc(a, "tools/list", {});
    assert(result.tools.some(tool => tool.name === "load_artifact"));
    const first = await call(a, "load_artifact", { path: apk });
    assert.equal(first.sha256, sha256);
    const handle = { analysis_id: first.analysis_id };
    const base = "artifact://" + first.analysis_id + "/";
    const read = async path => (await rpc(a,"resources/read",{uri:base+path})).result.contents[0];
    assert.equal((await rpc(a,"resources/templates/list",{})).result.resourceTemplates.length,2);
    assert.equal((await rpc(a,"prompts/list",{})).result.prompts.length,3);
    const prompt = await rpc(a,"prompts/get",{name:"artifact_triage",arguments:handle});
    assert.equal(prompt.result.messages[0].role,"user");
    const xml = await read("manifest.xml");
    assert.equal(xml.mimeType,"application/xml");
    assert.match(xml.text,/xmlns:android="http:\/\/schemas.android.com\/apk\/res\/android"/);
    assert(xml.text.includes('package="org.example.droidascfixture"'));
    const source = await read("class/org.example.droidascfixture.Probe");
    const encoded = await read("class/"+encodeURIComponent("Lorg/example/droidascfixture/Probe;"));
    assert.equal(source.text,encoded.text);
    assert.match(source.text,/class Probe/);
    async function rejected(session,uri) {
        const requestId=++id;
        const response=await send(session,{jsonrpc:"2.0",id:requestId,method:"resources/read",params:{uri}});
        assert.equal((await message(response,requestId)).error.code,-32602);
    }
    await rejected(b,base+"manifest.xml");
    await rejected(a,base+"class/Lorg/example/droidascfixture/Probe;");
    await call(b, "apk_get_summary", handle, true);
    assert.equal((await call(a, "apk_get_summary", handle)).sha256, sha256);
    const second = await call(b, "load_artifact", { path: apk });
    assert((await call(a, "close_artifact", handle)).closed);
    await rejected(a,base+"manifest.xml");
    console.log("PASS prompts, manifest and class templates, encoded names and resource isolation");
    await call(a, "apk_get_summary", handle, true);
    await terminate(a);
    const other = { analysis_id: second.analysis_id };
    assert.equal((await call(b, "apk_get_summary", other)).sha256, sha256);
    assert((await call(b, "close_artifact", other)).closed);
    await terminate(b);
    console.log("PASS Streamable HTTP", protocol, "two sessions, isolated handles, close, DELETE and stale 404");
} finally {
    stderr.close();
    child.kill();
    const force = setTimeout(() => child.kill("SIGKILL"), 3000);
    try { await closed; } finally { clearTimeout(force); }
}
