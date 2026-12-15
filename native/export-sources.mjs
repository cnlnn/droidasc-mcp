// node native/export-sources.mjs INPUT NEW_DIRECTORY [--domain dex|jvm] [--layout physical|project] [--class NAME | --path ENTRY | --package PACKAGE]
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { closeSync, mkdirSync, openSync, unlinkSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath, pathToFileURL } from "node:url";
import { parseArgs } from "node:util";

export function options(args) {
    const { values, positionals } = parseArgs({ args, allowPositionals: true, options: {
        domain: { type: "string" }, class: { type: "string" },
        layout: { type: "string" },
        path: { type: "string" }, package: { type: "string" },
    } });
    assert.equal(positionals.length, 2, "expected INPUT NEW_DIRECTORY");
    assert(Object.values(values).every(Boolean), "empty option value");
    assert([undefined, "dex", "jvm"].includes(values.domain), "expected dex or jvm");
    assert([undefined, "physical", "project"].includes(values.layout), "expected physical or project");
    assert(!(values.layout === "project" && (values.domain === "jvm" || values.path)), "project requires DEX");
    assert([values.class, values.path, values.package].filter(Boolean).length <= 1, "conflicting selectors");
    assert(!(values.class && values.domain === "jvm" || values.path && values.domain === "dex"), "wrong selector for domain");
    if (values.package) assert(!/[./]{2}|^[./]|[./]$/.test(values.package), "invalid package");
    return { input: resolve(positionals[0]), output: resolve(positionals[1]), ...values };
}

async function* selectors(call, id, domain, opts, report) {
    if (opts.class || opts.path) {
        yield opts.class ?? opts.path;
        return;
    }
    const jvm = domain === "jvm";
    const prefix = opts.package ? (jvm ? "" : "L") + opts.package.replaceAll(".", "/") + "/" : "";
    let offset = 0, total;
    do {
        const page = await call(jvm ? "apk_list_jvm_classes" : "apk_list_classes",
            { analysis_id: id, prefix, offset });
        assert.equal(page.artifact_sha256 ?? page.sha256, report.artifact_sha256);
        total ??= page.total;
        assert(Number.isSafeInteger(total) && total >= 0 && page.total === total, "inventory changed");
        assert(Array.isArray(page.items), "invalid inventory");
        const end = offset + page.items.length;
        assert(end <= total && (end > offset || total === 0), "stalled inventory");
        assert.equal(page.next_offset, end < total ? end : null);
        if (!offset) for (const jar of page.skipped_non_zip_jars ?? [])
            report.failures.push({ selector: jar, error: "invalid embedded JAR" });
        for (const entry of page.items) {
            const key = jvm ? entry.path : entry.class_name;
            assert(typeof key === "string" && key, "invalid class selector");
            yield key;
        }
        offset = end;
    } while (offset < total);
}

async function save(call, id, domain, selector, output, artifactHash, layout) {
    const key = createHash("sha256").update(selector).digest("hex");
    let file = key + ".java", fd, dest, project;
    const hash = createHash("sha256");
    let offset = 0, total, digest, complete = false;
    try {
        do {
            const page = await call("export_sources", { analysis_id: id, domain, offset,
                ...(layout ? { layout } : {}),
                [domain === "jvm" ? "path" : "class_name"]: selector });
            assert.equal(page.selector, selector);
            assert.equal(page.domain, domain);
            assert.equal(page.artifact_sha256 ?? page.sha256, artifactHash);
            assert.equal(page.offset, offset);
            assert.equal(page.page_unit, "unicode_code_points");
            if (layout === "project") {
                project ??= page.project;
                assert.deepEqual(page.project, project, "project mapping changed");
                assert(typeof project?.java_name === "string" && typeof project.descriptor === "string", "missing project mapping");
                if (!offset) {
                    // Retain a javac-compatible basename but isolate case collisions.
                    const simple = project.java_name.split(".").at(-1);
                    assert(/^[$_\p{Alphabetic}][$_0-9\p{Alphabetic}]*$/u.test(simple)
                        && !/^(con|prn|aux|nul|com[0-9]|lpt[0-9])$/i.test(simple), "unsafe Java basename");
                    mkdirSync(join(output, key), { mode: 0o700 });
                    file = key + "/" + simple + ".java";
                }
            }
            if (fd === undefined) {
                dest = join(output, file);
                fd = openSync(dest, "wx", 0o600);
            }
            total ??= page.total;
            digest ??= page.source_sha256;
            assert(Number.isSafeInteger(total) && total > 0 && page.total === total, "invalid source length");
            assert(typeof digest === "string" && page.source_sha256 === digest, "source changed");
            assert(typeof page.source === "string" && page.source.length, "empty source page");
            offset += Array.from(page.source).length;
            assert(offset <= total, "overlong source page");
            assert.equal(page.next_offset, offset < total ? offset : null);
            hash.update(page.source);
            writeFileSync(fd, page.source);
        } while (offset < total);
        assert.equal(hash.digest("hex"), digest, "source SHA-256 mismatch");
        complete = true;
        return { selector, file, source_sha256: digest, code_points: total, ...(project ? { project } : {}) };
    } finally {
        if (fd !== undefined) {
            closeSync(fd);
            if (!complete) unlinkSync(dest);
        }
    }
}

