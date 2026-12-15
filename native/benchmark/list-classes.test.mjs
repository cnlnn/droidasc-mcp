import assert from "node:assert/strict";
import test from "node:test";
import { collect, stats } from "./list-classes.mjs";

const expected = ["LA;", "LB;"];
test("both page formats yield the complete class_defs set", async () => {
    for (const native of [true, false]) {
        const result = await collect(async (name, args) => {
            assert.equal(name, "apk_list_classes");
            assert.equal(args.analysis_id, "fixture");
            assert.equal(args.limit, 1);
            const item = args.cursor === "page2" ? "LA;" : "LB;";
            return { total: 2, next_cursor: args.cursor ? null : "page2",
                ...(native ? { items: [{ class_name: item }] } : { classes: [item] }) };
        }, "fixture", 1, expected);
        assert.equal(result.pages, 2);
        assert(result.ms >= 0);
    }
});

test("wrong totals, missing pages, duplicate classes and cursor loops block timings", async () => {
    for (const [page, error] of [
        [{ total: 1, classes: ["LA;"] }, /wrong inventory size/],
        [{ total: 2, classes: ["LA;"] }, /class_defs mismatch/],
        [{ total: 2, classes: ["LA;", "LA;"] }, /class_defs mismatch/],
        [{ total: 2, classes: ["LA;"], next_cursor: "same" }, /invalid cursor/],
    ]) await assert.rejects(collect(async () => page, "fixture", 2, expected), error);
});

test("median and nearest rank P95 use whole traversals, not single pages", () => {
    assert.deepEqual(stats([10, 2, 5]), { median_ms: 5, p95_ms: 10 });
    assert.deepEqual(stats(Array.from({ length: 20 }, (_, i) => 20 - i)), { median_ms: 10.5, p95_ms: 19 });
    assert.throws(() => stats([]));
});
