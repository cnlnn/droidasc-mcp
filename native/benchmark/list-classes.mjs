// Only the built repository fixture is eligible. The timer encloses every page
// of one logical listing, but not initialization, load, close or the oracle.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { prepare } from "./catalog.mjs";

const fixture = fileURLToPath(new URL("../../tests/fixtures/android/app/build/outputs/apk/debug/app-debug.apk", import.meta.url));
const hash = () => createHash("sha256").update(readFileSync(fixture)).digest("hex");

// The controlled fixture contains ASCII descriptors. Read class_defs directly,
// rather than accepting both servers silently omitting the same class.
function inventory(python) {
    const code = `
import sys, zipfile, struct, re, json
def word(pos): return struct.unpack_from('<I',data,pos)[0]
rows=[]
with zipfile.ZipFile(sys.argv[1]) as z:
    for item in z.infolist():
        if not re.fullmatch('classes[0-9]*[.]dex',item.filename): continue
        data=z.read(item)
        if not data.startswith(b'dex\\n'): raise ValueError(item.filename)
        strings,types,count,classes=word(60),word(68),word(96),word(100)
        for i in range(count):
            cls=word(classes+i*32)
            pos=word(strings+4*word(types+4*cls))
            while data[pos]>=128: pos+=1
            rows.append(data[pos+1:data.index(0,pos+1)].decode("ascii"))
print(json.dumps(sorted(rows)))
`;
    const rows = JSON.parse(execFileSync(resolve(python), ["-I", "-S", "-c", code, fixture], { encoding: "utf8" }));
    assert(rows.length && new Set(rows).size === rows.length, "empty or ambiguous class_defs");
    return rows;
}

export async function collect(call, analysis_id, limit, expected) {
    const descriptors = [], seen = new Set();
    let cursor, pages = 0;
    const start = performance.now();
    do {
        const page = await call("apk_list_classes", { analysis_id, limit, ...(cursor ? { cursor } : {}) });
        pages++;
        assert.equal(page.total, expected.length, "wrong inventory size");
        const rows = page.items ?? page.classes;
        assert(Array.isArray(rows) && rows.length && rows.length <= limit, "invalid page");
        for (const item of rows) descriptors.push(typeof item === "string" ? item : item.class_name);
        assert(descriptors.length <= expected.length, "too many rows");
        cursor = page.next_cursor;
        if (cursor != null) {
            assert(typeof cursor === "string" && cursor && !seen.has(cursor), "invalid cursor");
            seen.add(cursor);
        }
    } while (cursor != null);
    const ms = performance.now() - start;
    assert.deepEqual(descriptors.sort(), expected, "class_defs mismatch");
    return { pages, ms };
}

async function measure(rpc, expected, digest, limit) {
    async function call(name, args) {
        const result = await rpc("tools/call", { name, arguments: args });
        assert(!result.isError && result.structuredContent, "tool failed: " + name);
        return result.structuredContent;
    }
    const opened = await call("load_artifact", { path: fixture });
    const id = opened.analysis_id;
    try {
        assert(id && opened.sha256 === digest, "fixture mismatch");
        const cold = await collect(call, id, limit, expected);
        const warm = await collect(call, id, limit, expected);
        return { cold, warm };
    } finally {
        assert((await call("close_artifact", { analysis_id: id })).closed, "artifact close failed");
    }
}

export function stats(times) {
    const values = [...times].sort((a, b) => a - b);
    const n = values.length;
    assert(n && values.every(t => Number.isFinite(t) && t >= 0));
    return {
        median_ms: (values[Math.floor((n - 1) / 2)] + values[Math.floor(n / 2)]) / 2,
        p95_ms: values[Math.ceil(n * 0.95) - 1],
    };
}

async function main() {
    const [, , binary, checkout, python, iterations = "6", size = "4"] = process.argv;
    const rounds = Number(iterations), limit = Number(size);
    assert(binary && checkout && python, "expected BINARY CHECKOUT PYTHON [ROUNDS] [PAGE_SIZE]");
    assert(Number.isSafeInteger(rounds) && rounds > 0 && Number.isSafeInteger(limit) && limit > 0);
    const runtime = prepare(binary, checkout, python, dirname(fixture));
    const digest = hash(), expected = inventory(python);
    assert(limit < expected.length, "page size must exercise continuation");
    const trials = [];
    const arms = ["peer", "candidate"];
    for (let round = 0; round < rounds; round++) {
        for (const arm of round % 2 ? [...arms].reverse() : arms) {
            assert.equal(hash(), digest, "fixture changed");
            const pair = await runtime[arm](rpc => measure(rpc, expected, digest, limit));
            trials.push({ round: round + 1, arm, ...pair });
        }
    }
    runtime.verify();
    assert.equal(hash(), digest, "fixture changed");
    const summary = {};
    for (const arm of arms) {
        const samples = trials.filter(t => t.arm === arm);
        summary[arm] = { cold: stats(samples.map(t => t.cold.ms)), warm: stats(samples.map(t => t.warm.ms)) };
    }
    console.log(JSON.stringify({ scope: "apk_list_classes_after_load", provenance: runtime.provenance,
        fixtureSha256: digest, descriptors: expected, rounds, limit, trials, summary }, null, 2));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await main();
