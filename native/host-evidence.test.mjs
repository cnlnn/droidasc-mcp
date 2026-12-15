import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fixtureEnv } from "./fixture-env.mjs";
import { hostEvidence, inspectBinary, replayProvenance } from "./host-evidence.mjs";

test("synthetic PE metadata cannot qualify a Linux run as Windows", () => {
    const work = mkdtempSync(join(tmpdir(), "PE 测试 "));
    try {
        const file = join(work, "test.exe");
        const pe = Buffer.alloc(70);
        pe.write("MZ");
        pe.writeUInt32LE(64, 60);
        pe.writeUInt32LE(0x4550, 64);
        pe.writeUInt16LE(0x8664, 68);
        writeFileSync(file, pe);
        assert.deepEqual(inspectBinary(file, "win32", "x64"), { format: "PE", machine: 0x8664 });
        assert.throws(() => inspectBinary(file, "linux", "x64"), /ELF/);
        assert.throws(() => inspectBinary(file, "win32", "arm64"), /architecture/);
        writeFileSync(file, pe.subarray(0, 69));
        assert.throws(() => inspectBinary(file, "win32", "x64"), /short executable/);
    } finally {
        rmSync(work, { recursive: true, force: true, maxRetries: 3 });
    }
});

test("no Windows platform credit for incomplete or emulated host data", () => {
    const env = {
        NATIVE_REQUIRE_HOSTED: "1", GITHUB_ACTIONS: "true", NATIVE_RUNNER_ENVIRONMENT: "github-hosted",
        RUNNER_OS: "Windows", RUNNER_ARCH: "X64", GITHUB_RUN_ID: "1", GITHUB_RUN_ATTEMPT: "1",
        GITHUB_SHA: "0".repeat(40), GITHUB_JOB: "installed", GITHUB_REPOSITORY: "test/fixture",
        NATIVE_WINDOWS_BUILD: "123", NATIVE_WINDOWS_CAPTION: "test Windows",
    };
    const probe = data => hostEvidence(data, "win32", "x64");
    assert.equal(probe({}).kind, "windows_unconfirmed");
    assert.equal(probe({WINEPREFIX: "fixture"}).kind, "windows_unconfirmed");
    assert.throws(() => probe({...env, WINEPREFIX: "fixture"}), /Wine/);
    assert.throws(() => probe({...env, NATIVE_WINDOWS_BUILD: ""}));
    assert.throws(() => probe({...env, NATIVE_RUNNER_ENVIRONMENT: "self-hosted"}));
    assert.throws(() => probe({...env, RUNNER_OS: "Linux"}));
    assert.equal(probe(env).kind, "github_hosted");
});

test("native harness retains system directories but not PATH or optional tools", () => {
    const env = fixtureEnv(tmpdir());
    assert.equal(env.PATH, "");
    assert.equal(env.DROIDASC_MCP_ALLOWED_ROOTS, tmpdir());
    for (const key of ["JAVA_HOME", "DROIDASC_MCP_VINEFLOWER_JAR", "PYTHONPATH"]) {
        assert.equal(env[key], undefined);
    }
    if (process.platform === "win32") {
        assert(env.SystemRoot);
        assert(env.TEMP || env.TMP);
    }
});

test("replay distinguishes a rebuild from an installed-only rerun of the same run", () => {
    const build = {
        kind: "github_hosted", os: "Linux", arch: "X64", run_id: "451",
        repository: "example/project", sha: "a".repeat(40), job: "native", attempt: "2",
    };
    const replay = { ...build, job: "installed" };
    assert.deepEqual(replayProvenance(build, replay), {
        build_attempt: "2", replay_attempt: "2", binding: "same_run_same_attempt",
    });
    assert.deepEqual(replayProvenance(build, { ...replay, attempt: "10" }), {
        build_attempt: "2", replay_attempt: "10", binding: "same_run_earlier_build",
    });
    for (const change of [{run_id:"452"}, {repository:"other/project"}, {sha:"b".repeat(40)},
        {os:"Windows"}, {arch:"ARM64"}, {job:"installed"}, {attempt:"3"}, {attempt:"0"},
        {attempt:undefined}, {kind:"local_host"}]) {
        assert.throws(() => replayProvenance({...build, ...change}, replay));
    }
    assert.equal(replayProvenance(build, {kind:"windows_unconfirmed"}).binding, "local_replay");
});
