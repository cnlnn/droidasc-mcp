// node native/package.mjs BIN FIXTURE_APK OUTPUT_DIR
// Stage only known members, then execute the installed package on this host.
import assert from "node:assert/strict";
import {
    chmodSync, constants, copyFileSync, existsSync, lstatSync, mkdirSync,
    mkdtempSync, realpathSync, rmSync, utimesSync, writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { documents, executable, hash, name, tar, verify, version } from "./verify-package.mjs";

assert.equal(process.argv.length, 5, "usage: node native/package.mjs BIN FIXTURE_APK OUTPUT_DIR");
const bin = realpathSync(process.argv[2]);
const fixture = realpathSync(process.argv[3]);
const output = resolve(process.argv[4]);
assert.notEqual(bin, fixture);
const files = new Map([[executable, bin], ...documents]);

const work = mkdtempSync(join(tmpdir(), "droidasc-package-"));
try {
    const stage = join(work, name);
    mkdirSync(stage);
    const sums = {};
    for (const [entry, source] of files) {
        assert(lstatSync(source).isFile(), `not a regular file: ${source}`);
        assert.notEqual(realpathSync(source), fixture);
        copyFileSync(source, join(stage, entry), constants.COPYFILE_EXCL);
        sums[entry] = await hash(source);
    }
    writeFileSync(join(stage, "VERSION"), version + "\n");
    sums.VERSION = await hash(join(stage, "VERSION"));
    const checksums = Object.entries(sums).map(([path, sha]) => `${sha}  ${path}\n`).join("");
    writeFileSync(join(stage, "SHA256SUMS"), checksums);
    const entries = [...Object.keys(sums), "SHA256SUMS"].sort();
    for (const entry of entries) {
        const path = join(stage, entry);
        if (process.platform !== "win32") chmodSync(path, entry === executable ? 0o755 : 0o644);
        utimesSync(path, 0, 0);
    }

    // Explicit file list only: never copy the fixture, build tree or working directory.
    const archive = name + ".tar.gz";
    tar(work, ["-czf", archive, ...entries.map(entry => name + "/" + entry)]);
    const receipt = await verify(join(work, archive), fixture, sums);
    const {sha256} = receipt;
    writeFileSync(join(work, archive + ".sha256"), `${sha256}  ${archive}\n`);
    writeFileSync(join(work, archive + ".json"), JSON.stringify(receipt, null, 2) + "\n");
    mkdirSync(output, { recursive: true });
    const deliverables = [archive, archive + ".sha256", archive + ".json"];
    for (const file of deliverables) {
        const destination = join(output, file);
        if (existsSync(destination)) {
            assert.equal(await hash(destination), await hash(join(work, file)),
                "different package already exists, use a fresh output directory: " + destination);
        }
    }
    for (const file of deliverables) {
        const destination = join(output, file);
        if (!existsSync(destination)) copyFileSync(join(work, file), destination, constants.COPYFILE_EXCL);
        assert.equal(await hash(destination), await hash(join(work, file)));
    }
    console.log(JSON.stringify(receipt));
} finally {
    rmSync(work, { recursive: true, force: true, maxRetries: 3 });
}
