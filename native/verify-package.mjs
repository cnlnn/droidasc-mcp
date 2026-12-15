// Re-run a trusted package against the same fixture and checkout. No build required.
// node native/verify-package.mjs DIST_DIRECTORY_OR_TAR_GZ FIXTURE_APK [RECEIPT_JSON]
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import {
    copyFileSync, createReadStream, lstatSync, mkdirSync, mkdtempSync,
    readFileSync, readdirSync, realpathSync, rmSync, writeFileSync,
} from "node:fs";
import { machine, release, tmpdir, type, version as osVersion } from "node:os";
import { basename, dirname, join } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { fixtureEnv } from "./fixture-env.mjs";
import { hostEvidence, inspectBinary, replayProvenance } from "./host-evidence.mjs";

const native = dirname(fileURLToPath(import.meta.url));
const windows = process.platform === "win32";
export const executable = windows ? "droidasc-native.exe" : "droidasc-native";
const manifest = readFileSync(join(native, "Cargo.toml"), "utf8");
const section = manifest.split(/^\[package\]\s*$/m)[1].split(/^\[/m)[0];
export const version = section.match(/^version\s*=\s*"([0-9A-Za-z.+-]+)"/m)[1];
export const name = `droidasc-native-${version}-${windows ? "windows" : process.platform}-${process.arch}`;

export const documents = new Map([
    ["LICENSE", join(native, "../LICENSE")],
    ["NOTICE", join(native, "../NOTICE")],
    ["LICENSE.radguard", join(native, "radguard/LICENSE")],
    ["README.md", join(native, "README.md")],
    ["README.zh-CN.md", join(native, "README.zh-CN.md")],
    ["Cargo.lock", join(native, "Cargo.lock")],
]);


export async function hash(path) {
    const h = createHash("sha256");
    for await (const bytes of createReadStream(path)) h.update(bytes);
    return h.digest("hex");
}


// Prefer the Windows inbox tar over Git Bash tar, which rewrites drive letters.
export function tar(work, args) {
    const command = windows ? join(process.env.SystemRoot, "System32", "tar.exe") : "tar";
    return execFileSync(command, args, { cwd: work, encoding: "utf8" });
}

const tests = ["smoke.mjs", "http_smoke.mjs", "references_smoke.mjs",
    "instructions_smoke.mjs", "graph_smoke.mjs", "acceptance.mjs"];

async function verifyVersion(path, env) {
    const child = spawn(path, [], { env, cwd: dirname(path), stdio: ["pipe", "pipe", "inherit"] });
    const done = once(child, "close");
    const timer = setTimeout(() => child.kill("SIGKILL"), 30000);
    const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
    async function request(id, method, params) {
        child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n");
        if (id === undefined) return;
        const message = JSON.parse((await lines.next()).value);
        assert.equal(message.id, id);
        assert(!message.error, JSON.stringify(message.error));
        return message.result;
    }
    try {
        await request(1, "initialize", {
            protocolVersion: "2025-06-18", capabilities: {},
            clientInfo: { name: "native-distribution", version: "1" },
        });
        await request(undefined, "notifications/initialized");
        const status = await request(2, "tools/call", { name: "server_status", arguments: {} });
        assert.equal(status.structuredContent.backend, "native");
        assert.equal(status.structuredContent.version, version, "binary version differs from Cargo.toml");
    } finally {
        child.stdin.end();
        try { assert.equal((await done)[0], 0); } finally { clearTimeout(timer); }
    }
}


export async function verify(path, fixture, sums) {
    const runner = hostEvidence();
    const work = mkdtempSync(join(tmpdir(), "droidasc verify "));
    const archive = name + ".tar.gz";
    const entries = [executable, ...documents.keys(), "VERSION", "SHA256SUMS"].sort();
    const expected = entries.map(entry => name + "/" + entry);
    const check = join(work, "unpacked");
    try {
        // Use a private copy and relative tar arguments even on another volume.
        mkdirSync(check);
        copyFileSync(path, join(work, archive));
        const sha256 = await hash(path);
        assert.equal(await hash(join(work, archive)), sha256);
        assert.deepEqual(tar(work, ["-tzf", archive]).trim().split(/\r?\n/).sort(), expected);
        tar(work, ["-xzf", archive, "-C", "unpacked"]);
        const unpacked = join(check, name);
        assert(lstatSync(unpacked).isDirectory());
        assert.deepEqual(readdirSync(unpacked).sort(), entries);
        const installed = join(unpacked, executable);
        const files = {};
        for (const entry of entries) {
            const file = join(unpacked, entry);
            assert(lstatSync(file).isFile());
            if (entry === "SHA256SUMS") continue;
            files[entry] = await hash(file);
            if (documents.has(entry)) assert.equal(files[entry], await hash(documents.get(entry)), entry);
        }
        assert.deepEqual(files, sums);
        assert.equal(readFileSync(join(unpacked, "VERSION"), "utf8"), version + "\n");
        const checksums = Object.entries(files).map(([entry, sha]) => sha + "  " + entry).sort();
        assert.deepEqual(readFileSync(join(unpacked, "SHA256SUMS"), "utf8").trim().split("\n").sort(), checksums);
        const binary = inspectBinary(installed);
        const env = fixtureEnv(dirname(fixture));
        const fixture_sha256 = await hash(fixture);
        await verifyVersion(installed, env);
        const checks = [];
        for (const test of tests) {
            const script = join(native, test);
            const stdout = execFileSync(process.execPath, [script, installed, fixture], {
                env, cwd: unpacked, stdio: ["ignore", "pipe", "inherit"], encoding: "utf8",
            });
            process.stderr.write(stdout);
            assert.match(stdout, /^PASS\b/m, test);
            checks.push({
                script: test, script_sha256: await hash(script), exit_code: 0,
                transport: test === "http_smoke.mjs" ? "streamable-http" : "stdio",
            });
        }
        assert.equal(await hash(fixture), fixture_sha256);
        assert.equal(await hash(installed), files[executable]);
        return {
            archive, sha256, version, platform: process.platform, arch: process.arch,
            host: { os: type(), version: osVersion(), release: release(), machine: machine(), node: process.version },
            files, tested_extracted_binary: true, tests, checks, fixture_sha256,
            runner, binary, fixture_env_sha256: await hash(join(native, "fixture-env.mjs")),
            verifier_sha256: await hash(fileURLToPath(import.meta.url)),
            host_probe_sha256: await hash(join(native, "host-evidence.mjs")),
            verification: "native_execution_from_tar_gz", runtime_path: "empty",
            server_status: { backend: "native", version },
            exclusions: ["optional JVM decompilation", "public release", "performance comparison"],
        };
    } finally {
        rmSync(work, { recursive: true, force: true, maxRetries: 3 });
    }
}

if (realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url))) {
    assert([4, 5].includes(process.argv.length),
        "usage: node native/verify-package.mjs DIST_DIRECTORY_OR_TAR_GZ FIXTURE_APK [RECEIPT_JSON]");
    const source = realpathSync(process.argv[2]);
    const fixture = realpathSync(process.argv[3]);
    const archive = lstatSync(source).isDirectory() ? join(source, name + ".tar.gz") : source;
    const metadata = readFileSync(archive + ".json");
    const original = JSON.parse(metadata);
    const provenance = replayProvenance(original.runner, hostEvidence());
    assert.equal(original.archive, basename(archive));
    assert.equal(original.version, version);
    assert.equal(original.platform, process.platform);
    assert.equal(original.arch, process.arch);
    assert.equal(original.tested_extracted_binary, true);
    assert.equal(original.runtime_path, "empty");
    assert.equal(original.verification, "native_execution_from_tar_gz");
    assert.deepEqual(original.tests, tests);
    assert.deepEqual(original.server_status, {backend: "native", version});
    assert.equal(original.sha256, await hash(archive));
    assert.equal(original.fixture_sha256, await hash(fixture));
    assert.equal(readFileSync(archive + ".sha256", "utf8"), original.sha256 + "  " + original.archive + "\n");
    const result = await verify(archive, fixture, original.files);
    assert.equal(result.sha256, original.sha256);
    assert.equal(result.fixture_sha256, original.fixture_sha256);
    assert.deepEqual(result.checks, original.checks);
    assert.deepEqual(result.binary, original.binary);
    for (const key of ["fixture_env_sha256", "verifier_sha256", "host_probe_sha256"]) {
        assert.equal(result[key], original[key], key);
    }
    const receipt = JSON.stringify({
        ...result, ...provenance, build_runner: original.runner,
        original_receipt_sha256: createHash("sha256").update(metadata).digest("hex"),
        verification: "independent_replay_from_tar_gz", verified_at: new Date().toISOString(),
    }, null, 2) + "\n";
    if (process.argv[4]) writeFileSync(process.argv[4], receipt, { flag: "wx" });
    process.stdout.write(receipt);
}
