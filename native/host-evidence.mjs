import assert from "node:assert/strict";
import { closeSync, openSync, readSync } from "node:fs";

// Inspect the artifact, not its suffix. A successful cross-build or binfmt
// dispatch is not evidence that a PE was run by a native Windows runner.
export function inspectBinary(path, platform = process.platform, arch = process.arch) {
    const fd = openSync(path, "r");
    function bytes(offset, size) {
        const b = Buffer.alloc(size);
        assert.equal(readSync(fd, b, 0, size, offset), size, "short executable header");
        return b;
    }
    try {
        const header = bytes(0, 64);
        if (platform === "win32") {
            assert.equal(header.toString("ascii", 0, 2), "MZ", "Windows package requires PE");
            const pe = bytes(header.readUInt32LE(60), 6);
            assert.equal(pe.readUInt32LE(), 0x4550, "invalid PE header");
            const machine = pe.readUInt16LE(4);
            const expected = { x64: 0x8664, arm64: 0xaa64, ia32: 0x14c, arm: 0x1c4 }[arch];
            if (expected) assert.equal(machine, expected, "PE architecture differs from runner");
            return { format: "PE", machine };
        }
        if (platform === "linux") {
            assert.equal(header.readUInt32BE(), 0x7f454c46, "Linux package requires ELF");
            const machine = header[5] === 2 ? header.readUInt16BE(18) : header.readUInt16LE(18);
            const expected = { x64: 62, arm64: 183, ia32: 3, arm: 40, riscv64: 243 }[arch];
            if (expected) assert.equal(machine, expected, "ELF architecture differs from runner");
            return { format: "ELF", machine };
        }
        return { format: "not_checked" };
    } finally {
        closeSync(fd);
    }
}

export function hostEvidence(env = process.env, platform = process.platform, arch = process.arch) {
    const wine = Object.keys(env).some(k => /^(WINEPREFIX|WINESERVER|WINELOADER|WINEARCH|WINEDLLPATH)$/i.test(k));
    // Local Windows hosts cannot be distinguished from emulation by Node's
    // platform string alone. Only qualify Windows in the hosted CI evidence.
    const result = {
        kind: platform === "win32" ? "windows_unconfirmed" : "local_host",
        wine_environment: wine,
    };
    if (env.NATIVE_REQUIRE_HOSTED !== "1") return result;
    assert.equal(env.GITHUB_ACTIONS, "true");
    assert.equal(env.NATIVE_RUNNER_ENVIRONMENT, "github-hosted");
    assert.equal(env.RUNNER_OS, { win32: "Windows", linux: "Linux" }[platform]);
    assert.equal(env.RUNNER_ARCH.toLowerCase(), arch);
    assert.match(env.GITHUB_RUN_ID, /^\d+$/);
    assert.match(env.GITHUB_RUN_ATTEMPT, /^[1-9]\d*$/);
    assert.match(env.GITHUB_SHA, /^[a-f0-9]{40}$/);
    assert(env.GITHUB_REPOSITORY && env.GITHUB_JOB);
    if (platform === "win32") {
        assert(!wine, "Wine is not Windows acceptance");
        assert.match(env.NATIVE_WINDOWS_BUILD, /^\d+$/);
        assert.match(env.NATIVE_WINDOWS_CAPTION, /Windows/i);
        result.windows_build = env.NATIVE_WINDOWS_BUILD;
        result.windows_caption = env.NATIVE_WINDOWS_CAPTION;
    }
    return {
        ...result, kind: "github_hosted", os: env.RUNNER_OS, arch: env.RUNNER_ARCH,
        repository: env.GITHUB_REPOSITORY, sha: env.GITHUB_SHA,
        run_id: env.GITHUB_RUN_ID, attempt: env.GITHUB_RUN_ATTEMPT, job: env.GITHUB_JOB,
    };
}

// A replay-only rerun must be able to consume a successful earlier build
// from the same workflow run. Never promote an unrelated run or future attempt.
export function replayProvenance(build, replay) {
    if (replay.kind !== "github_hosted") {
        return { build_attempt: build?.attempt ?? null, replay_attempt: null, binding: "local_replay" };
    }
    assert.equal(replay.job, "installed");
    assert.equal(build.job, "native");
    for (const key of ["kind", "os", "arch", "run_id", "repository", "sha"]) {
        assert.equal(build[key], replay[key], key);
    }
    for (const runner of [build, replay]) {
        assert.match(runner.attempt, /^[1-9]\d*$/);
        if (runner.os === "Windows") {
            assert.equal(runner.wine_environment, false);
            assert.match(runner.windows_caption, /Windows/i);
            assert.match(runner.windows_build, /^\d+$/);
        }
    }
    assert(BigInt(build.attempt) <= BigInt(replay.attempt), "build attempt is newer than replay");
    return {
        build_attempt: build.attempt, replay_attempt: replay.attempt,
        binding: build.attempt === replay.attempt ? "same_run_same_attempt" : "same_run_earlier_build",
    };
}