export async function exportSources(call, opts) {
    mkdirSync(opts.output, { mode: 0o700 });
    const report = { files: [], failures: [] };
    let id;
    try {
        const artifact = await call("load_artifact", { path: opts.input });
        id = artifact.analysis_id;
        assert(id && /^[a-f0-9]{64}$/.test(artifact.sha256), "invalid artifact");
        report.artifact_sha256 = artifact.sha256;
        const domain = report.domain = opts.domain ?? (opts.path ? "jvm" : opts.class || artifact.dex_entries.length ? "dex" : "jvm");
        if (opts.layout) report.layout = opts.layout;
        assert(opts.layout !== "project" || domain === "dex", "project requires DEX");
        for await (const selector of selectors(call, id, domain, opts, report)) {
            try {
                report.files.push(await save(call, id, domain, selector, opts.output, artifact.sha256, opts.layout));
            } catch (error) {
                report.failures.push({ selector, error: error.message });
            }
        }
        if (!report.files.length && !report.failures.length) throw Error("no matching classes");
    } catch (error) {
        report.failures.push({ stage: id ? "list" : "open", error: error.message });
    } finally {
        if (id) {
            try {
                const result = await call("close_artifact", { analysis_id: id });
                assert(result.closed, "artifact not closed");
            } catch (error) {
                report.failures.push({ stage: "close", error: error.message });
            }
        }
        writeFileSync(join(opts.output, "manifest.json"), JSON.stringify(report, null, 2) + "\n", { flag: "wx", mode: 0o600 });
    }
    return report;
}

async function main(opts) {
    const binary = process.env.NATIVE_BINARY ?? join(dirname(fileURLToPath(import.meta.url)), "target", "release",
        process.platform === "win32" ? "droidasc-native.exe" : "droidasc-native");
    const child = spawn(binary, [], { stdio: ["pipe", "pipe", "inherit"], env: {
        ...process.env, DROIDASC_MCP_ALLOWED_ROOTS: process.env.DROIDASC_MCP_ALLOWED_ROOTS ?? dirname(opts.input),
    } });
    const done = once(child, "close");
    const stream = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
    let id = 0;
    async function rpc(method, params) {
        assert(child.stdin.writable, "MCP process stopped");
        child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: ++id, method, params }) + "\n");
        for (;;) {
            const line = await stream.next();
            assert(!line.done, "MCP process ended");
            const message = JSON.parse(line.value);
            if (!Object.hasOwn(message, "id") && message.method) continue;
            assert.equal(message.id, id);
            if (message.error) throw Error(message.error.message);
            return message.result;
        }
    }
    try {
        await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "export", version: "1" } });
        child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
        const report = await exportSources(async (name, args) => {
            const result = await rpc("tools/call", { name, arguments: args });
            if (result.isError) throw Error(result.content?.[0]?.text ?? "MCP tool failed");
            return result.structuredContent;
        }, opts);
        console.log(JSON.stringify({ output: opts.output, exported: report.files.length, failures: report.failures.length }));
        if (report.failures.length) process.exitCode = 1;
    } finally {
        child.stdin.end();
        assert.equal((await done)[0], 0);
    }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href)
    await main(options(process.argv.slice(2)));
