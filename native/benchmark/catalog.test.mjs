import test from "node:test";
import assert from "node:assert/strict";
import { compare, discover } from "./catalog.mjs";

const init = { protocolVersion: "2025-06-18", capabilities: { tools: {}, prompts: {}, resources: {} } };
const inventory = {
    tools: [{ name: "open", inputSchema: { properties: { path: { type: "string" } }, required: ["path"] } }],
    resources: [{ uri: "archive://info", name: "overview" }],
    resourceTemplates: [{ uriTemplate: "archive://{id}/{path}", name: "entry" }],
    prompts: [{ name: "inspect", arguments: [{ name: "id" }] }],
};

test("all discovery methods are paged and keyed by wire identity", async () => {
    const pages = {
        "tools/list": "tools", "prompts/list": "prompts",
        "resources/list": "resources", "resources/templates/list": "resourceTemplates",
    };
    const actual = await discover(async (method, params) => {
        const key = pages[method];
        if (!params.cursor) return { [key]: [], nextCursor: method };
        assert.equal(params.cursor, method);
        return { [key]: inventory[key] };
    }, init);
    const report = compare(inventory, actual);
    assert.equal(report.counts.entries.identical, 4);
    assert.equal(report.counts.parameters.identical, 4);
    assert.equal(report.behavior, "not_tested");
});

test("unavailable catalogs, repeated pages and empty tool listings cannot pass", async () => {
    await assert.rejects(discover(async () => ({}), { ...init, capabilities: {} }), /unavailable/);
    await assert.rejects(discover(async () => ({}), init), /missing tools/);
    await assert.rejects(discover(async () => ({ tools: [], nextCursor: "loop" }), init), /repeated cursor/);
    await assert.rejects(discover(async () => ({ tools: [...inventory.tools, ...inventory.tools] }), init), /duplicate/);
    await assert.rejects(discover(async () => ({ tools: [], prompts: [], resources: [], resourceTemplates: [] }), init), /empty tools/);
});

test("same names do not hide schema changes or newly mandatory inputs", () => {
    const native = structuredClone(inventory);
    native.tools[0].inputSchema.properties.path.type = "number";
    native.tools[0].inputSchema.properties.mode = { type: "string" };
    native.tools[0].inputSchema.required.push("mode");
    native.prompts[0].arguments[0].required = true;
    native.resources[0].uri = "archive://other";
    native.resourceTemplates[0].uriTemplate = "archive://{id}";
    const report = compare(inventory, native);
    assert.equal(report.counts.entries.missing, 2);
    assert.equal(report.counts.parameters.missing, 2);
    assert.equal(report.rows[0].input, "different");
    assert.deepEqual(report.params.filter(p => p.newlyRequired).map(p => p.name), ["mode", "id"]);
});
